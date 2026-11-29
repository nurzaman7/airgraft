#include "ota_client.h"

#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "airgraft_config.h"
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "manifest.h"
#include "mbedtls/sha256.h"
#include "nvs.h"

#define MANIFEST_MAX 2048 /* matches MAX_MANIFEST_BYTES in airgraft/release.py */
#define SIGNATURE_MAX 128
#define URL_MAX 320
#define CHUNK 4096
#define NVS_NAMESPACE "airgraft"
#define NVS_KEY_SEQUENCE "sequence"

static const char *TAG = "ota";

/* ------------------------------------------------------------------ HTTP */

static esp_http_client_handle_t http_open(const char *url, int timeout_ms)
{
    esp_http_client_config_t config = {
        .url = url,
        .timeout_ms = timeout_ms,
        .crt_bundle_attach = esp_crt_bundle_attach,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (client == NULL) {
        return NULL;
    }
    if (esp_http_client_open(client, 0) != ESP_OK) {
        esp_http_client_cleanup(client);
        return NULL;
    }
    esp_http_client_fetch_headers(client);
    int status = esp_http_client_get_status_code(client);
    if (status != 200) {
        ESP_LOGW(TAG, "GET %s: HTTP %d", url, status);
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        return NULL;
    }
    return client;
}

static void http_close(esp_http_client_handle_t client)
{
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
}

/* Read a whole small response into buf. Fails if it does not fit. */
static esp_err_t http_get(const char *url, uint8_t *buf, size_t cap, size_t *out_len)
{
    esp_http_client_handle_t client = http_open(url, 15000);
    if (client == NULL) {
        return ESP_FAIL;
    }
    size_t total = 0;
    esp_err_t err = ESP_OK;
    for (;;) {
        if (total == cap) {
            char extra;
            if (esp_http_client_read(client, &extra, 1) > 0) {
                err = ESP_ERR_INVALID_SIZE;
            }
            break;
        }
        int n = esp_http_client_read(client, (char *)buf + total, cap - total);
        if (n < 0) {
            err = ESP_FAIL;
            break;
        }
        if (n == 0) {
            break;
        }
        total += (size_t)n;
    }
    http_close(client);
    *out_len = total;
    return err;
}

static bool join_url(char *out, size_t cap, const char *base, const char *path)
{
    int n = snprintf(out, cap, "%s/%s", base, path);
    return n > 0 && (size_t)n < cap;
}

/* ------------------------------------------------------------------ state */

static uint32_t load_sequence(void)
{
    uint32_t sequence = 0;
    nvs_handle_t nvs;
    if (nvs_open(NVS_NAMESPACE, NVS_READONLY, &nvs) == ESP_OK) {
        nvs_get_u32(nvs, NVS_KEY_SEQUENCE, &sequence);
        nvs_close(nvs);
    }
    return sequence;
}

static void store_sequence(uint32_t sequence)
{
    nvs_handle_t nvs;
    if (nvs_open(NVS_NAMESPACE, NVS_READWRITE, &nvs) == ESP_OK) {
        nvs_set_u32(nvs, NVS_KEY_SEQUENCE, sequence);
        nvs_commit(nvs);
        nvs_close(nvs);
    }
}

/* ------------------------------------------------------------------ install */

static airgraft_ota_result_t download_and_install(const char *url, const airgraft_manifest_t *m)
{
    const esp_partition_t *slot = esp_ota_get_next_update_partition(NULL);
    if (slot == NULL) {
        ESP_LOGE(TAG, "no OTA slot");
        return AIRGRAFT_OTA_ERROR;
    }
    if (m->size > slot->size) {
        ESP_LOGE(TAG, "image (%" PRIu32 " bytes) larger than slot (%" PRIu32 ")", m->size,
                 slot->size);
        return AIRGRAFT_OTA_REJECTED;
    }

    esp_http_client_handle_t client = http_open(url, 30000);
    if (client == NULL) {
        return AIRGRAFT_OTA_ERROR;
    }
    uint8_t *buf = malloc(CHUNK);
    esp_ota_handle_t ota = 0;
    if (buf == NULL || esp_ota_begin(slot, m->size, &ota) != ESP_OK) {
        free(buf);
        http_close(client);
        return AIRGRAFT_OTA_ERROR;
    }

    mbedtls_sha256_context sha;
    uint8_t digest[32];
    airgraft_ota_result_t result = AIRGRAFT_OTA_ERROR;
    uint32_t total = 0;
    mbedtls_sha256_init(&sha);
    mbedtls_sha256_starts(&sha, 0);
    while (total < m->size) {
        size_t want = m->size - total < CHUNK ? m->size - total : CHUNK;
        int n = esp_http_client_read(client, (char *)buf, want);
        if (n <= 0) {
            ESP_LOGE(TAG, "download stopped at %" PRIu32 " of %" PRIu32 " bytes", total, m->size);
            goto out;
        }
        mbedtls_sha256_update(&sha, buf, (size_t)n);
        if (esp_ota_write(ota, buf, (size_t)n) != ESP_OK) {
            ESP_LOGE(TAG, "flash write failed");
            goto out;
        }
        total += (uint32_t)n;
    }
    mbedtls_sha256_finish(&sha, digest);
    if (memcmp(digest, m->sha256, sizeof(digest)) != 0) {
        ESP_LOGE(TAG, "image SHA-256 does not match the signed manifest");
        result = AIRGRAFT_OTA_REJECTED;
        goto out;
    }
    if (esp_ota_end(ota) != ESP_OK) { /* validates the ESP-IDF image format */
        ota = 0;
        ESP_LOGE(TAG, "image failed ESP-IDF validation");
        result = AIRGRAFT_OTA_REJECTED;
        goto out;
    }
    ota = 0;
    if (esp_ota_set_boot_partition(slot) != ESP_OK) {
        goto out;
    }
    result = AIRGRAFT_OTA_APPLIED;

out:
    if (ota != 0) {
        esp_ota_abort(ota);
    }
    mbedtls_sha256_free(&sha);
    free(buf);
    http_close(client);
    return result;
}

airgraft_ota_result_t airgraft_ota_check_and_apply(void)
{
    char url[URL_MAX];
    uint8_t *manifest = malloc(MANIFEST_MAX);
    uint8_t signature[SIGNATURE_MAX];
    size_t manifest_len = 0;
    size_t signature_len = 0;
    airgraft_ota_result_t result = AIRGRAFT_OTA_ERROR;
    airgraft_manifest_t m = {0};
    uint32_t seen;
    int rc;
    const char *why;

    if (manifest == NULL) {
        return AIRGRAFT_OTA_ERROR;
    }
    if (!join_url(url, sizeof(url), AIRGRAFT_UPDATE_CHANNEL_URL, "manifest.json") ||
        http_get(url, manifest, MANIFEST_MAX, &manifest_len) != ESP_OK ||
        !join_url(url, sizeof(url), AIRGRAFT_UPDATE_CHANNEL_URL, "manifest.json.sig") ||
        http_get(url, signature, sizeof(signature), &signature_len) != ESP_OK) {
        goto out;
    }
    rc = airgraft_manifest_verify(manifest, manifest_len, signature, signature_len,
                                      AIRGRAFT_MANIFEST_PUBKEY_PEM);
    if (rc != 0) {
        ESP_LOGE(TAG, "manifest signature check failed (-0x%04x)", (unsigned)-rc);
        result = AIRGRAFT_OTA_REJECTED;
        goto out;
    }
    why = airgraft_manifest_parse(manifest, manifest_len, AIRGRAFT_APP_NAME,
                                              AIRGRAFT_BOARD, &m);
    if (why != NULL) {
        ESP_LOGE(TAG, "manifest rejected: %s", why);
        result = AIRGRAFT_OTA_REJECTED;
        goto out;
    }

    seen = load_sequence();
    if (m.sequence <= seen) {
        ESP_LOGI(TAG, "release %" PRIu32 " already seen (last %" PRIu32 ")", m.sequence, seen);
        result = AIRGRAFT_OTA_UP_TO_DATE;
        goto out;
    }
    if (strcmp(m.version, AIRGRAFT_APP_VERSION) == 0) {
        store_sequence(m.sequence); /* first boot after a factory flash */
        result = AIRGRAFT_OTA_UP_TO_DATE;
        goto out;
    }

    ESP_LOGI(TAG, "installing %s (release %" PRIu32 ", %" PRIu32 " bytes)", m.version, m.sequence,
             m.size);
    if (!join_url(url, sizeof(url), AIRGRAFT_UPDATE_CHANNEL_URL, m.path)) {
        result = AIRGRAFT_OTA_REJECTED;
        goto out;
    }
    result = download_and_install(url, &m);
    if (result == AIRGRAFT_OTA_APPLIED) {
        /* Recorded only once the image is installed: a network failure is
         * retried, but a release that later rolls back is not installed again. */
        store_sequence(m.sequence);
    }

out:
    free(manifest);
    return result;
}
