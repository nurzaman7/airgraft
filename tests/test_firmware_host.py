"""Cross-check: the ESP32-S3 firmware's C manifest checks accept what `airgraft release` signs.

Runs tests/firmware/run.sh in the pinned ESP-IDF container. Skipped when Docker
or the image is not available locally; CI runs it in the firmware job.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import ROOT, esp_image

from airgraft import keys
from airgraft.build import TOOLCHAIN_IMAGES, _container_user, default_cache_dir
from airgraft.release import create_release
from airgraft.spec import load_spec

IDF_IMAGE = TOOLCHAIN_IMAGES["esp-idf"]


def _image_present() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(["docker", "image", "inspect", IDF_IMAGE], capture_output=True)
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(
    not _image_present(), reason=f"needs docker and {IDF_IMAGE} (pulled by `airgraft build`)"
)


def test_device_accepts_what_release_signs(tmp_path, registry, esp_spec_path):
    private_key, public_key = keys.generate(tmp_path / "keys")
    _, other_public = keys.generate(tmp_path / "other")
    create_release(
        load_spec(esp_spec_path), registry, esp_image("0.1.0"), private_key, tmp_path / "channel"
    )
    cache = default_cache_dir() / "host-test"
    cache.mkdir(parents=True, exist_ok=True)
    command = [
        "docker", "run", "--rm", *_container_user(),
        "-v", f"{ROOT}:/repo:ro", "-v", f"{tmp_path}:/data", "-v", f"{cache}:/work",
        "-e", "WORK=/work", IDF_IMAGE,
        "bash", "/repo/tests/firmware/run.sh", "/data/channel",
        f"/data/keys/{public_key.name}", "soil-node", "esp32s3-devkitc-1",
        f"/data/other/{Path(other_public).name}",
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, text=True, timeout=900)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "all device-side checks passed" in output
    print(result.stdout)
