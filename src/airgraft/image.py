"""Read the version a firmware image declares about itself.

`airgraft release` refuses an image whose embedded version differs from the
spec, so a release can never be labelled with a version it does not contain.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

# MCUboot: struct image_header (bootutil/image.h)
MCUBOOT_MAGIC = 0x96F3B83D
# ESP-IDF: esp_image_header_t (24 bytes) + first segment header (8 bytes),
# then esp_app_desc_t at the start of the first segment.
ESP_IMAGE_MAGIC = 0xE9
ESP_APP_DESC_MAGIC = 0xABCD5432
ESP_APP_DESC_OFFSET = 0x20


@dataclass(frozen=True)
class ImageInfo:
    format: Literal["mcuboot", "esp-app"]
    version: str
    project: str | None = None


def _cstr(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")


def inspect_image(data: bytes) -> ImageInfo | None:
    """Return the format and version of an MCUboot or ESP-IDF app image, or None."""
    if len(data) >= 32 and struct.unpack_from("<I", data, 0)[0] == MCUBOOT_MAGIC:
        major, minor, revision, build = struct.unpack_from("<BBHI", data, 20)
        version = f"{major}.{minor}.{revision}" + (f"+{build}" if build else "")
        return ImageInfo("mcuboot", version)
    desc = ESP_APP_DESC_OFFSET
    if (
        len(data) >= desc + 0x50
        and data[0] == ESP_IMAGE_MAGIC
        and struct.unpack_from("<I", data, desc)[0] == ESP_APP_DESC_MAGIC
    ):
        version = _cstr(data[desc + 0x10 : desc + 0x30])
        project = _cstr(data[desc + 0x30 : desc + 0x50])
        return ImageInfo("esp-app", version, project)
    return None


def same_version(a: str | None, b: str | None) -> bool:
    """Compare versions as MCUmgr and ESP-IDF print them (0.1.0, 0.1.0.0, 0.1.0+0)."""
    if a is None or b is None:
        return False

    def norm(v: str) -> tuple[int, ...]:
        v = v.replace("+", ".")
        parts = [int(p) for p in v.split(".") if p.isdigit()]
        while len(parts) > 3 and parts[-1] == 0:
            parts.pop()
        return tuple(parts)

    try:
        return norm(a) == norm(b)
    except ValueError:
        return a == b
