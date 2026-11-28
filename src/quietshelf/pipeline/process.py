"""One frame through the mask, in the order that keeps the privacy promise (§7.1, §8.2).

Nothing is written for a frame until its masked copy exists, so any failure before that leaves
the bucket untouched and the raw in quarantine for the next delivery. The masked copy is the
first write; the vision step sees only those bytes; the verdict is written beside it; and the
raw's deletion is the last step and marks the work done (§7.11).
"""

from __future__ import annotations

import io
import json
import logging
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from PIL import Image

from quietshelf.pipeline.detect import Detector, detect
from quietshelf.pipeline.events import is_raw_frame
from quietshelf.pipeline.geometry import mask, rotate
from quietshelf.pipeline.store import Store
from quietshelf.pipeline.vision import Vision, judge

log = logging.getLogger(__name__)
QUALITY = 90
POISON_AFTER = 5
POISON_SPAN_S = 600  # failures must also span ten minutes: MinIO redelivers every few seconds
MAX_PIXELS = 2 * 1920 * 1080  # twice the camera's frame; anything larger is not one

__all__ = ["Pipeline", "decode", "detect", "encode", "mask", "rotate"]


def decode(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    if image.format != "JPEG":
        raise ValueError(f"not a JPEG but {image.format}")
    width, height = image.size  # from the header, before any decoding
    if width * height > MAX_PIXELS:
        raise ValueError(f"{width}x{height} is {width * height} pixels, too many for a frame")
    image.load()
    return image.convert("RGB")


def encode(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=QUALITY)
    return out.getvalue()


def _captured_at(meta: Mapping[str, str]) -> int | None:
    value = meta.get("captured-at", "")
    return int(value) if value.isdigit() else None


class Pipeline:
    def __init__(
        self,
        store: Store,
        devices: Mapping[str, int],
        detector: Detector,
        vision: Vision,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.devices = devices
        self.detector = detector
        self.vision = vision
        self.sleep = sleep
        self.clock = clock
        self.counts: Counter[str] = Counter()
        self._failures: Counter[str] = Counter()  # in memory: a restart starts the count again
        self._first_failure: dict[str, float] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._guard = threading.Lock()

    def handle(self, raw_key: str) -> str:
        """'done', 'duplicate' or 'poisoned'; anything that fails before the masked upload
        raises, with the bucket untouched."""
        if not is_raw_frame(raw_key, self.devices):
            raise ValueError(f"{raw_key!r} is not a raw frame from a known camera.")
        with self._guard:
            lock = self._locks[raw_key]
        with lock:
            try:
                outcome = self._process(raw_key)
            except Exception:
                self._failures[raw_key] += 1
                first = self._first_failure.setdefault(raw_key, self.clock())
                self.counts["failed"] += 1
                if self._failures[raw_key] < POISON_AFTER or self.clock() - first < POISON_SPAN_S:
                    raise
                log.exception("Frame %s kept failing for ten minutes; moving it aside.", raw_key)
                _, device, day, name = raw_key.split("/")
                # Inside quarantine: private like every raw, cleared by the same one-day rule,
                # and five segments deep, so the event filter never takes it for work.
                self.store.copy(raw_key, f"quarantine/poison/{device}/{day}/{name}")
                self.store.delete(raw_key)
                outcome = "poisoned"
            self._failures.pop(raw_key, None)
            self._first_failure.pop(raw_key, None)
            with self._guard:
                self._locks.pop(raw_key, None)
            self.counts[outcome] += 1
            return outcome

    def _process(self, raw_key: str) -> str:
        _, device, day, name = raw_key.split("/")
        raw = self.store.get(raw_key)
        if raw is None:
            log.info("%s is already done (its raw is gone).", raw_key)
            return "duplicate"
        image = rotate(decode(raw.data), self.devices[device])
        faces = detect(self.detector, image)
        masked_image, boxes = mask(image, faces)
        masked = encode(masked_image)
        masked_key = f"redacted/{device}/{day}/{name}"
        meta: dict[str, str] = {
            k: raw.metadata[k] for k in ("trigger", "captured-at") if k in raw.metadata
        }
        # Write 1. Everything before this line may fail without publishing anything.
        self.store.put(masked_key, masked, "image/jpeg", meta)
        verdict = judge(self.vision, masked, sleep=self.sleep)
        body = {
            "key": masked_key,
            "device": device,
            "captured_at": _captured_at(raw.metadata),
            "trigger": raw.metadata.get("trigger"),
            "state": verdict.state,
            "bare_pct": verdict.bare_pct,
            "confidence": verdict.confidence,
            "sentence": verdict.sentence,
            "masked_regions": len(boxes),  # for observability; not a people count
            "model": verdict.model,
            "attempts": verdict.attempts,
            "processed_at": datetime.fromtimestamp(self.clock(), UTC).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
        self.store.put(f"{masked_key}.verdict.json", json.dumps(body).encode(), "application/json")
        self.store.delete(raw_key)
        return "done"
