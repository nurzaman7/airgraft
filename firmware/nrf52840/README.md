# nRF52840 DK firmware template

Zephyr v4.4.2 application for the `nrf52840dk` board profile, built with
sysbuild and MCUboot. `airgraft build` copies this directory, writes
`generated/` from a spec, and builds it in the `zephyrproject-rtos/ci:v0.29.1`
container (Zephyr SDK 1.0.1), using a workspace pinned by `west.yml`.

## What it does

- Samples every sensor in the spec on the spec's interval. Drivers are
  simulated in v0.1.
- Advertises the MCUmgr SMP service over Bluetooth LE as `ag-<name>`.
- Receives releases from a gateway (`airgraft gateway`). MCUboot boots a new
  image in test mode, and the app confirms it only after its self-test passes.
  Otherwise it reboots, and MCUboot restores the previous image.

## Two keys

- The **release key** (`airgraft keygen`) signs the channel manifest. The
  gateway checks it.
- The **MCUboot key** signs the image itself. The bootloader checks it, so a
  compromised gateway still cannot run unsigned code.

Without `--mcuboot-key`, builds use MCUboot's public development key. That key
is fine on a bench but not on deployed devices.

## First flash

`out/<name>-nrf52840dk/app/build/merged.hex` contains MCUboot and the app:

```bash
nrfutil device program --firmware merged.hex --options chip_erase_mode=ERASE_ALL
```

Later versions arrive through the gateway.
