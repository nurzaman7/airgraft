"""The intent spec: a declarative description of one firmware for one board.

Two layers of checking:

* the schema (pydantic, ``extra="forbid"``) rejects unknown or malformed fields;
* :func:`check_spec` checks the spec against the board profile and the sensor
  catalog (pins, buses, delivery links) and returns every problem it finds.

The same rules will constrain specs written by the natural-language front end,
so a spec that passes here is one the build and delivery planes can act on.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from airgraft.errors import SpecError
from airgraft.registry import Registry

API_VERSION = "airgraft.dev/v1alpha1"

NAME_PATTERN = r"^[a-z][a-z0-9-]{1,23}$"
SENSOR_ID_PATTERN = r"^[a-z][a-z0-9_]{0,15}$"
_VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metadata(_Strict):
    name: str = Field(pattern=NAME_PATTERN, description="Firmware name, also the release name.")
    version: str = Field(description="MAJOR.MINOR.PATCH; must fit MCUboot (255.255.65535).")
    description: str | None = Field(default=None, max_length=200)

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        match = _VERSION_RE.match(value)
        if not match:
            raise ValueError("must be MAJOR.MINOR.PATCH, for example 0.1.0")
        major, minor, patch = (int(part) for part in match.groups())
        if major > 255 or minor > 255 or patch > 65535:
            raise ValueError("must fit MCUboot's version fields (255.255.65535)")
        return value


class Sensor(_Strict):
    id: str = Field(pattern=SENSOR_ID_PATTERN)
    type: str = Field(description="Component name from the catalog (`airgraft components`).")
    bus: str | None = Field(default=None, description="I2C bus name; I2C sensors only.")
    address: int | None = Field(default=None, ge=0x08, le=0x77, description="I2C address override.")
    pins: dict[str, str] = Field(
        default_factory=dict, description="Role -> board pin, e.g. signal."
    )


class Sampling(_Strict):
    interval_s: int = Field(ge=1, le=86_400)


class Update(_Strict):
    delivery: Literal["direct", "gateway"]
    channel: str = Field(
        max_length=200,
        description="Base URL where signed releases for this firmware are published.",
    )
    check_interval_s: int = Field(default=3600, ge=60, le=604_800)
    allow_insecure_http: bool = Field(default=False, description="Development only.")


class FirmwareSpec(_Strict):
    board: str
    sensors: list[Sensor] = Field(min_length=1, max_length=16)
    sampling: Sampling
    update: Update


class IntentSpec(_Strict):
    apiVersion: Literal["airgraft.dev/v1alpha1"]  # noqa: N815 - Kubernetes-style field name
    kind: Literal["Firmware"]
    metadata: Metadata
    spec: FirmwareSpec


class LoadedSpec(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    path: Path
    raw: bytes
    spec: IntentSpec

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.raw).hexdigest()


def _format_validation_error(err: ValidationError) -> list[str]:
    issues = []
    for item in err.errors():
        where = ".".join(str(part) for part in item["loc"]) or "(document)"
        issues.append(f"{where}: {item['msg']}")
    return issues


def parse_spec(raw: bytes, path: Path | str = "<spec>") -> LoadedSpec:
    try:
        document = yaml.safe_load(raw)
    except yaml.YAMLError as err:
        raise SpecError([f"{path}: not valid YAML ({err})"]) from None
    if not isinstance(document, dict):
        raise SpecError([f"{path}: expected a mapping at the top level"])
    try:
        spec = IntentSpec.model_validate(document)
    except ValidationError as err:
        raise SpecError(_format_validation_error(err)) from None
    return LoadedSpec(path=Path(path), raw=raw, spec=spec)


def load_spec(path: Path | str) -> LoadedSpec:
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as err:
        raise SpecError([f"{path}: {err.strerror}"]) from None
    return parse_spec(raw, path)


def check_spec(spec: IntentSpec, registry: Registry) -> list[str]:
    """Check a schema-valid spec against its board and the catalog. Returns all issues."""
    issues: list[str] = []
    fw = spec.spec
    board = registry.boards.get(fw.board)
    if board is None:
        return [
            f"spec.board: unknown board '{fw.board}' (known: {', '.join(sorted(registry.boards))})"
        ]

    seen_ids: set[str] = set()
    pin_owner: dict[str, str] = {}
    i2c_owner: dict[tuple[str, int], str] = {}

    def claim(pin: str, owner: str, where: str) -> None:
        if pin in pin_owner and pin_owner[pin] != owner:
            issues.append(f"{where}: pin {pin} is already used by {pin_owner[pin]}")
        else:
            pin_owner[pin] = owner

    for index, sensor in enumerate(fw.sensors):
        where = f"spec.sensors[{index}] ({sensor.id})"
        if sensor.id in seen_ids:
            issues.append(f"{where}: duplicate sensor id")
        seen_ids.add(sensor.id)

        component = registry.components.get(sensor.type)
        if component is None:
            known = ", ".join(sorted(registry.components))
            issues.append(f"{where}: unknown sensor type '{sensor.type}' (known: {known})")
            continue

        if component.interface == "i2c":
            if sensor.pins:
                issues.append(f"{where}: I2C sensors use the bus pins; set `bus`, not `pins`")
            bus_name = sensor.bus or next(iter(board.i2c), None)
            if bus_name is None or bus_name not in board.i2c:
                available = ", ".join(sorted(board.i2c)) or "none"
                issues.append(
                    f"{where}: board {board.id} has no I2C bus '{bus_name}' "
                    f"(available: {available})"
                )
                continue
            bus = board.i2c[bus_name]
            claim(bus.sda, f"bus {bus_name}", where)
            claim(bus.scl, f"bus {bus_name}", where)
            address = sensor.address or component.i2c_address
            key = (bus_name, address or 0)
            if key in i2c_owner:
                issues.append(
                    f"{where}: I2C address 0x{address:02x} on {bus_name} is already used by "
                    f"{i2c_owner[key]}; set a different `address`"
                )
            else:
                i2c_owner[key] = sensor.id
            continue

        if sensor.bus is not None:
            issues.append(f"{where}: `bus` applies to I2C sensors only")
        if set(sensor.pins) != {"signal"}:
            issues.append(f"{where}: {component.interface} sensors need exactly `pins.signal`")
            continue
        pin = sensor.pins["signal"]
        if pin in board.reserved_pins:
            issues.append(
                f"{where}: pin {pin} is reserved on {board.id} ({board.reserved_pins[pin]})"
            )
        elif pin not in board.pins:
            issues.append(f"{where}: pin {pin} is not available on {board.id}")
        elif component.interface not in board.pins[pin]:
            capable = sorted(p for p, caps in board.pins.items() if component.interface in caps)
            issues.append(
                f"{where}: pin {pin} cannot be used as {component.interface} "
                f"(pins that can: {', '.join(capable)})"
            )
        else:
            claim(pin, f"sensor {sensor.id}", where)

    update = fw.update
    if update.delivery not in board.delivery:
        supported = ", ".join(sorted(board.delivery)) or "none"
        issues.append(
            f"spec.update.delivery: {board.id} does not support '{update.delivery}' delivery "
            f"(supported: {supported})"
        )

    issues.extend(_check_channel(update))
    return issues


def _check_channel(update: Update) -> list[str]:
    url = update.channel
    if not url.isascii() or any(ch.isspace() or ord(ch) < 0x20 for ch in url):
        return ["spec.update.channel: must be printable ASCII without spaces"]
    parts = urlsplit(url)
    if parts.scheme == "http" and not update.allow_insecure_http:
        return ["spec.update.channel: use https (set allow_insecure_http for bench testing only)"]
    if parts.scheme not in ("https", "http"):
        return ["spec.update.channel: must be an http(s) URL"]
    if not parts.netloc or parts.query or parts.fragment:
        return ["spec.update.channel: must be a base URL with a host and no query or fragment"]
    return []


def validated(path: Path | str, registry: Registry) -> LoadedSpec:
    """Load a spec and raise SpecError unless it passes every check."""
    loaded = load_spec(path)
    issues = check_spec(loaded.spec, registry)
    if issues:
        raise SpecError(issues)
    return loaded


def json_schema() -> dict:
    schema = IntentSpec.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = "Airgraft firmware intent spec"
    return schema
