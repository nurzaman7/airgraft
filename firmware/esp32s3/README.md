# ESP32-S3 firmware template

ESP-IDF v5.5 project for the `esp32s3-devkitc-1` board profile. `airgraft build`
copies this directory, writes `generated/` from a spec, and builds it in the
`espressif/idf:v5.5.6` container.

## What it does

- Samples every sensor in the spec on the spec's interval. Drivers are
  simulated in v0.1.
- Polls `<channel>/manifest.json` and `manifest.json.sig` every
  `check_interval_s`, and installs a release only after these checks pass:
  - ECDSA P-256 signature over the manifest;
  - firmware name and board;
  - a sequence number newer than the last one seen (stored in NVS);
  - the image path, its size against the OTA slot, and its SHA-256 while streaming;
  - ESP-IDF's own image validation.
- Boots a new image as "pending verify" and keeps it only if the self-test
  passes. Otherwise the bootloader rolls back.

## First flash

Wi-Fi credentials are read from NVS, never compiled in, because release images
are public. Create the NVS partition once per device:

```bash
cat > wifi.csv <<'EOF'
key,type,encoding,value
airgraft,namespace,,
wifi_ssid,data,string,YourNetwork
wifi_pass,data,string,YourPassword
EOF
docker run --rm -v "$PWD:/w" -w /w espressif/idf:v5.5.6 \
  python -m esp_idf_nvs_partition_gen generate wifi.csv wifi.bin 0x6000
```

Then flash the bootloader, partition table, app and NVS. Run this from
`out/<name>-esp32s3-devkitc-1/app/build`:

```bash
esptool.py --chip esp32s3 -p /dev/ttyUSB0 write_flash \
  0x0 bootloader/bootloader.bin 0x8000 partition_table/partition-table.bin \
  0xf000 ota_data_initial.bin 0x20000 airgraft_esp32s3.bin 0x9000 ../../../../wifi.bin
```

Later versions arrive over the air from the channel.
