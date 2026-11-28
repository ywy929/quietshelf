"""The pipeline as a service: MinIO's webhook delivers storage events, and a sweep every 30 s
picks up any raw frame still waiting in quarantine, as the original's local polling loop did.

A frame that fails before its masked upload is acknowledged all the same and left to the sweep:
MinIO sends queued events in order and retries the head, so one failing frame would otherwise
hold back every frame behind it. The bucket is the work queue (§7.11).
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from minio import Minio
from minio.commonconfig import ENABLED, Filter
from minio.lifecycleconfig import Expiration, LifecycleConfig, Rule
from minio.notificationconfig import NotificationConfig, QueueConfig

from quietshelf.pipeline.events import is_raw_frame, parse_event
from quietshelf.pipeline.process import Pipeline
from quietshelf.pipeline.store import MinioStore

log = logging.getLogger(__name__)
TARGET = "arn:minio:sqs::PIPELINE:webhook"


def set_up_bucket(client: Minio, bucket: str, *, notify: bool = True) -> None:
    """The bucket, a rule that clears quarantine after a day, and events for every object
    written. No prefix filter: like the original's trigger, it fires for the pipeline's own
    writes too, and the code's filter is what keeps the pipeline from triggering itself."""
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    client.set_bucket_lifecycle(
        bucket,
        LifecycleConfig(
            [
                Rule(
                    ENABLED,
                    rule_filter=Filter(prefix="quarantine/"),
                    rule_id="quarantine-clears-after-a-day",
                    expiration=Expiration(days=1),
                )
            ]
        ),
    )
    if notify:
        client.set_bucket_notification(
            bucket,
            NotificationConfig(
                queue_config_list=[
                    QueueConfig(["s3:ObjectCreated:*"], config_id="pipeline", queue=TARGET)
                ]
            ),
        )


def create_app(pipeline: Pipeline, devices: Mapping[str, int], token: str) -> FastAPI:
    app = FastAPI(title="quietshelf pipeline")
    counts: Counter[str] = Counter()
    app.state.counts = counts
    expected = token.strip()

    def authorised(request: Request) -> bool:
        given = request.headers.get("Authorization", "")
        given = given.removeprefix("Bearer ").strip()
        if not given.isascii():
            return False
        return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())

    @app.post("/events", response_model=None)
    async def events(request: Request) -> dict[str, int] | JSONResponse:
        if not authorised(request):
            return JSONResponse({"error": "Not authorised."}, 401)
        parsed = parse_event(await request.body(), devices)
        counts["ignored"] += parsed.ignored
        counts["dropped"] += parsed.dropped
        reply = Counter({"ignored": parsed.ignored, "dropped": parsed.dropped})
        for key in parsed.keys:
            try:
                outcome = await run_in_threadpool(pipeline.handle, key)
            except Exception:
                log.exception("Frame %s failed; the sweep will try it again.", key)
                outcome = "deferred"
            counts[outcome] += 1
            reply[outcome] += 1
        return dict(reply)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "counts": dict(counts)}

    return app


class Sweeper:
    def __init__(
        self,
        store: MinioStore,
        pipeline: Pipeline,
        *,
        every_s: float = 30.0,
        min_age_s: float = 30.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.pipeline = pipeline
        self.every_s = every_s
        self.min_age_s = min_age_s
        self.clock = clock

    def sweep_once(self) -> int:
        """Frames older than the minimum age are taken as missed by the webhook."""
        handled = 0
        for key, modified in list(self.store.waiting()):
            if not is_raw_frame(key, self.pipeline.devices):
                continue
            if self.clock() - modified.timestamp() < self.min_age_s:
                continue
            try:
                if self.pipeline.handle(key) in ("done", "poisoned"):
                    handled += 1
            except Exception:
                log.exception("The sweep could not process %s yet.", key)
        return handled

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(self.every_s):
            try:
                self.sweep_once()
            except Exception:
                log.exception("The sweep failed; trying again in %s s.", self.every_s)
