import json

from web import TestClient

from quietshelf.pipeline.service import create_app

RAW = "quarantine/cam-harbour-1/20261129/0123abcd.jpg"


class Failing:
    devices = {"cam-harbour-1": 270}

    def handle(self, key: str) -> str:
        raise RuntimeError("the store is unreachable")


def event(key: str) -> bytes:
    return json.dumps(
        {"Records": [{"s3": {"bucket": {"name": "shelf"}, "object": {"key": key}}}]}
    ).encode()


def test_a_frame_that_fails_is_left_to_the_sweep_so_the_event_queue_keeps_moving() -> None:
    c = TestClient(create_app(Failing(), {"cam-harbour-1": 270}, "t0ken"))  # type: ignore[arg-type]
    reply = c.post("/events", content=event(RAW), headers={"Authorization": "Bearer t0ken"})
    assert reply.status_code == 200 and reply.json()["deferred"] == 1


def test_a_token_outside_ascii_is_refused_not_a_crash() -> None:
    c = TestClient(create_app(Failing(), {"cam-harbour-1": 270}, "t0ken"))  # type: ignore[arg-type]
    reply = c.post(
        "/events", content=event(RAW), headers={"Authorization": "Bearer é".encode("latin-1")}
    )  # type: ignore[dict-item]
    assert reply.status_code == 401
