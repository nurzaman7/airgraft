#pragma once

/* Release manifest checks. Pure C on mbedTLS and cJSON, with no ESP-IDF
 * dependencies, so tests/firmware/ can run exactly this code on a host against
 * manifests signed by `airgraft release`. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    char version[24];
    char path[100];
    uint32_t sequence;
    uint32_t size;
    uint8_t sha256[32];
} airgraft_manifest_t;

/* ECDSA P-256 / SHA-256 signature (DER) over the exact manifest bytes.
 * pubkey_pem must be NUL-terminated. Returns 0 or a negative mbedTLS error. */
int airgraft_manifest_verify(const uint8_t *manifest, size_t manifest_len,
                             const uint8_t *signature, size_t signature_len,
                             const char *pubkey_pem);

/* Parse a verified manifest and check it is for this firmware and board.
 * Returns NULL on success, or a short reason. */
const char *airgraft_manifest_parse(const uint8_t *manifest, size_t manifest_len,
                                    const char *expected_name, const char *expected_board,
                                    airgraft_manifest_t *out);
