from __future__ import annotations

import struct
from pathlib import Path

import pytest

from airgraft import keys
from airgraft.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture
def registry():
    return load_registry()


@pytest.fixture
def esp_spec_path() -> Path:
    return EXAMPLES / "soil-node-esp32s3.yaml"


@pytest.fixture
def nrf_spec_path() -> Path:
    return EXAMPLES / "soil-node-nrf52840.yaml"


@pytest.fixture
def keypair(tmp_path):
    private_path, public_path = keys.generate(tmp_path / "keys")
    return private_path, public_path


def esp_image(version: str, project: str = "airgraft_esp32s3", size: int = 4096) -> bytes:
    """Bytes laid out like an ESP-IDF app image: header, segment header, esp_app_desc_t."""
    data = bytearray(size)
    data[0] = 0xE9
    struct.pack_into("<I", data, 0x20, 0xABCD5432)
    data[0x30 : 0x30 + len(version)] = version.encode()
    data[0x50 : 0x50 + len(project)] = project.encode()
    return bytes(data)
