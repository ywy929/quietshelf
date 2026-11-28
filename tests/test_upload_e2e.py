"""Slots minted by the upload service, used against a real MinIO."""

import hashlib
import hmac
from typing import Any

import httpx
import pytest
from conftest import BUCKET
from web import TestClient

from quietshelf.scene import render
from quietshelf.upload.app import create_app
from quietshelf.upload.signer import MinioSigner

# The MinIO client library calls datetime.utcnow(), which Python now deprecates; that one warning
# is the library's, not ours.
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning"),
]


def slot(minio: Any, nonce: str, trigger: str = "motion") -> dict[str, Any]:
    client, url, _ = minio
    app = create_app({"cam-harbour-1": "s3cret"}, MinioSigner(client, BUCKET, url))
    import time

    t = str(int(time.time()))
    message = f"cam-harbour-1\n{t}\n{nonce}\nimage/jpeg".encode()
    headers = {
        "X-Device": "cam-harbour-1",
        "X-Time": t,
        "X-Nonce": nonce,
        "X-Signature": hmac.new(b"s3cret", message, hashlib.sha256).hexdigest(),
    }
    body = {"content_type": "image/jpeg", "trigger": trigger, "captured_at": t}
    reply = TestClient(app).post("/v1/slots", json=body, headers=headers)
    assert reply.status_code == 200
    return reply.json()


def post(s: dict[str, Any], data: bytes, **override: str) -> httpx.Response:
    return httpx.post(
        s["url"], data={**s["fields"], **override}, files={"file": ("frame.jpg", data)}
    )


def test_a_frame_lands_in_quarantine_with_its_metadata(minio: Any) -> None:
    s = slot(minio, "e2e-nonce-0000001")
    assert post(s, render("stocked").jpeg).status_code == 204
    stat = minio[0].stat_object(BUCKET, s["key"])
    assert stat.content_type == "image/jpeg"
    assert stat.metadata["x-amz-meta-trigger"] == "motion"


def test_the_store_refuses_a_file_over_two_megabytes(minio: Any) -> None:
    s = slot(minio, "e2e-nonce-0000002")
    assert post(s, b"\xff" * (2 * 1024 * 1024 + 1)).status_code == 400


def test_the_store_refuses_another_content_type_or_altered_metadata(minio: Any) -> None:
    s = slot(minio, "e2e-nonce-0000003")
    assert post(s, b"png", **{"Content-Type": "image/png"}).status_code == 403
    s = slot(minio, "e2e-nonce-0000004")
    assert post(s, render("stocked").jpeg, **{"x-amz-meta-trigger": "timer"}).status_code == 403


def test_the_store_refuses_a_different_name(minio: Any) -> None:
    s = slot(minio, "e2e-nonce-0000005")
    assert post(s, render("stocked").jpeg, key="redacted/cam-harbour-1/x.jpg").status_code == 403
