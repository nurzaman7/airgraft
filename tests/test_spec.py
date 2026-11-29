import json
from pathlib import Path

import pytest
import yaml

from airgraft.errors import SpecError
from airgraft.spec import check_spec, json_schema, load_spec, parse_spec

ROOT = Path(__file__).resolve().parents[1]


def spec_with(base: Path, **changes) -> bytes:
    """Load an example spec, apply dotted-path changes, return YAML bytes."""
    doc = yaml.safe_load(base.read_text())
    for dotted, value in changes.items():
        node = doc
        keys = dotted.split(".")
        for key in keys[:-1]:
            node = node[int(key)] if isinstance(node, list) else node[key]
        last = keys[-1]
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    return yaml.safe_dump(doc).encode()


def issues_for(raw: bytes, registry) -> list[str]:
    return check_spec(parse_spec(raw).spec, registry)


def test_examples_are_valid(registry, esp_spec_path, nrf_spec_path):
    for path in (esp_spec_path, nrf_spec_path):
        assert check_spec(load_spec(path).spec, registry) == []


def test_unknown_field_is_rejected(esp_spec_path):
    raw = spec_with(esp_spec_path, **{"spec.sampling.jitter_s": 5})
    with pytest.raises(SpecError) as err:
        parse_spec(raw)
    assert any("jitter_s" in issue for issue in err.value.issues)


def test_version_must_fit_mcuboot(esp_spec_path):
    with pytest.raises(SpecError):
        parse_spec(spec_with(esp_spec_path, **{"metadata.version": "256.0.0"}))
    with pytest.raises(SpecError):
        parse_spec(spec_with(esp_spec_path, **{"metadata.version": "1.0"}))


def test_unknown_board(esp_spec_path, registry):
    issues = issues_for(spec_with(esp_spec_path, **{"spec.board": "arduino-uno"}), registry)
    assert issues and "unknown board" in issues[0]


def test_reserved_pin_is_rejected(esp_spec_path, registry):
    raw = spec_with(esp_spec_path, **{"spec.sensors.0.pins": {"signal": "GPIO19"}})
    assert any("reserved" in i and "USB" in i for i in issues_for(raw, registry))


def test_adc_sensor_needs_adc_pin(esp_spec_path, registry):
    # GPIO12 is on ADC2, which is unusable with Wi-Fi, so the board lists it as GPIO only.
    raw = spec_with(esp_spec_path, **{"spec.sensors.0.pins": {"signal": "GPIO12"}})
    assert any("cannot be used as adc" in i for i in issues_for(raw, registry))


def test_pin_conflict(esp_spec_path, registry):
    raw = spec_with(esp_spec_path, **{"spec.sensors.1.pins": {"signal": "GPIO4"}})
    assert any("already used by sensor soil" in i for i in issues_for(raw, registry))


def test_analog_sensor_cannot_take_i2c_bus_pin(esp_spec_path, registry):
    raw = spec_with(esp_spec_path, **{"spec.sensors.0.pins": {"signal": "GPIO8"}})
    assert any("GPIO8" in i for i in issues_for(raw, registry))


def test_i2c_address_conflict(esp_spec_path, registry):
    doc = yaml.safe_load(esp_spec_path.read_text())
    doc["spec"]["sensors"].append({"id": "air2", "type": "sht4x", "bus": "i2c0"})
    issues = issues_for(yaml.safe_dump(doc).encode(), registry)
    assert any("0x44" in i for i in issues)


def test_delivery_must_match_board_links(nrf_spec_path, registry):
    raw = spec_with(nrf_spec_path, **{"spec.update.delivery": "direct"})
    assert any("does not support 'direct'" in i for i in issues_for(raw, registry))


def test_channel_must_be_https(esp_spec_path, registry):
    raw = spec_with(esp_spec_path, **{"spec.update.channel": "http://10.0.0.5/channel"})
    assert any("use https" in i for i in issues_for(raw, registry))
    raw = spec_with(
        esp_spec_path,
        **{
            "spec.update.channel": "http://10.0.0.5/channel",
            "spec.update.allow_insecure_http": True,
        },
    )
    assert issues_for(raw, registry) == []


def test_all_issues_reported_at_once(esp_spec_path, registry):
    raw = spec_with(
        esp_spec_path,
        **{
            "spec.sensors.0.pins": {"signal": "GPIO19"},
            "spec.sensors.1.type": "geiger_counter",
            "spec.update.channel": "ftp://example.com",
        },
    )
    assert len(issues_for(raw, registry)) == 3


def test_committed_schema_is_current():
    committed = json.loads((ROOT / "docs" / "spec.schema.json").read_text())
    assert committed == json_schema(), "run: airgraft schema > docs/spec.schema.json"
