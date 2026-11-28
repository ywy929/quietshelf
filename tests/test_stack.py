"""Against the Compose stack on 127.0.0.1 (docker compose up -d --build --wait)."""

import http.client
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest

pytestmark = pytest.mark.stack
PAGES = "http://127.0.0.1:8560"


def cameras_with_a_snapshot(timeout_s: float = 90) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        reply = httpx.get(f"{PAGES}/api/cameras", timeout=5)
        if reply.status_code == 200 and all(c["snapshot"] for c in reply.json()):
            return list(reply.json())
        time.sleep(2)
    pytest.fail("no camera had a snapshot in time")


def test_the_dashboard_loads() -> None:
    reply = httpx.get(PAGES, timeout=5)
    assert reply.status_code == 200 and '<div id="root">' in reply.text


def test_the_demo_camera_has_a_masked_frame_that_loads_through_its_signed_link() -> None:
    (camera,) = cameras_with_a_snapshot()
    assert camera["device"] == "cam-harbour-1" and camera["reading"] is not None
    image = httpx.get(camera["snapshot"]["image_url"], timeout=5)
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert image.content[:2] == b"\xff\xd8"


def test_nothing_outside_the_redacted_zone_is_served_signed_or_not() -> None:
    (camera,) = cameras_with_a_snapshot()
    signed = urlsplit(camera["snapshot"]["image_url"])
    raw_path = signed.path.replace("/redacted/", "/quarantine/")
    for path in [
        raw_path,
        f"{raw_path}?{signed.query}",
        f"{signed.path.replace('/redacted/', '/redacted/../quarantine/')}?{signed.query}",
        f"{signed.path.replace('/redacted/', '/redacted/%2e%2e/quarantine/')}?{signed.query}",
        f"{signed.path.replace('/redacted/', '/redacted/..%2Fquarantine/')}?{signed.query}",
        "/shelf/",
        "/shelf?list-type=2",
        "/shelf/quarantine/poison/",
    ]:
        # http.client sends the path exactly as written; an HTTP library would tidy the dots.
        conn = http.client.HTTPConnection("127.0.0.1", 8560, timeout=5)
        conn.request("GET", path)
        reply = conn.getresponse()
        assert reply.status in (403, 404), (path, reply.status)
        assert reply.getheader("content-type") != "image/jpeg", path
        conn.close()


def test_a_signed_link_cannot_be_used_to_write() -> None:
    (camera,) = cameras_with_a_snapshot()
    reply = httpx.put(camera["snapshot"]["image_url"], content=b"not a frame", timeout=5)
    assert reply.status_code in (403, 405)


def test_the_api_refuses_a_quarantine_name() -> None:
    reply = httpx.get(
        f"{PAGES}/api/cameras/cam-harbour-1/snapshot?day=20261129&name=quarantine", timeout=5
    )
    assert reply.status_code == 404


def test_the_floor_loads_and_reaches_the_camera_and_the_pipeline() -> None:
    assert '<div id="root">' in httpx.get(f"{PAGES}/floor", timeout=5).text
    state = httpx.get(f"{PAGES}/camera/state", timeout=5).json()
    assert state["device"] == "cam-harbour-1" and state["floorOn"] is True
    assert "counts" in httpx.get(f"{PAGES}/pipeline/health", timeout=5).json()
    # Not proxied: the static fallback refuses it before anything reaches the pipeline.
    events = httpx.post(f"{PAGES}/pipeline/events", json={"Records": []}, timeout=5)
    assert events.status_code in (404, 405)


def test_a_scene_change_and_a_wave_make_a_new_judged_frame() -> None:
    (before,) = cameras_with_a_snapshot()
    assert httpx.post(f"{PAGES}/camera/scene", json={"kind": "half"}, timeout=5).status_code == 200
    try:
        wait_for_a_partial_verdict(before["snapshot"]["key"])
    finally:
        httpx.post(f"{PAGES}/camera/scene", json={"kind": "stocked"}, timeout=5)


def wait_for_a_partial_verdict(old_key: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        httpx.post(f"{PAGES}/camera/motion", timeout=5)
        snap = httpx.get(f"{PAGES}/api/cameras/cam-harbour-1/snapshot", timeout=5).json()
        verdict = snap["verdict"]
        if snap["key"] != old_key and verdict and verdict["state"] == "partial":
            break
        time.sleep(3)
    else:
        pytest.fail("no new partial verdict in 90 s")


@pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning")
def test_a_genuinely_signed_quarantine_or_poison_link_is_not_found_at_the_pages() -> None:
    # Signed with the demo stack's own store credentials, as a leaked key or a broker bug would
    # sign them: nginx must refuse them before the store could honour the signature.
    from datetime import timedelta

    from minio import Minio

    signer = Minio(
        "127.0.0.1:8560",
        access_key="quietshelf",
        secret_key="quietshelf-local",  # noqa: S106 - the demo stack's published default
        secure=False,
        region="us-east-1",
    )
    for key in [
        "quarantine/cam-harbour-1/20261129/" + "a" * 32 + ".jpg",
        "quarantine/poison/cam-harbour-1/20261129/" + "a" * 32 + ".jpg",
    ]:
        link = urlsplit(signer.presigned_get_object("shelf", key, expires=timedelta(seconds=60)))
        conn = http.client.HTTPConnection("127.0.0.1", 8560, timeout=5)
        conn.request("GET", f"{link.path}?{link.query}")
        reply = conn.getresponse()
        body = reply.read()
        # nginx's own refusal: had the request reached the store, its 404 would be XML.
        assert reply.status == 404, key
        assert "text/html" in (reply.getheader("content-type") or ""), key
        assert b"NoSuchKey" not in body, key
        conn.close()
