#pragma once

typedef enum {
    AIRGRAFT_OTA_UP_TO_DATE,
    AIRGRAFT_OTA_APPLIED, /* a new image is installed; the caller should restart */
    AIRGRAFT_OTA_REJECTED, /* the channel served something that failed a check */
    AIRGRAFT_OTA_ERROR,    /* network or flash error; try again later */
} airgraft_ota_result_t;

/* Fetch the channel manifest, check it, and install the image it names if it
 * is a newer release for this firmware and board. Checks, in order:
 *   1. ECDSA P-256 signature over manifest.json (key compiled in from the spec)
 *   2. schema, firmware name and board match this build
 *   3. sequence number greater than the last one seen (replay protection)
 *   4. image path shape, size against the OTA slot, then SHA-256 while streaming
 *   5. ESP-IDF image validation in esp_ota_end()
 */
airgraft_ota_result_t airgraft_ota_check_and_apply(void);
