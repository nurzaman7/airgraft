import pytest

from airgraft.errors import RenderError
from airgraft.render import c_string, render
from airgraft.spec import load_spec


def test_c_string_escaping():
    assert c_string('a"b\\c\nd') == '"a\\"b\\\\c\\nd"'
    with pytest.raises(RenderError):
        c_string("café")


def test_esp32_render(tmp_path, registry, esp_spec_path, keypair):
    loaded = load_spec(esp_spec_path)
    board = registry.board(loaded.spec.spec.board)
    pub = keypair[1].read_bytes()
    paths = {p.name: p for p in render(loaded, board, registry, tmp_path, pub)}
    header = paths["airgraft_config.h"].read_text()
    assert '#define AIRGRAFT_APP_VERSION "0.1.0"' in header
    assert '{ "soil", "soil_moisture_analog", "adc", "GPIO4", 0x00u }' in header
    assert '{ "air", "sht4x", "i2c", "i2c0", 0x44u }' in header
    assert "#define AIRGRAFT_UPDATE_DIRECT 1" in header
    assert '"https://updates.example.com/airgraft/soil-node-esp32s3"' in header
    assert "-----BEGIN PUBLIC KEY-----\\n" in header
    assert 'set(PROJECT_VER "0.1.0")' in paths["airgraft.cmake"].read_text()


def test_direct_delivery_requires_pubkey(tmp_path, registry, esp_spec_path):
    loaded = load_spec(esp_spec_path)
    with pytest.raises(RenderError, match="public key"):
        render(loaded, registry.board(loaded.spec.spec.board), registry, tmp_path)


def test_zephyr_render(tmp_path, registry, nrf_spec_path):
    loaded = load_spec(nrf_spec_path)
    paths = {p.name: p for p in render(loaded, registry.board("nrf52840dk"), registry, tmp_path)}
    conf = paths["airgraft.conf"].read_text()
    assert 'CONFIG_MCUBOOT_IMGTOOL_SIGN_VERSION="0.1.0+0"' in conf
    assert 'CONFIG_BT_DEVICE_NAME="ag-soil-node-ble"' in conf
    assert "#define AIRGRAFT_UPDATE_DIRECT 0" in paths["airgraft_config.h"].read_text()
