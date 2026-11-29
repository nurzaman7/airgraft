import json

from conftest import EXAMPLES, esp_image

from airgraft.cli import main


def test_validate_examples(capsys):
    assert main(["validate", *map(str, sorted(EXAMPLES.glob("soil-node-*.yaml")))]) == 0
    assert capsys.readouterr().out.count(": ok") == 2


def test_validate_reports_problems(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text((EXAMPLES / "soil-node-esp32s3.yaml").read_text().replace("GPIO4", "GPIO19"))
    assert main(["validate", str(bad)]) == 1
    assert "reserved" in capsys.readouterr().out


def test_plan_json(capsys):
    assert main(["plan", str(EXAMPLES / "soil-node-nrf52840.yaml"), "--size", "250000",
                 "--lora", "--json"]) == 0  # fmt: skip
    plan = json.loads(capsys.readouterr().out)
    assert plan["fits"] and plan["transfer"]["link"] == "ble"
    assert [e["link"] for e in plan["what_if"]] == [
        "lora-eu868-sf7",
        "lora-eu868-sf9",
        "lora-eu868-sf12",
    ]


def test_keygen_release_verify(tmp_path, capsys):
    keys_dir = tmp_path / "keys"
    assert main(["keygen", "--out-dir", str(keys_dir)]) == 0
    image = tmp_path / "app.bin"
    image.write_bytes(esp_image("0.1.0"))
    channel = tmp_path / "channel"
    spec = str(EXAMPLES / "soil-node-esp32s3.yaml")
    assert main(["release", spec, "--image", str(image),
                 "--key", str(keys_dir / "airgraft-signing.key.pem"),
                 "--channel", str(channel)]) == 0  # fmt: skip
    assert main(["verify", str(channel), "--pubkey",
                 str(keys_dir / "airgraft-signing.pub.pem")]) == 0  # fmt: skip
    assert "ok: soil-node 0.1.0" in capsys.readouterr().out


def test_build_dry_run_pins_toolchains(capsys):
    assert main(["build", str(EXAMPLES / "soil-node-nrf52840.yaml"), "--dry-run"]) == 0
    command = capsys.readouterr().out
    assert "ghcr.io/zephyrproject-rtos/ci:v0.29.1" in command
    assert "nrf52840dk/nrf52840" in command
