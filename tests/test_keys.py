import logging
import stat
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from quietshelf.ingest.keys import KeyFolder

from quietshelf.camera.service import device_key


def pub_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def test_the_private_key_stays_in_its_own_folder_readable_by_its_owner_only(tmp_path: Path) -> None:
    private, public = tmp_path / "camera", tmp_path / "shared"
    key = device_key(private, public, "cam-harbour-1")
    assert stat.S_IMODE((private / "cam-harbour-1.key").stat().st_mode) == 0o600
    assert [p.name for p in public.iterdir()] == ["cam-harbour-1.pub"]
    assert (public / "cam-harbour-1.pub").read_bytes() == pub_bytes(key)


def test_a_public_key_that_no_longer_matches_is_written_again_at_start(tmp_path: Path) -> None:
    private, public = tmp_path / "camera", tmp_path / "shared"
    key = device_key(private, public, "cam-harbour-1")
    (public / "cam-harbour-1.pub").write_bytes(pub_bytes(Ed25519PrivateKey.generate()))
    assert pub_bytes(device_key(private, public, "cam-harbour-1")) == pub_bytes(key)
    assert (public / "cam-harbour-1.pub").read_bytes() == pub_bytes(key)


def test_ingest_learns_a_new_camera_but_never_swaps_a_known_ones_key(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    first, swapped, newcomer = (Ed25519PrivateKey.generate() for _ in range(3))
    (tmp_path / "cam-harbour-1.pub").write_bytes(pub_bytes(first))
    keys = KeyFolder(tmp_path)
    (tmp_path / "cam-harbour-1.pub").write_bytes(pub_bytes(swapped))
    (tmp_path / "cam-harbour-2.pub").write_bytes(pub_bytes(newcomer))
    with caplog.at_level(logging.WARNING):
        assert keys.get("cam-harbour-2") is not None
    known = keys.get("cam-harbour-1")
    assert known is not None and known.public_bytes_raw() == first.public_key().public_bytes_raw()
    assert "changed" in caplog.text


def test_a_public_key_file_that_is_not_a_key_is_skipped(tmp_path: Path) -> None:
    (tmp_path / "cam-harbour-1.pub").write_text("not a key")
    (tmp_path / "cam-rsa.pub").write_bytes(
        b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n"
    )
    keys = KeyFolder(tmp_path)
    assert keys.get("cam-harbour-1") is None and keys.get("cam-rsa") is None
