"""The cameras' public keys, read from a shared folder that stands in for registering a camera.

A camera unknown so far is learnt when its key appears. A known camera's key is never swapped
by a file that changed underneath: a key someone dropped into the folder could otherwise sign
readings in that camera's name. A changed key is logged and refused until ingest restarts.
"""

from __future__ import annotations

import logging
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

log = logging.getLogger(__name__)


def _read(path: Path) -> Ed25519PublicKey | None:
    try:
        key = serialization.load_pem_public_key(path.read_bytes())
    except (ValueError, TypeError, OSError) as e:
        log.warning("Skipping %s: not a readable public key (%s).", path.name, type(e).__name__)
        return None
    if not isinstance(key, Ed25519PublicKey):
        log.warning("Skipping %s: not an Ed25519 key.", path.name)
        return None
    return key


class KeyFolder:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._keys: dict[str, Ed25519PublicKey] = {}
        self._scan()

    def _scan(self) -> None:
        for path in sorted(self._folder.glob("*.pub")):
            key = _read(path)
            if key is None:
                continue
            known = self._keys.get(path.stem)
            if known is None:
                self._keys[path.stem] = key
            elif known.public_bytes_raw() != key.public_bytes_raw():
                log.warning("The key for %s changed on disk; the known key is kept.", path.stem)

    def get(self, device: str, default: Ed25519PublicKey | None = None) -> Ed25519PublicKey | None:
        if device not in self._keys:
            self._scan()
        return self._keys.get(device, default)
