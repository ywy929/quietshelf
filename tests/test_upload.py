import hashlib
import hmac
import re
from typing import Any

import pytest
from web import TestClient

from quietshelf.upload.app import create_app

NOW = 1_800_000_000
SECRETS = {"cam-harbour-1": "s3cret\n", "cam-blank": "   "}


class FakeSigner:
    def __init__(self) -> None:
        self.forms: list[dict[str, Any]] = []

    def form(
        self, key: str, content_type: str, meta: dict[str, str], max_bytes: int, expires_s: int
    ) -> tuple[str, dict[str, str]]:
        self.forms.append(
            {
                "key": key,
                "content_type": content_type,
                "meta": meta,
                "max_bytes": max_bytes,
                "expires_s": expires_s,
            }
        )
        return "http://store/shelf", {"key": key, "policy": "p"}


def sign(
    device: str, t: int, nonce: str, content_type: str = "image/jpeg", secret: str = "s3cret"
) -> str:
    message = f"{device}\n{t}\n{nonce}\n{content_type}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def client(clock: list[float] | None = None) -> tuple[TestClient, FakeSigner]:
    signer = FakeSigner()
    now = clock or [float(NOW)]
    return TestClient(create_app(SECRETS, signer, now=lambda: now[0])), signer


def ask(
    c: TestClient,
    *,
    device: str = "cam-harbour-1",
    t: int = NOW,
    nonce: str = "n" * 16,
    sig: str | None = None,
    body: dict[str, Any] | None = None,
):  # type: ignore[no-untyped-def]
    body = (
        body
        if body is not None
        else {"content_type": "image/jpeg", "trigger": "motion", "captured_at": str(NOW)}
    )
    headers = {
        "X-Device": device,
        "X-Time": str(t),
        "X-Nonce": nonce,
        "X-Signature": sig or sign(device, t, nonce, str(body.get("content_type"))),
    }
    return c.post("/v1/slots", json=body, headers=headers)


def test_a_signed_request_gets_a_form_for_one_server_named_object() -> None:
    c, signer = client()
    reply = ask(c)
    assert reply.status_code == 200
    body = reply.json()
    assert re.fullmatch(r"quarantine/cam-harbour-1/\d{8}/[0-9a-f]{32}\.jpg", body["key"])
    assert body["expires_in"] == 300 and body["url"] == "http://store/shelf"
    (form,) = signer.forms
    assert form["meta"] == {"trigger": "motion", "captured-at": str(NOW)}
    assert (form["content_type"], form["max_bytes"], form["expires_s"]) == (
        "image/jpeg",
        2 * 1024 * 1024,
        300,
    )


@pytest.mark.parametrize("skew", [300, -300])
def test_a_time_300_seconds_out_is_still_accepted(skew: int) -> None:
    c, _ = client()
    assert ask(c, t=NOW + skew).status_code == 200


@pytest.mark.parametrize(
    "case",
    [
        "unknown device",
        "blank secret",
        "bad signature",
        "301 s ahead",
        "301 s behind",
        "no nonce",
        "nonce again",
    ],
)
def test_every_authentication_failure_gets_the_same_refusal(case: str) -> None:
    c, _ = client()
    if case == "unknown device":
        reply = ask(c, device="cam-nobody")
    elif case == "blank secret":
        reply = ask(c, device="cam-blank", sig=sign("cam-blank", NOW, "n" * 16, secret=""))
    elif case == "bad signature":
        reply = ask(c, sig="0" * 64)
    elif case == "301 s ahead":
        reply = ask(c, t=NOW + 301)
    elif case == "301 s behind":
        reply = ask(c, t=NOW - 301)
    elif case == "no nonce":
        reply = ask(c, nonce="")
    else:
        assert ask(c).status_code == 200
        reply = ask(c)
    assert (reply.status_code, reply.json()) == (401, {"error": "Not authorised."})


def test_the_rate_limit_comes_after_authentication() -> None:
    c, _ = client()
    for k in range(10):
        assert ask(c, nonce=f"nonce-{k:011d}").status_code == 200
    assert ask(c, nonce="nonce-eleventh00").status_code == 429
    assert ask(c, device="cam-nobody", nonce="nonce-twelfth000").status_code == 401


def test_the_limit_frees_up_after_a_minute() -> None:
    clock = [float(NOW)]
    c, _ = client(clock)
    for k in range(10):
        ask(c, nonce=f"nonce-{k:011d}")
    clock[0] += 61
    assert ask(c, t=NOW + 61, nonce="nonce-after-a-min").status_code == 200


def test_only_jpeg_is_accepted() -> None:
    c, _ = client()
    assert ask(c, body={"content_type": "image/png"}).status_code == 415


@pytest.mark.parametrize(
    "body",
    [
        {"content_type": "image/jpeg", "trigger": "Motion!"},
        {"content_type": "image/jpeg", "captured_at": "1234567890123"},
        {"content_type": "image/jpeg", "trigger": "x" * 17},
    ],
)
def test_malformed_metadata_is_refused(body: dict[str, Any]) -> None:
    c, _ = client()
    assert ask(c, body=body).status_code == 400


def test_a_replayed_nonce_is_forgotten_once_its_window_has_passed() -> None:
    clock = [float(NOW)]
    c, _ = client(clock)
    assert ask(c).status_code == 200
    clock[0] += 700
    assert ask(c, t=NOW + 700).status_code == 200


@pytest.mark.parametrize("header", [("X-Time", "²"), ("X-Signature", "é" * 64)])
def test_a_header_outside_ascii_gets_the_same_refusal_as_any_other(header: tuple[str, str]) -> None:
    c, _ = client()
    headers = {
        "X-Device": "cam-harbour-1",
        "X-Time": str(NOW),
        "X-Nonce": "n" * 16,
        "X-Signature": sign("cam-harbour-1", NOW, "n" * 16),
    }
    headers[header[0]] = header[1]
    raw = {k: v.encode("latin-1") for k, v in headers.items()}
    reply = c.post("/v1/slots", json={"content_type": "image/jpeg"}, headers=raw)  # type: ignore[arg-type]
    assert (reply.status_code, reply.json()) == (401, {"error": "Not authorised."})


@pytest.mark.parametrize("field", [("trigger", "motion\n"), ("captured_at", "123\n")])
def test_a_metadata_value_with_a_trailing_newline_is_refused(field: tuple[str, str]) -> None:
    c, _ = client()
    assert ask(c, body={"content_type": "image/jpeg", field[0]: field[1]}).status_code == 400
