# Provenance record (v0.1)

`provenance.json` in each channel is an
[in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md).
Its `predicateType` is the URL of this page. The manifest carries the record's
SHA-256, so the release signature covers it.

```json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [{"name": "images/<file>.bin", "digest": {"sha256": "…"}}],
  "predicateType": "https://github.com/nurzaman7/airgraft/blob/main/docs/provenance.md",
  "predicate": {
    "spec":    {"file": "soil-node-esp32s3.yaml", "sha256": "…", "document": {}},
    "build":   {"toolchain_image": "espressif/idf:v5.5.6", "toolchain_digest": "…",
                "source": {"commit": "…", "dirty": false}, "spec_sha256": "…",
                "mcuboot_key": null, "host": "Linux x86_64", "started": "…", "finished": "…"},
    "release": {"tool": "airgraft 0.1.0", "created": "…", "key_id": "…", "sequence": 1}
  }
}
```

| Field | Meaning |
| --- | --- |
| `predicate.spec` | The exact spec bytes (digest) and their parsed form |
| `predicate.build` | Copied from `build-info.json`; a note instead when the image came from `--image` |
| `predicate.release` | When and by which key (first 16 hex characters of the SHA-256 of the public key) |

`created` honours `SOURCE_DATE_EPOCH`. This is a record of what happened. It is
not yet a SLSA build provenance: the builder is not isolated from the person
running it.
