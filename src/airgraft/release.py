"""Releases and channels.

A channel is a directory (served as static files over HTTPS) holding the
current release of one firmware for one board::

    manifest.json        canonical JSON, the thing that is signed
    manifest.json.sig    ECDSA P-256 / SHA-256 signature over manifest.json, DER
    provenance.json      what produced the image (spec, toolchain, source)
    images/<file>.bin    the firmware image

Devices on direct delivery and gateways read the same files and apply the same
checks: signature, schema, path, size and SHA-256 digest, then a sequence
number that must increase (replay protection).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from airgraft import __version__, keys
from airgraft.errors import ReleaseError, VerifyError
from airgraft.image import inspect_image, same_version
from airgraft.registry import Registry
from airgraft.spec import NAME_PATTERN, LoadedSpec

MANIFEST_SCHEMA = "airgraft.manifest/v1"
IMAGE_PATH_PATTERN = r"^images/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$"
MAX_MANIFEST_BYTES = 2048  # firmware/esp32s3 reads at most this much
MAX_SIGNATURE_BYTES = 128
MAX_IMAGE_BYTES = 16 * 1024 * 1024


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ManifestImage(_Strict):
    path: str = Field(pattern=IMAGE_PATH_PATTERN)
    size: int = Field(gt=0, le=MAX_IMAGE_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ManifestProvenance(_Strict):
    path: Literal["provenance.json"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ManifestUpdate(_Strict):
    scheme: Literal["esp-ota-ab", "mcuboot-swap"]
    delivery: Literal["direct", "gateway"]


class Manifest(_Strict):
    schema_: Literal["airgraft.manifest/v1"] = Field(alias="schema")
    name: str = Field(pattern=NAME_PATTERN)
    board: str
    version: str
    sequence: int = Field(ge=1, le=2**32 - 1)
    image: ManifestImage
    update: ManifestUpdate
    provenance: ManifestProvenance


def canonical_json(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _now() -> datetime:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        return datetime.fromtimestamp(int(epoch), tz=UTC)
    return datetime.now(tz=UTC).replace(microsecond=0)


# --------------------------------------------------------------------------- reading


class Channel:
    """Read-only access to a channel in a local directory or behind http(s)."""

    def __init__(self, location: str | Path, timeout_s: float = 30.0):
        self.location = str(location)
        self.timeout_s = timeout_s
        self._is_url = self.location.startswith(("http://", "https://"))
        if not self._is_url:
            self._root = Path(self.location.removeprefix("file://")).expanduser()

    def read(self, relative: str, max_bytes: int) -> bytes:
        if relative not in ("manifest.json", "manifest.json.sig", "provenance.json") and not (
            re.match(IMAGE_PATH_PATTERN, relative)
        ):
            raise VerifyError(f"refusing to read unexpected channel path {relative!r}")
        if self._is_url:
            url = f"{self.location.rstrip('/')}/{relative}"
            try:
                with urllib.request.urlopen(url, timeout=self.timeout_s) as response:  # noqa: S310
                    data = response.read(max_bytes + 1)
            except urllib.error.URLError as err:
                raise VerifyError(f"cannot fetch {url}: {err}") from None
        else:
            path = self._root / relative
            try:
                with path.open("rb") as handle:
                    data = handle.read(max_bytes + 1)
            except OSError as err:
                raise VerifyError(f"cannot read {path}: {err.strerror}") from None
        if len(data) > max_bytes:
            raise VerifyError(f"{relative} is larger than {max_bytes} bytes")
        return data


@dataclass
class VerifiedRelease:
    manifest: Manifest
    manifest_bytes: bytes
    image: bytes
    provenance: dict


def read_manifest(channel: Channel, public_key) -> tuple[Manifest, bytes]:
    manifest_bytes = channel.read("manifest.json", MAX_MANIFEST_BYTES)
    signature = channel.read("manifest.json.sig", MAX_SIGNATURE_BYTES)
    if not keys.verify(public_key, manifest_bytes, signature):
        raise VerifyError("manifest signature does not verify with the given public key")
    try:
        manifest = Manifest.model_validate_json(manifest_bytes)
    except ValidationError as err:
        raise VerifyError(f"signed manifest is malformed: {err}") from None
    return manifest, manifest_bytes


def verify_channel(channel: Channel, public_key) -> VerifiedRelease:
    """Apply every check a device or gateway applies before installing a release."""
    manifest, manifest_bytes = read_manifest(channel, public_key)
    image = channel.read(manifest.image.path, manifest.image.size)
    if len(image) != manifest.image.size:
        raise VerifyError(f"image is {len(image)} bytes, manifest says {manifest.image.size}")
    if _sha256(image) != manifest.image.sha256:
        raise VerifyError("image SHA-256 does not match the manifest")
    provenance_bytes = channel.read("provenance.json", 256 * 1024)
    if _sha256(provenance_bytes) != manifest.provenance.sha256:
        raise VerifyError("provenance.json does not match the manifest digest")
    return VerifiedRelease(manifest, manifest_bytes, image, json.loads(provenance_bytes))


# --------------------------------------------------------------------------- writing


@dataclass
class ReleaseResult:
    channel: Path
    manifest: Manifest
    previous_sequence: int | None


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def create_release(
    loaded: LoadedSpec,
    registry: Registry,
    image: bytes,
    private_key_path: Path,
    channel_dir: Path,
    build_info: dict | None = None,
    sequence: int | None = None,
    force: bool = False,
) -> ReleaseResult:
    spec = loaded.spec
    board = registry.board(spec.spec.board)
    meta = spec.metadata

    if len(image) > board.update.max_image_size:
        raise ReleaseError(
            f"image is {len(image)} bytes; the {board.id} update slot holds "
            f"{board.update.max_image_size}"
        )
    info = inspect_image(image)
    if info is None or info.format != board.image_format:
        found = info.format if info else "unrecognised"
        raise ReleaseError(f"expected a {board.image_format} image for {board.id}, got {found}")
    if not same_version(info.version, meta.version):
        raise ReleaseError(
            f"the image reports version {info.version} but the spec says {meta.version}; "
            "rebuild from this spec"
        )

    private_key = keys.load_private(private_key_path)
    public_key = private_key.public_key()

    previous: Manifest | None = None
    if (channel_dir / "manifest.json").exists():
        try:
            previous, _ = read_manifest(Channel(channel_dir), public_key)
        except VerifyError as err:
            raise ReleaseError(
                f"the channel already holds a release this key cannot verify ({err}); "
                "use a new channel directory"
            ) from None
        if (previous.name, previous.board) != (meta.name, board.id):
            raise ReleaseError(
                f"the channel carries {previous.name} for {previous.board}; "
                "one channel holds one firmware for one board"
            )
        if _version_tuple(meta.version) <= _version_tuple(previous.version) and not force:
            raise ReleaseError(
                f"version {meta.version} is not newer than the released {previous.version} "
                "(bump metadata.version, or pass --force)"
            )

    previous_sequence = previous.sequence if previous else None
    if sequence is None:
        sequence = (previous_sequence or 0) + 1
    if previous_sequence is not None and sequence <= previous_sequence:
        raise ReleaseError(f"sequence {sequence} must be greater than {previous_sequence}")

    image_rel = f"images/{meta.name}-{meta.version}-{board.id}.bin"
    image_sha = _sha256(image)
    provenance = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": image_rel, "digest": {"sha256": image_sha}}],
        "predicateType": "https://github.com/nurzaman7/airgraft/blob/main/docs/provenance.md",
        "predicate": {
            "spec": {
                "file": loaded.path.name,
                "sha256": loaded.sha256,
                "document": spec.model_dump(mode="json"),
            },
            "build": build_info
            or {"note": "image supplied directly; build environment not recorded"},
            "release": {
                "tool": f"airgraft {__version__}",
                "created": _now().isoformat().replace("+00:00", "Z"),
                "key_id": keys.key_id(public_key),
                "sequence": sequence,
            },
        },
    }
    provenance_bytes = json.dumps(provenance, indent=2, sort_keys=True).encode() + b"\n"

    manifest = Manifest.model_validate(
        {
            "schema": MANIFEST_SCHEMA,
            "name": meta.name,
            "board": board.id,
            "version": meta.version,
            "sequence": sequence,
            "image": {"path": image_rel, "size": len(image), "sha256": image_sha},
            "update": {"scheme": board.update.scheme, "delivery": spec.spec.update.delivery},
            "provenance": {"path": "provenance.json", "sha256": _sha256(provenance_bytes)},
        }
    )
    manifest_bytes = canonical_json(manifest.model_dump(mode="json", by_alias=True))
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise ReleaseError("manifest is larger than devices accept")
    signature = keys.sign(private_key, manifest_bytes)

    # Image and provenance first, manifest last, so a reader never sees a
    # manifest that points at files that are not there yet.
    _atomic_write(channel_dir / image_rel, image)
    _atomic_write(channel_dir / "provenance.json", provenance_bytes)
    _atomic_write(channel_dir / "manifest.json.sig", signature)
    _atomic_write(channel_dir / "manifest.json", manifest_bytes)
    return ReleaseResult(channel_dir, manifest, previous_sequence)
