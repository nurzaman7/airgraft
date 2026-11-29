#!/usr/bin/env bash
# Build the ESP32-S3 manifest checks for the host and run them against a
# channel written by `airgraft release`. Runs inside espressif/idf, so it uses
# the same mbedTLS and cJSON sources as the firmware.
#
# usage: run.sh <channel-dir> <pubkey.pem> <name> <board> <other-pubkey.pem>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$here/../../firmware/esp32s3/main
work=${WORK:-/tmp/airgraft-host-test}
mbed=$IDF_PATH/components/mbedtls/mbedtls
cjson=$IDF_PATH/components/json/cJSON
mkdir -p "$work"

if [ ! -f "$work/mbedtls/library/libmbedcrypto.a" ]; then
  cmake -S "$mbed" -B "$work/mbedtls" -DCMAKE_BUILD_TYPE=Release \
    -DENABLE_TESTING=OFF -DENABLE_PROGRAMS=OFF -DGEN_FILES=OFF >/dev/null
  cmake --build "$work/mbedtls" --target mbedcrypto -j "$(nproc)" >/dev/null
fi

san="-fsanitize=address,undefined -fno-omit-frame-pointer"
cc -std=c11 -O1 $san -I "$cjson" -c "$cjson/cJSON.c" -o "$work/cJSON.o"
cc -std=c11 -O1 -Wall -Wextra -Werror $san -I "$src" -I "$mbed/include" -I "$cjson" \
  "$here/manifest_host_test.c" "$src/manifest.c" "$work/cJSON.o" \
  "$work/mbedtls/library/libmbedcrypto.a" -o "$work/manifest_host_test"
"$work/manifest_host_test" "$@"
