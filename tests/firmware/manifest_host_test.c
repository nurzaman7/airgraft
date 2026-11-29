/*
 * Runs the ESP32-S3 firmware's manifest checks (firmware/esp32s3/main/manifest.c)
 * on a host against a channel written by `airgraft release`, to prove the device
 * accepts exactly what the tool signs, and rejects tampering.
 *
 * usage: manifest_host_test <channel-dir> <pubkey.pem> <name> <board> <other-pubkey.pem>
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "manifest.h"
#include "mbedtls/sha256.h"

static int failures;

#define CHECK(cond, what)                                                                   \
    do {                                                                                    \
        if (cond) {                                                                         \
            printf("ok    %s\n", what);                                                     \
        } else {                                                                            \
            printf("FAIL  %s\n", what);                                                     \
            failures++;                                                                     \
        }                                                                                   \
    } while (0)

static uint8_t *read_file(const char *dir, const char *name, size_t *len)
{
    char path[1024];
    snprintf(path, sizeof(path), "%s%s%s", dir, name[0] ? "/" : "", name);
    FILE *f = fopen(path, "rb");
    if (f == NULL) {
        fprintf(stderr, "cannot open %s\n", path);
        exit(2);
    }
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *buf = malloc((size_t)size + 1);
    if (buf == NULL || fread(buf, 1, (size_t)size, f) != (size_t)size) {
        fprintf(stderr, "cannot read %s\n", path);
        exit(2);
    }
    fclose(f);
    buf[size] = '\0'; /* PEM parsing needs a terminator; harmless for binary data */
    *len = (size_t)size;
    return buf;
}

int main(int argc, char **argv)
{
    if (argc != 6) {
        fprintf(stderr, "usage: %s <channel> <pubkey> <name> <board> <other-pubkey>\n", argv[0]);
        return 2;
    }
    const char *channel = argv[1], *name = argv[3], *board = argv[4];
    size_t mlen, slen, plen, olen, ilen;
    uint8_t *manifest = read_file(channel, "manifest.json", &mlen);
    uint8_t *sig = read_file(channel, "manifest.json.sig", &slen);
    char *pem = (char *)read_file(argv[2], "", &plen);
    char *other = (char *)read_file(argv[5], "", &olen);

    CHECK(airgraft_manifest_verify(manifest, mlen, sig, slen, pem) == 0,
          "signature written by `airgraft release` verifies on the device");

    airgraft_manifest_t m;
    const char *why = airgraft_manifest_parse(manifest, mlen, name, board, &m);
    CHECK(why == NULL, "manifest parses for this firmware and board");
    if (why != NULL) {
        printf("      reason: %s\n", why);
        return 1; /* nothing else is meaningful without a parsed manifest */
    }
    printf("      version %s, sequence %u, %u bytes at %s\n", m.version, (unsigned)m.sequence,
           (unsigned)m.size, m.path);

    uint8_t *image = read_file(channel, m.path, &ilen);
    uint8_t digest[32];
    mbedtls_sha256(image, ilen, digest, 0);
    CHECK(ilen == m.size && memcmp(digest, m.sha256, 32) == 0,
          "image size and SHA-256 match the parsed manifest");

    uint8_t *tampered = malloc(mlen);
    memcpy(tampered, manifest, mlen);
    char *seq = strstr((char *)tampered, "\"sequence\":");
    if (seq != NULL) {
        seq[11] = seq[11] == '9' ? '8' : '9';
    }
    CHECK(seq != NULL && airgraft_manifest_verify(tampered, mlen, sig, slen, pem) != 0,
          "a manifest with a changed sequence number is rejected");
    sig[slen / 2] ^= 0x01;
    CHECK(airgraft_manifest_verify(manifest, mlen, sig, slen, pem) != 0,
          "a corrupted signature is rejected");
    sig[slen / 2] ^= 0x01;
    CHECK(airgraft_manifest_verify(manifest, mlen, sig, slen, other) != 0,
          "a manifest signed with another key is rejected");
    CHECK(airgraft_manifest_parse(manifest, mlen, name, "some-other-board", &m) != NULL,
          "a release for another board is rejected");
    CHECK(airgraft_manifest_parse(manifest, mlen, "other-firmware", board, &m) != NULL,
          "a release for other firmware is rejected");

    const char evil[] = "{\"schema\":\"airgraft.manifest/v1\",\"name\":\"x\",\"board\":\"y\","
                        "\"version\":\"1.0.0\",\"sequence\":2,\"image\":{\"path\":"
                        "\"images/../../etc/passwd\",\"size\":1,\"sha256\":\"00\"}}";
    CHECK(airgraft_manifest_parse((const uint8_t *)evil, sizeof(evil) - 1, "x", "y", &m) != NULL,
          "an image path that leaves images/ is rejected");

    free(tampered);
    free(image);
    free(other);
    free(pem);
    free(sig);
    free(manifest);
    printf("%s\n", failures ? "FAILED" : "all device-side checks passed");
    return failures ? 1 : 0;
}
