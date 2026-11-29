#include "manifest.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "mbedtls/pk.h"
#include "mbedtls/sha256.h"

int airgraft_manifest_verify(const uint8_t *manifest, size_t manifest_len,
                             const uint8_t *signature, size_t signature_len,
                             const char *pubkey_pem)
{
    unsigned char hash[32];
    int rc = mbedtls_sha256(manifest, manifest_len, hash, 0);
    if (rc != 0) {
        return rc;
    }
    mbedtls_pk_context pk;
    mbedtls_pk_init(&pk);
    /* PEM input length must include the terminating NUL. */
    rc = mbedtls_pk_parse_public_key(&pk, (const unsigned char *)pubkey_pem,
                                     strlen(pubkey_pem) + 1);
    if (rc == 0) {
        rc = mbedtls_pk_verify(&pk, MBEDTLS_MD_SHA256, hash, sizeof(hash), signature,
                               signature_len);
    }
    mbedtls_pk_free(&pk);
    return rc;
}

static bool valid_image_path(const char *p)
{
    if (strncmp(p, "images/", 7) != 0 || p[7] == '\0' || p[7] == '.') {
        return false;
    }
    for (const char *c = p + 7; *c; c++) {
        if (!(isalnum((unsigned char)*c) || *c == '.' || *c == '_' || *c == '-')) {
            return false;
        }
    }
    return strstr(p, "..") == NULL;
}

static bool hex_to_bytes(const char *hex, uint8_t *out, size_t out_len)
{
    if (strlen(hex) != out_len * 2) {
        return false;
    }
    for (size_t i = 0; i < out_len; i++) {
        unsigned int byte;
        if (!isxdigit((unsigned char)hex[2 * i]) || !isxdigit((unsigned char)hex[2 * i + 1]) ||
            sscanf(hex + 2 * i, "%2x", &byte) != 1) {
            return false;
        }
        out[i] = (uint8_t)byte;
    }
    return true;
}

static const char *json_str(const cJSON *obj, const char *key)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsString(item) ? item->valuestring : NULL;
}

static bool json_u32(const cJSON *obj, const char *key, uint32_t *out)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
    if (!cJSON_IsNumber(item) || item->valuedouble < 0 || item->valuedouble > UINT32_MAX ||
        item->valuedouble != (double)(uint32_t)item->valuedouble) {
        return false;
    }
    *out = (uint32_t)item->valuedouble;
    return true;
}

const char *airgraft_manifest_parse(const uint8_t *manifest, size_t manifest_len,
                                    const char *expected_name, const char *expected_board,
                                    airgraft_manifest_t *out)
{
    const char *why = NULL;
    cJSON *root = cJSON_ParseWithLength((const char *)manifest, manifest_len);
    if (root == NULL) {
        return "not JSON";
    }
    const char *schema = json_str(root, "schema");
    const char *name = json_str(root, "name");
    const char *board = json_str(root, "board");
    const char *version = json_str(root, "version");
    const cJSON *image = cJSON_GetObjectItemCaseSensitive(root, "image");
    const char *path = cJSON_IsObject(image) ? json_str(image, "path") : NULL;
    const char *sha = cJSON_IsObject(image) ? json_str(image, "sha256") : NULL;

    if (schema == NULL || strcmp(schema, "airgraft.manifest/v1") != 0) {
        why = "unsupported manifest schema";
    } else if (name == NULL || strcmp(name, expected_name) != 0) {
        why = "release is for different firmware";
    } else if (board == NULL || strcmp(board, expected_board) != 0) {
        why = "release is for a different board";
    } else if (version == NULL || strlen(version) >= sizeof(out->version)) {
        why = "bad version";
    } else if (!json_u32(root, "sequence", &out->sequence) || out->sequence == 0) {
        why = "bad sequence";
    } else if (path == NULL || strlen(path) >= sizeof(out->path) || !valid_image_path(path)) {
        why = "bad image path";
    } else if (!json_u32(image, "size", &out->size) || out->size == 0) {
        why = "bad image size";
    } else if (sha == NULL || !hex_to_bytes(sha, out->sha256, sizeof(out->sha256))) {
        why = "bad image digest";
    } else {
        strcpy(out->version, version);
        strcpy(out->path, path);
    }
    cJSON_Delete(root);
    return why;
}
