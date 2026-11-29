"""Relay a verified release to devices over a local link.

The gateway trusts nothing it downloads: it verifies the manifest signature and
image digest first (:func:`airgraft.release.verify_channel`). The device then
applies its own check, because MCUboot only boots images signed with its key.

Per device, one update is::

    read slots -> upload to slot 1 -> mark for test -> reset
    -> reconnect -> confirmed and running the new version?   updated
                 -> running the old version again?            rolled back

The device confirms the new image itself after its self-test (see
firmware/nrf52840/src/main.c); the gateway only observes the result.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

from airgraft import keys
from airgraft.errors import GatewayError, VerifyError
from airgraft.image import same_version
from airgraft.release import Channel, VerifiedRelease, verify_channel

log = logging.getLogger("airgraft.gateway")


@dataclass
class SlotImage:
    slot: int
    version: str
    hash: bytes
    active: bool
    confirmed: bool
    pending: bool


class DeviceTransport(Protocol):
    async def connect(self) -> None: ...
    async def disconnect(self) -> None: ...
    async def read_images(self) -> list[SlotImage]: ...
    async def upload(
        self, image: bytes, progress: Callable[[int, int], None] | None = None
    ) -> None: ...
    async def mark_test(self, image_hash: bytes) -> None: ...
    async def reset(self) -> None: ...


class Outcome(StrEnum):
    UPDATED = "updated"
    UP_TO_DATE = "up-to-date"
    ALREADY_RUNNING = "already-running"
    ROLLED_BACK = "rolled-back"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class DeviceResult:
    device: str
    outcome: Outcome
    detail: str
    sequence: int | None = None
    version: str | None = None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeviceConfig(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    board: str
    firmware: str = Field(description="metadata.name of the firmware this device runs")
    transport: Literal["ble"] = "ble"
    address: str = Field(description="BLE address (or CoreBluetooth UUID on macOS)")


class GatewayConfig(_Strict):
    channel: str
    public_key: str
    state_dir: str = "~/.local/state/airgraft-gateway"
    poll_interval_s: int = Field(default=600, ge=10)
    reboot_wait_s: float = Field(default=8.0, ge=0)
    reconnect_attempts: int = Field(default=6, ge=1)
    max_attempts_per_release: int = Field(default=3, ge=1)
    devices: list[DeviceConfig] = Field(min_length=1)

    @classmethod
    def load(cls, path: Path) -> GatewayConfig:
        try:
            return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except (OSError, yaml.YAMLError, ValueError) as err:
            raise GatewayError(f"cannot load gateway config {path}: {err}") from None


class GatewayState:
    """Per-device record of the last delivered sequence and attempts per release."""

    def __init__(self, directory: Path):
        self.directory = directory.expanduser()

    def _path(self, device: str) -> Path:
        return self.directory / f"{device}.json"

    def load(self, device: str) -> dict:
        try:
            return json.loads(self._path(device).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"sequence": 0, "attempts": {}}

    def save(self, device: str, state: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._path(device).with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self._path(device))


def _active(images: list[SlotImage]) -> SlotImage | None:
    return next((image for image in images if image.active), None)


async def _reconnect(
    transport: DeviceTransport, attempts: int, wait_s: float, sleep: Callable[[float], Awaitable]
) -> bool:
    for _ in range(attempts):
        await sleep(wait_s)
        try:
            await transport.connect()
            return True
        except Exception as err:  # noqa: BLE001 - any link error means "not back yet"
            log.debug("reconnect failed: %s", err)
    return False


async def update_device(
    device: DeviceConfig,
    release: VerifiedRelease,
    transport: DeviceTransport,
    state: GatewayState,
    *,
    reboot_wait_s: float = 8.0,
    reconnect_attempts: int = 6,
    max_attempts: int = 3,
    sleep: Callable[[float], Awaitable] = asyncio.sleep,
) -> DeviceResult:
    manifest = release.manifest
    result = lambda outcome, detail: DeviceResult(  # noqa: E731
        device.id, outcome, detail, manifest.sequence, manifest.version
    )

    if (manifest.board, manifest.name) != (device.board, device.firmware):
        return result(
            Outcome.SKIPPED,
            f"channel carries {manifest.name} for {manifest.board}, device runs "
            f"{device.firmware} on {device.board}",
        )
    record = state.load(device.id)
    if record["sequence"] >= manifest.sequence:
        return result(Outcome.UP_TO_DATE, f"sequence {record['sequence']} already delivered")
    attempts = record["attempts"].get(str(manifest.sequence), 0)
    if attempts >= max_attempts:
        return result(Outcome.SKIPPED, f"gave up after {attempts} attempts at this release")
    record["attempts"][str(manifest.sequence)] = attempts + 1
    state.save(device.id, record)

    await transport.connect()
    try:
        before = _active(await transport.read_images())
        if before and same_version(before.version, manifest.version):
            if not before.confirmed:
                # Still in MCUboot test mode: it will revert at the next reset.
                return result(
                    Outcome.FAILED,
                    f"device runs {before.version} unconfirmed; MCUboot will revert it",
                )
            record["sequence"] = manifest.sequence
            state.save(device.id, record)
            return result(Outcome.ALREADY_RUNNING, f"device already runs {before.version}")

        total = len(release.image)
        await transport.upload(
            release.image, lambda offset, size: log.info("%s: %d/%d bytes", device.id, offset, size)
        )
        staged = next((i for i in await transport.read_images() if i.slot == 1), None)
        if staged is None or not same_version(staged.version, manifest.version):
            found = staged.version if staged else "nothing"
            return result(Outcome.FAILED, f"after uploading {total} bytes, slot 1 holds {found}")
        await transport.mark_test(staged.hash)
        await transport.reset()
    finally:
        try:
            await transport.disconnect()
        except Exception as err:  # noqa: BLE001 - the device may already be resetting
            log.debug("disconnect after reset: %s", err)

    if not await _reconnect(transport, reconnect_attempts, reboot_wait_s, sleep):
        return result(Outcome.FAILED, "device did not come back after reset")
    try:
        after = _active(await transport.read_images())
    finally:
        await transport.disconnect()

    if after and same_version(after.version, manifest.version) and after.confirmed:
        record["sequence"] = manifest.sequence
        state.save(device.id, record)
        return result(Outcome.UPDATED, f"{before.version if before else '?'} -> {after.version}")
    if after and before and same_version(after.version, before.version):
        # Record the sequence so a release the device rejected is not pushed again.
        record["sequence"] = manifest.sequence
        state.save(device.id, record)
        return result(Outcome.ROLLED_BACK, f"device reverted to {after.version}")
    found = f"{after.version} (confirmed={after.confirmed})" if after else "no active image"
    return result(Outcome.FAILED, f"after reset the device runs {found}")


TransportFactory = Callable[[DeviceConfig], DeviceTransport]


async def run_once(
    config: GatewayConfig, transport_factory: TransportFactory
) -> list[DeviceResult]:
    """Verify the channel once and update every configured device."""
    public_key = keys.load_public(Path(config.public_key).expanduser())
    release = verify_channel(Channel(config.channel), public_key)
    state = GatewayState(Path(config.state_dir))
    results = []
    for device in config.devices:
        try:
            outcome = await update_device(
                device,
                release,
                transport_factory(device),
                state,
                reboot_wait_s=config.reboot_wait_s,
                reconnect_attempts=config.reconnect_attempts,
                max_attempts=config.max_attempts_per_release,
            )
        except (GatewayError, VerifyError, OSError, TimeoutError) as err:
            outcome = DeviceResult(device.id, Outcome.FAILED, str(err))
        results.append(outcome)
    return results
