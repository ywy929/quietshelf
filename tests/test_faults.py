"""Each fault on the camera's real network adapter, against a scripted transport."""

import hashlib
import hmac
import json
from collections.abc import Iterator

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from quietshelf.camera.net import FAULTS, RealNetwork
from quietshelf.settings import parse_record

TAG = parse_record("v=1\nssid=Harbour Street\npass=tins-and-loaves\nsec=psk\n")


class Script:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/v1/slots":
            fields = {"key": "quarantine/cam-harbour-1/20261129/" + "a" * 32 + ".jpg"}
            return httpx.Response(
                200,
                json={
                    "url": "http://store/shelf",
                    "fields": fields,
                    "key": fields["key"],
                    "expires_in": 300,
                },
            )
        return httpx.Response(204)

    def slots(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == "/v1/slots"]


@pytest.fixture
def net() -> Iterator[tuple[RealNetwork, Script]]:
    script = Script()
    network = RealNetwork(
        "cam-harbour-1",
        "s3cret",
        "http://upload",
        ("127.0.0.1", 1),
        Ed25519PrivateKey.generate(),
        publish_wait_s=0.05,
        transport=httpx.MockTransport(script),
    )
    yield network, script
    network.close()


def test_the_faults_are_the_ones_the_notes_name() -> None:
    assert FAULTS == (
        "ap-down",
        "cold-gateway",
        "lost-reply",
        "telemetry-down",
        "time-down",
        "bad-secret",
        "looping",
    )


def test_an_access_point_down_fails_the_join(net: tuple[RealNetwork, Script]) -> None:
    network, _ = net
    network.set_fault("ap-down", True)
    assert network.join(TAG) is None
    network.set_fault("ap-down", False)
    assert network.join(TAG) == 4.0


def test_time_servers_down_fail_the_sync(net: tuple[RealNetwork, Script]) -> None:
    network, _ = net
    network.set_fault("time-down", True)
    assert network.sync_time() is False


def test_a_cold_gateway_fails_the_first_slot_after_each_join(
    net: tuple[RealNetwork, Script],
) -> None:
    network, _ = net
    network.set_fault("cold-gateway", True)
    network.join(TAG)
    assert network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000) is None
    assert network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000) is not None
    network.join(TAG)
    assert network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000) is None


def test_a_lost_reply_stores_the_frame_but_reports_failure_once(
    net: tuple[RealNetwork, Script],
) -> None:
    network, script = net
    network.set_fault("lost-reply", True)
    slot = network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000)
    assert slot is not None
    assert network.put(slot, b"\xff\xd8frame\xff\xd9") is False
    assert [r.url.host for r in script.requests].count("store") == 1  # it did arrive
    assert network.put(slot, b"\xff\xd8frame\xff\xd9") is True
    assert "lost-reply" not in network.faults  # one reply only


def test_telemetry_down_fails_every_publish(net: tuple[RealNetwork, Script]) -> None:
    network, _ = net
    network.set_fault("telemetry-down", True)
    assert network.publish({"device": "cam-harbour-1"}) is False


def test_a_bad_secret_signs_with_the_wrong_key(net: tuple[RealNetwork, Script]) -> None:
    network, script = net
    network.set_fault("bad-secret", True)
    network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000)
    (request,) = script.slots()
    message = f"cam-harbour-1\n1800000000\n{request.headers['X-Nonce']}\nimage/jpeg".encode()
    assert (
        request.headers["X-Signature"] != hmac.new(b"s3cret", message, hashlib.sha256).hexdigest()
    )


def test_a_looping_firmware_asks_eleven_times(net: tuple[RealNetwork, Script]) -> None:
    network, script = net
    network.set_fault("looping", True)
    network.mint("cam-harbour-1", 1_800_000_000, "motion", 1_800_000_000)
    assert len(script.slots()) == 11
    assert len({r.headers["X-Nonce"] for r in script.slots()}) == 11
    assert json.loads(script.slots()[0].content)["content_type"] == "image/jpeg"


def test_an_unknown_fault_is_refused(net: tuple[RealNetwork, Script]) -> None:
    with pytest.raises(ValueError):
        net[0].set_fault("gremlins", True)
