# Airgraft

[![CI](https://github.com/nurzaman7/airgraft/actions/workflows/ci.yml/badge.svg)](https://github.com/nurzaman7/airgraft/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**Software-defined OTA for microcontrollers.** Describe a firmware as a spec,
build it in a pinned toolchain, sign it, and deliver it. A device either pulls
it over Wi-Fi, or a gateway pushes it over Bluetooth LE to a device that cannot
reach the internet. Every hop checks the release before it is installed, and a
new image is kept only if it passes its own self-test.

> **Status: pre-alpha (v0.1).** The spec, build, signed release, verification
> and gateway relay work and are tested in CI. Sensor drivers are simulated, and
> the Bluetooth gateway has not been validated on hardware yet. See the
> [roadmap](docs/roadmap.md).

## Why

Firmware update tools start from "here is a binary". Code generators stop at
"it compiles on my desk". Airgraft makes a declarative spec the source of truth
and puts a verification gate between generated firmware and a fleet. The spec
is checked against the board's pins, buses, links and flash slots. The build
runs in a pinned container. The release carries a signed manifest and a
provenance record.

A natural-language front end is planned. It will write specs, not binaries, so
everything it produces passes through the same checks.

## How it works

```mermaid
flowchart LR
    S["spec.yaml"] --> V["validate<br/>board profile + catalog"]
    V --> R["render<br/>generated C config"]
    R --> B["build<br/>pinned container"]
    B --> P["release<br/>signed manifest + provenance"]
    P --> C[("channel<br/>static HTTPS")]
    C -- "pull over Wi-Fi" --> E["ESP32-S3<br/>A/B slots, rollback"]
    C --> G["gateway<br/>verifies, then relays"]
    G -- "MCUmgr SMP over BLE" --> N["nRF52840<br/>MCUboot swap + confirm"]
```

| Board | Toolchain | Delivery | Update scheme |
| --- | --- | --- | --- |
| `esp32s3-devkitc-1` | ESP-IDF v5.5.6 | direct: the device pulls over Wi-Fi | two OTA slots, bootloader rollback |
| `nrf52840dk` | Zephyr v4.4.2, SDK 1.0.1 | gateway: MCUmgr SMP over Bluetooth LE | MCUboot swap, confirmed by the app |

## Quick start

You need Python 3.11+ and Docker. The first Zephyr build downloads a 6 GB
toolchain image and a Zephyr workspace; later builds reuse both.

```bash
git clone https://github.com/nurzaman7/airgraft && cd airgraft
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

airgraft validate examples/soil-node-esp32s3.yaml
airgraft keygen --out-dir keys                       # release signing key pair
airgraft build examples/soil-node-esp32s3.yaml --pubkey keys/airgraft-signing.pub.pem
airgraft plan examples/soil-node-esp32s3.yaml --image out/soil-node-esp32s3-devkitc-1/firmware.bin
airgraft release examples/soil-node-esp32s3.yaml \
  --build-dir out/soil-node-esp32s3-devkitc-1 \
  --key keys/airgraft-signing.key.pem --channel channel/soil-node-esp32s3
airgraft verify channel/soil-node-esp32s3 --pubkey keys/airgraft-signing.pub.pem
```

Publish the channel directory at the URL in the spec's `update.channel`. Any
static HTTPS host works. Devices check it every `check_interval_s`.

For the nRF52840, build and release `examples/soil-node-nrf52840.yaml` the same
way. Then run a gateway next to the devices:

```bash
pip install -e ".[ble]"
airgraft gateway examples/gateway.yaml --once
```

First-flash instructions: [ESP32-S3](firmware/esp32s3/README.md),
[nRF52840](firmware/nrf52840/README.md).

## The spec

```yaml
apiVersion: airgraft.dev/v1alpha1
kind: Firmware
metadata:
  name: soil-node
  version: 0.1.0
spec:
  board: esp32s3-devkitc-1
  sensors:
    - {id: soil, type: soil_moisture_analog, pins: {signal: GPIO4}}
    - {id: air, type: sht4x, bus: i2c0}
  sampling: {interval_s: 300}
  update:
    delivery: direct
    channel: https://updates.example.com/airgraft/soil-node-esp32s3
```

`airgraft validate` reports every problem at once. It rejects:

- unknown fields;
- pins that are reserved, missing, or already used, or that lack the needed
  capability (for example, ADC2 pins while Wi-Fi runs);
- I2C address clashes;
- a delivery mode the board's radios cannot carry;
- a channel that is not HTTPS.

The JSON Schema is in [docs/spec.schema.json](docs/spec.schema.json).

## Commands

| Command | What it does |
| --- | --- |
| `validate` | Check specs against the schema, board profiles and sensor catalog |
| `boards`, `components` | List supported boards and sensors |
| `render` | Write the generated firmware config for a spec |
| `build` | Build in a pinned container; writes `firmware.bin` and `build-info.json` |
| `plan` | Check the image fits the update slot and estimate the transfer (`--lora` adds LoRaWAN what-ifs) |
| `keygen` | Create an ECDSA P-256 release key pair |
| `release` | Check the image's embedded version, sign the manifest, write provenance to a channel |
| `verify` | Check a channel exactly as a device or gateway does |
| `gateway` | Relay releases to Bluetooth devices and report updated, rolled back or failed |

## Repository layout

```text
src/airgraft/          the CLI and library: spec, render, build, plan, release, gateway
src/airgraft/data/     board profiles, sensor catalog, link models
firmware/esp32s3/      ESP-IDF template: Wi-Fi pull, manifest checks, rollback
firmware/nrf52840/     Zephyr template: MCUmgr SMP over BLE, MCUboot confirm
examples/              example specs and a gateway config
docs/                  architecture, security model, roadmap, spec schema
tests/                 unit and end-to-end tests (gateway runs against a simulated MCUboot device)
```

## Documentation

- [Architecture](docs/architecture.md): the three planes, data formats, the gateway sequence
- [Security model](docs/security.md): what each check protects against, and the known gaps
- [Roadmap](docs/roadmap.md)

## License

Apache-2.0. `firmware/nrf52840/src/bluetooth.c` is adapted from Zephyr (Apache-2.0).
