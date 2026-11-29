import json

import pytest
from conftest import esp_image

from airgraft.errors import ReleaseError, VerifyError
from airgraft.gateway.sim import fake_mcuboot_image
from airgraft.image import inspect_image, same_version
from airgraft.release import Channel, create_release, verify_channel
from airgraft.spec import load_spec, parse_spec


def bump(loaded, version):
    raw = loaded.raw.replace(b"version: 0.1.0", f"version: {version}".encode())
    return parse_spec(raw, loaded.path)


def test_inspect_images():
    assert inspect_image(esp_image("1.2.3")).version == "1.2.3"
    assert inspect_image(fake_mcuboot_image("0.4.7")).format == "mcuboot"
    assert inspect_image(b"\x00" * 64) is None
    assert same_version("0.1.0", "0.1.0+0") and same_version("0.1.0.0", "0.1.0")
    assert not same_version("0.1.0", "0.1.1")


def test_release_and_verify_roundtrip(tmp_path, registry, esp_spec_path, keypair):
    private_key, public_key = keypair
    loaded = load_spec(esp_spec_path)
    channel = tmp_path / "channel"
    result = create_release(loaded, registry, esp_image("0.1.0"), private_key, channel)
    assert result.manifest.sequence == 1

    from airgraft import keys

    release = verify_channel(Channel(channel), keys.load_public(public_key))
    assert release.manifest.version == "0.1.0"
    assert release.provenance["predicate"]["spec"]["sha256"] == loaded.sha256
    # The signed bytes are canonical JSON: sorted keys, no whitespace.
    raw = (channel / "manifest.json").read_bytes()
    assert raw == json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")).encode()


def test_sequence_increases_and_downgrade_refused(tmp_path, registry, esp_spec_path, keypair):
    private_key, _ = keypair
    loaded = load_spec(esp_spec_path)
    channel = tmp_path / "channel"
    create_release(loaded, registry, esp_image("0.1.0"), private_key, channel)
    newer = bump(loaded, "0.2.0")
    second = create_release(newer, registry, esp_image("0.2.0"), private_key, channel)
    assert (second.previous_sequence, second.manifest.sequence) == (1, 2)
    with pytest.raises(ReleaseError, match="not newer"):
        create_release(loaded, registry, esp_image("0.1.0"), private_key, channel)


def test_image_version_must_match_spec(tmp_path, registry, esp_spec_path, keypair):
    with pytest.raises(ReleaseError, match="reports version 0.0.9"):
        create_release(
            load_spec(esp_spec_path), registry, esp_image("0.0.9"), keypair[0], tmp_path / "c"
        )


def test_wrong_image_format_refused(tmp_path, registry, nrf_spec_path, keypair):
    with pytest.raises(ReleaseError, match="expected a mcuboot image"):
        create_release(
            load_spec(nrf_spec_path), registry, esp_image("0.1.0"), keypair[0], tmp_path / "c"
        )


def test_tampering_is_detected(tmp_path, registry, esp_spec_path, keypair):
    from airgraft import keys

    private_key, public_key = keypair
    channel = tmp_path / "channel"
    create_release(load_spec(esp_spec_path), registry, esp_image("0.1.0"), private_key, channel)
    pub = keys.load_public(public_key)

    manifest = channel / "manifest.json"
    original = manifest.read_bytes()
    manifest.write_bytes(original.replace(b'"sequence":1', b'"sequence":9'))
    with pytest.raises(VerifyError, match="signature"):
        verify_channel(Channel(channel), pub)
    manifest.write_bytes(original)

    image = next((channel / "images").iterdir())
    image.write_bytes(image.read_bytes()[:-1] + b"\x01")
    with pytest.raises(VerifyError, match="SHA-256"):
        verify_channel(Channel(channel), pub)


def test_other_key_cannot_take_over_channel(tmp_path, registry, esp_spec_path, keypair):
    from airgraft import keys

    channel = tmp_path / "channel"
    create_release(load_spec(esp_spec_path), registry, esp_image("0.1.0"), keypair[0], channel)
    other_private, _ = keys.generate(tmp_path / "other")
    newer = bump(load_spec(esp_spec_path), "0.2.0")
    with pytest.raises(ReleaseError, match="cannot verify"):
        create_release(newer, registry, esp_image("0.2.0"), other_private, channel)


def test_channel_refuses_path_traversal(tmp_path):
    with pytest.raises(VerifyError, match="unexpected channel path"):
        Channel(tmp_path).read("images/../../etc/passwd", 100)
