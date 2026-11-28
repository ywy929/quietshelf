"""The upload service: checks a camera's signature and hands back a form for exactly one new
object in the quarantine zone. The camera never holds storage credentials and never names what
it uploads; the server binds the name, the content type, the metadata and the size into the
signed form, so the store refuses anything else."""

from __future__ import annotations

import hashlib
import hmac
import re
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

WINDOW_S = 300
SLOT_S = 300
RATE = 10  # slots a minute per camera
MAX_BYTES = 2 * 1024 * 1024
# Whole-string, ASCII-only patterns: "$" alone lets a trailing newline through, and "\d" alone
# takes other scripts' digits.
TRIGGER = re.compile(r"[a-z]{1,16}", re.ASCII)
CAPTURED_AT = re.compile(r"[0-9]{1,12}", re.ASCII)
NONCE = re.compile(r"[A-Za-z0-9_-]{16,64}", re.ASCII)
TIME = re.compile(r"[0-9]{1,12}", re.ASCII)
HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)
NOT_AUTHORISED = JSONResponse({"error": "Not authorised."}, 401)


class Signer(Protocol):
    def form(
        self, key: str, content_type: str, meta: dict[str, str], max_bytes: int, expires_s: int
    ) -> tuple[str, dict[str, str]]: ...


class SlotBody(BaseModel):
    content_type: str
    trigger: str | None = None
    captured_at: str | None = None


def signature(secret: str, device: str, t: str, nonce: str, content_type: str) -> str:
    message = f"{device}\n{t}\n{nonce}\n{content_type}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def create_app(
    secrets: Mapping[str, str], signer: Signer, *, now: Callable[[], float] = time.time
) -> FastAPI:
    app = FastAPI(title="quietshelf upload")
    # A trailing newline from a secret store once broke every signature; secrets are trimmed,
    # and one that is empty after trimming is no camera at all.
    keys = {d: s.strip() for d, s in secrets.items() if s.strip()}
    seen: dict[tuple[str, str], float] = {}
    recent: defaultdict[str, deque[float]] = defaultdict(deque)

    def authorised(request: Request, content_type: str) -> str | None:
        device = request.headers.get("X-Device", "")
        t = request.headers.get("X-Time", "")
        nonce = request.headers.get("X-Nonce", "")
        given = request.headers.get("X-Signature", "")
        secret = keys.get(device)
        if not secret or not TIME.fullmatch(t) or not NONCE.fullmatch(nonce):
            return None
        if not HEX.fullmatch(given) or not content_type.isascii():
            return None
        if abs(int(t) - now()) > WINDOW_S:
            return None
        expected = signature(secret, device, t, nonce, content_type)
        if not hmac.compare_digest(expected.encode(), given.encode()):
            return None
        # A nonce is kept as long as its timestamp could still be accepted.
        for k, at in list(seen.items()):
            if now() - at > 2 * WINDOW_S:
                del seen[k]
        if (device, nonce) in seen:
            return None
        seen[(device, nonce)] = now()
        return device

    @app.post("/v1/slots", response_model=None)
    def slot(request: Request, body: SlotBody) -> dict[str, Any] | JSONResponse:
        device = authorised(request, body.content_type)
        if device is None:
            return NOT_AUTHORISED
        stamps = recent[device]
        while stamps and now() - stamps[0] >= 60:
            stamps.popleft()
        if len(stamps) >= RATE:
            return JSONResponse({"error": "Too many requests; wait a minute."}, 429)
        stamps.append(now())
        if body.content_type != "image/jpeg":
            return JSONResponse({"error": "Only JPEG frames are taken."}, 415)
        meta: dict[str, str] = {}
        if body.trigger is not None:
            if not TRIGGER.fullmatch(body.trigger):
                return JSONResponse({"error": "The trigger is a short lowercase word."}, 400)
            meta["trigger"] = body.trigger
        if body.captured_at is not None:
            if not CAPTURED_AT.fullmatch(body.captured_at):
                return JSONResponse({"error": "The capture time is a whole number."}, 400)
            meta["captured-at"] = body.captured_at
        day = datetime.fromtimestamp(now(), UTC).strftime("%Y%m%d")
        key = f"quarantine/{device}/{day}/{uuid.uuid4().hex}.jpg"
        url, fields = signer.form(key, "image/jpeg", meta, MAX_BYTES, SLOT_S)
        return {"url": url, "fields": fields, "key": key, "expires_in": SLOT_S}

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
