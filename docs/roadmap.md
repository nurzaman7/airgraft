# Roadmap

Tool first: the deterministic core comes before any AI, so whatever writes a
spec later (a person or a model) passes the same checks.

## v0.1: the deterministic core (this release)

- [x] Spec schema with board and sensor-catalog checks that report every problem
- [x] Render, and builds in pinned containers for ESP32-S3 (ESP-IDF v5.5.6) and
      nRF52840 (Zephyr v4.4.2); ESP32-S3 builds are reproducible on one host,
      and match in all code and data across x86-64 and ARM64
- [x] Signed releases: version check against the image, canonical manifest,
      ECDSA P-256 signature, in-toto provenance, increasing sequence numbers
- [x] ESP32-S3: pull over Wi-Fi with every check on the device, A/B slots,
      rollback on a failed self-test
- [x] nRF52840: MCUmgr SMP over Bluetooth LE, MCUboot swap, confirmed by the app
- [x] Gateway relay, tested against a simulated MCUboot device
- [x] `airgraft plan`: slot fit, path, transfer estimate, LoRaWAN what-ifs

## v0.2: on real hardware

- [ ] Run the gateway against an nRF52840 DK; measure Bluetooth throughput and
      replace the planning numbers in `links.yaml`
- [ ] ESP32-S3 end to end on real Wi-Fi from a public HTTPS channel
- [ ] Real drivers for `sht4x`, analog soil moisture and battery voltage
- [ ] Device status reporting (installed, rolled back, failed)
- [ ] Bluetooth pairing for the SMP service; production key handling guide

## v0.3: constrained links

- [ ] Gateway to node over LoRa for storage-limited devices
- [ ] Delta updates (detools or bpatch) with on-device patching
- [ ] MCUboot single-slot firmware-loader mode for small flash
- [ ] Duty-cycle-aware scheduling, using the `plan` model

## v0.4: natural language to spec

- [ ] A model writes a spec, never a binary, as structured output constrained
      by [spec.schema.json](spec.schema.json)
- [ ] A bounded repair loop on validator, compiler and test feedback
- [ ] An MCP server exposing `validate`, `plan`, `build` and `release` to any
      agent client
- [ ] An evaluation set of about 50 intents, scored in simulation
- [ ] A person approves every release; agents never hold signing keys

## v0.5: fleets

- [ ] Staged rollouts with health checks and automatic halt
- [ ] Manifest expiry and key rotation (TUF-style roles)
- [ ] SUIT manifest compatibility
- [ ] Hardware-in-the-loop CI
