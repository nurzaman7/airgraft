#pragma once

#include <stdbool.h>

#include "esp_err.h"
#include "freertos/FreeRTOS.h"

/* Wi-Fi station mode. Credentials are read from NVS (namespace "airgraft",
 * keys "wifi_ssid" and "wifi_pass"), never compiled in: images are published to
 * a channel, and anything compiled into them is public. See ../README.md. */
esp_err_t net_start(void);
bool net_wait_connected(TickType_t timeout);
