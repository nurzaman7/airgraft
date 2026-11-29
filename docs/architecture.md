# Architecture

Airgraft borrows a split from software-defined networking. The intent (what the
firmware should do and how it may be updated) is data. Capabilities (what a
board's pins, radios and flash allow) are data too. A deterministic toolchain
compiles one against the other.

```mermaid
flowchart TB
    subgraph Intent["Intent plane"]
        SPEC["spec.yaml<br/>airgraft.dev/v1alpha1"]
        BOARD["board profile<br/>pins, buses, links, update slot"]
        CAT["sensor catalog"]
    end
    subgraph Build["Build and verification plane"]
        VAL["validate"] --> REN["render"] --> BLD["build in pinned container"]
        BLD --> REL["release<br/>version check, signed manifest, provenance"]
    end
    subgraph Deliver["Delivery plane"]
        CH[("channel")]
        DEV1["device pulls<br/>(ESP32-S3)"]
        GW["gateway relays<br/>(nRF52840)"]
    end
    SPEC --> VAL
    BOARD --> VAL
    CAT --> VAL
    REL --> CH
    CH --> DEV1
    CH --> GW
```

## Intent plane

**Spec** (`airgraft.dev/v1alpha1`, schema in [spec.schema.json](spec.schema.json)).
The spec names the firmware and its version, the board, the sensors and how
they connect, the sampling interval, and an update policy: `direct` or
`gateway` delivery, plus the channel URL. Unknown fields are rejected.

**Board profiles** (`src/airgraft/data/boards/*.yaml`). Each profile records:

- which pins exist and what each can do (`gpio`, `adc`);
- which pins are reserved, and why;
- the I2C buses and their pins;
- the board's radios, and the delivery mode each radio supports;
- the update scheme and slot size.

The slot sizes are tied to the firmware: a test checks the ESP32-S3 profile
against `firmware/esp32s3/partitions.csv`, and the nRF52840 profile follows the
Zephyr v4.4.2 board DTS.

**Sensor catalog** (`src/airgraft/data/components.yaml`). Each sensor has an
interface (`i2c`, `adc`, `gpio`), a default I2C address and its outputs.

`airgraft validate` checks a spec against all three and reports every problem
at once. These rules are what will keep a model-written spec honest when the
natural-language front end arrives (see the [roadmap](roadmap.md)).

## Build and verification plane

1. **Render** writes `generated/` into a copy of the firmware template:
   - `airgraft_config.h` holds the name, version, board, spec digest, sensor
     table, channel URL and release public key;
   - plus `airgraft.cmake` (ESP-IDF `PROJECT_VER`) or `airgraft.conf` (MCUboot
     image version, Bluetooth name).
2. **Build** runs in a pinned container:
   - `espressif/idf:v5.5.6`;
   - or `zephyrproject-rtos/ci:v0.29.1` with a Zephyr v4.4.2 workspace that is
     cached between builds.

   `build-info.json` records the image reference and digest, the source commit,
   the spec digest, and whether MCUboot's development key was used.

   ESP32-S3 builds use `CONFIG_APP_REPRODUCIBLE_BUILD`. Two builds on the same
   host produce identical images. Between an x86-64 and an ARM64 host, all code
   and data are identical, but 65 bytes differ: the ELF file hash ESP-IDF
   embeds, and the image checksum that covers it. MCUboot signs with ECDSA,
   whose signatures are randomised, so nRF52840 signed images differ between
   builds.
3. **Release** first reads the version the image declares about itself: the
   ESP-IDF `esp_app_desc_t`, or the MCUboot image header. It refuses the
   release unless that version matches the spec. It then writes the channel.

## Channel format

A channel is a directory served as static files over HTTPS. It holds one
firmware for one board.

```text
manifest.json         canonical JSON (sorted keys, no whitespace), the signed object
manifest.json.sig     ECDSA P-256 over SHA-256 of manifest.json, DER
provenance.json       in-toto Statement: spec, build environment, release record
images/<name>-<version>-<board>.bin
```

```json
{
  "schema": "airgraft.manifest/v1",
  "name": "soil-node",
  "board": "esp32s3-devkitc-1",
  "version": "0.1.0",
  "sequence": 1,
  "image": {"path": "images/soil-node-0.1.0-esp32s3-devkitc-1.bin", "size": 907920, "sha256": "…"},
  "update": {"scheme": "esp-ota-ab", "delivery": "direct"},
  "provenance": {"path": "provenance.json", "sha256": "…"}
}
```

`sequence` increases with every release. Readers remember the highest value
they have accepted and ignore anything at or below it. The provenance digest is
inside the signed manifest, so the provenance record is covered by the same
signature. Its format is described in [provenance.md](provenance.md).

## Delivery plane

### Direct (ESP32-S3)

```mermaid
sequenceDiagram
    participant D as ESP32-S3
    participant C as Channel (HTTPS)
    loop every check_interval_s
        D->>C: GET manifest.json, manifest.json.sig
        Note over D: verify signature (key compiled in)<br/>name, board, sequence > last seen
        D->>C: GET images/...bin
        Note over D: stream into idle OTA slot, SHA-256 as it goes,<br/>esp_ota_end validates the image
        Note over D: store sequence, set boot slot, restart
    end
    Note over D: new image boots "pending verify":<br/>self-test passes -> keep, else roll back
```

The manifest checks live in `firmware/esp32s3/main/manifest.c`. That file has
no ESP-IDF dependencies, so `tests/test_firmware_host.py` compiles it on a host
against the same mbedTLS and cJSON sources. The test feeds it releases written
by the Python tool, and checks that tampered ones are rejected.

### Gateway (nRF52840)

```mermaid
sequenceDiagram
    participant G as Gateway
    participant C as Channel
    participant N as nRF52840 (MCUboot)
    G->>C: fetch manifest, signature, image, provenance
    Note over G: verify signature, digest, provenance digest
    G->>N: read slots (MCUmgr SMP over BLE)
    G->>N: upload image to slot 1
    G->>N: mark for test (image hash), reset
    Note over N: MCUboot checks the image signature, swaps it in;<br/>app self-test, then boot_write_img_confirmed()
    G->>N: reconnect, read slots
    Note over G: confirmed new version: updated<br/>old version back: rolled back (not retried)<br/>no answer: retried, up to max_attempts_per_release
```

The relay logic (`src/airgraft/gateway/relay.py`) is written against a
transport interface. `smp_ble.py` implements it with `smpclient` over
Bluetooth LE. `sim.py` simulates an MCUboot device (slots, test, confirm,
revert) so every outcome can be tested without hardware.

## What is deliberately not here yet

- **Real sensor drivers.** The firmware samples simulated values from the spec's
  sensor table.
- **Delta updates and LoRa delivery.** `airgraft plan --lora` estimates
  LoRaWAN FUOTA time, to show why they matter.
- **Fleet rollout and device status reporting.**
- **The natural-language front end.**

The [roadmap](roadmap.md) orders them.
