# Security model

Airgraft v0.1 is pre-alpha. This page lists what each check protects against,
and the gaps that remain before deployment.

## Keys

| Key | Signs | Checked by | Made with |
| --- | --- | --- | --- |
| Release key (ECDSA P-256) | `manifest.json` in a channel | ESP32-S3 firmware (key compiled in), gateway, `airgraft verify` | `airgraft keygen` |
| MCUboot key (ECDSA P-256) | the nRF52840 image itself | MCUboot on the device, at every boot | `--mcuboot-key`; defaults to MCUboot's public development key |

Neither key is ever given to a device or a gateway. Private keys are written
with mode 0600 and are ignored by git.

## What the checks stop

| Threat | Stopped by |
| --- | --- |
| Modified image on the host or in transit | SHA-256 in the signed manifest (device, gateway) |
| Modified manifest | ECDSA signature over the exact manifest bytes |
| Replaying an older signed release | `sequence` must exceed the last accepted value (NVS on ESP32-S3, gateway state for nRF52840) |
| A release for other firmware or another board | name and board in the signed manifest must match the build |
| Path tricks in the manifest | image path must be `images/<safe name>`, checked by device and gateway |
| A mislabelled release | `airgraft release` reads the version inside the image and refuses a mismatch |
| A new image that does not work | it boots on probation: ESP-IDF rollback and MCUboot test mode keep it only if its self-test passes |
| A gateway pushing unsigned code (nRF52840) | MCUboot boots only images signed with its key |
| Credentials leaking through public images | Wi-Fi credentials live in NVS, never in the image |

The device-side checks on the ESP32-S3 are tested by compiling them on a host
against the firmware's mbedTLS and cJSON. The test feeds them releases signed
by the tool, plus tampered copies (`tests/test_firmware_host.py`).

## Known gaps

1. **Development MCUboot key by default.** nRF52840 builds without
   `--mcuboot-key` are signed with MCUboot's published development key, which
   anyone can use. `build-info.json` records this, and both `airgraft build` and
   `airgraft verify` warn.
2. **Unauthenticated SMP over Bluetooth.** Anyone in radio range can upload an
   image signed with the device's MCUboot key, or reset the device. That
   includes an older signed image, which is a downgrade. MCUboot's downgrade
   prevention only works in overwrite-only mode, which gives up rollback.
   Planned: Bluetooth pairing with MCUmgr permission checks, and a hardware
   security counter.
3. **No secure boot on the ESP32-S3 template.** The running app checks
   releases, but the bootloader does not check app signatures. Anyone with
   serial access can flash anything. For deployment, enable Secure Boot v2 and
   flash encryption.
4. **Freeze attacks.** Whoever controls the channel host can keep serving the
   current manifest and withhold updates. Manifests have no expiry yet; a
   TUF-style timestamp role is on the roadmap.
5. **Key management.** Keys are PEM files on disk. There is no HSM or KMS
   support, offline signing or key rotation yet.
6. **No device status for direct delivery.** Devices log results but do not
   report them anywhere yet.
7. **Channel atomicity.** `airgraft release` writes the files in a safe order,
   but a sync tool can still upload them out of order. A device that sees a new
   manifest with an old signature rejects it and retries later. Publish
   channels atomically: upload to a new prefix, then switch.

Report security issues privately to the maintainer, not in public issues.
