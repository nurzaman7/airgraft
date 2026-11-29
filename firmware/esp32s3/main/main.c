/* Airgraft firmware template for ESP32-S3.
 *
 * Boot: confirm or roll back a freshly installed image, then sample sensors
 * and, when Wi-Fi credentials are provisioned, poll the release channel.
 */
#include <inttypes.h>

#include "airgraft_config.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "net.h"
#include "nvs_flash.h"
#include "ota_client.h"
#include "sensors.h"

static const char *TAG = "airgraft";

static TickType_t seconds(uint32_t s)
{
    return pdMS_TO_TICKS((uint64_t)s * 1000u);
}

/* A new image boots in ESP_OTA_IMG_PENDING_VERIFY. Keep it only if the
 * self-test passes; otherwise the bootloader returns to the previous image. */
static void confirm_if_pending(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(running, &state) != ESP_OK ||
        state != ESP_OTA_IMG_PENDING_VERIFY) {
        return;
    }
    if (sensors_self_test()) {
        ESP_LOGI(TAG, "self-test passed, keeping %s", AIRGRAFT_APP_VERSION);
        esp_ota_mark_app_valid_cancel_rollback();
    } else {
        ESP_LOGE(TAG, "self-test failed, rolling back");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}

static void sampling_task(void *arg)
{
    for (uint32_t tick = 0;; tick++) {
        sensors_sample_all(tick);
        vTaskDelay(seconds(AIRGRAFT_SAMPLE_INTERVAL_S));
    }
}

static void update_task(void *arg)
{
    for (;;) {
        if (net_wait_connected(seconds(60))) {
            if (airgraft_ota_check_and_apply() == AIRGRAFT_OTA_APPLIED) {
                ESP_LOGI(TAG, "update installed, restarting");
                vTaskDelay(seconds(1));
                esp_restart();
            }
        }
        vTaskDelay(seconds(AIRGRAFT_UPDATE_CHECK_INTERVAL_S));
    }
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    ESP_LOGI(TAG, "%s %s on %s (spec %.12s)", AIRGRAFT_APP_NAME, AIRGRAFT_APP_VERSION,
             AIRGRAFT_BOARD, AIRGRAFT_SPEC_SHA256);
    sensors_init();
    confirm_if_pending();

    xTaskCreate(sampling_task, "sampling", 3072, NULL, 5, NULL);
    if (net_start() == ESP_OK) {
        xTaskCreate(update_task, "update", 8192, NULL, 4, NULL);
    } else {
        ESP_LOGW(TAG, "no Wi-Fi credentials in NVS; updates disabled (see firmware/esp32s3/README.md)");
    }
}
