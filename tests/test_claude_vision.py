"""The Claude vision step, against a fake client: no request reaches the real API in tests."""

import base64
import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from quietshelf.pipeline.claude import MODEL, ClaudeVision
from quietshelf.pipeline.vision import VisionError, judge

MASKED = b"\xff\xd8masked frame\xff\xd9"


def reply(body: object, stop: str = "end_turn") -> SimpleNamespace:
    text = body if isinstance(body, str) else json.dumps(body)
    return SimpleNamespace(
        stop_reason=stop,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        model=MODEL,
    )


class FakeClient:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("error", response=httpx2.Response(code, request=request), body=None)


GOOD = {"bare_pct": 52, "confidence": 0.8, "sentence": "About half the tins are gone."}


def test_the_request_carries_only_the_masked_frame_and_the_answer_s_shape() -> None:
    client = FakeClient(reply(GOOD))
    a = ClaudeVision(client).assess(MASKED)  # type: ignore[arg-type]
    assert (a.bare_pct, a.confidence, a.sentence) == (52.0, 0.8, "About half the tins are gone.")
    (request,) = client.requests
    assert request["model"] == MODEL
    images = [b for m in request["messages"] for b in m["content"] if b["type"] == "image"]
    assert [base64.b64decode(i["source"]["data"]) for i in images] == [MASKED]
    schema = request["output_config"]["format"]["schema"]
    assert (
        schema["required"] == ["bare_pct", "confidence", "sentence"]
        and schema["additionalProperties"] is False
    )
    assert "black boxes" in request["system"]
    assert request["fallbacks"] == "default"


@pytest.mark.parametrize(
    "body",
    [
        {**GOOD, "bare_pct": 140},
        {**GOOD, "confidence": 1.5},
        {"bare_pct": 20, "confidence": 0.5},
        "not json",
        {**GOOD, "bare_pct": "lots"},
    ],
)
def test_an_answer_out_of_shape_is_a_failure_worth_retrying(body: object) -> None:
    with pytest.raises(VisionError) as e:
        ClaudeVision(FakeClient(reply(body))).assess(MASKED)  # type: ignore[arg-type]
    assert e.value.retryable


def test_an_answer_out_of_shape_then_a_good_one_takes_two_tries() -> None:
    waits: list[float] = []
    v = judge(
        ClaudeVision(FakeClient(reply({**GOOD, "bare_pct": 140}), reply(GOOD))),
        MASKED,
        sleep=waits.append,
    )  # type: ignore[arg-type]
    assert (v.state, v.bare_pct, v.attempts, waits, v.model) == ("partial", 52, 2, [1], MODEL)


def test_a_refused_key_gives_up_at_once() -> None:
    waits: list[float] = []
    client = FakeClient(status_error(anthropic.AuthenticationError, 401))
    v = judge(ClaudeVision(client), MASKED, sleep=waits.append)  # type: ignore[arg-type]
    assert (v.state, v.attempts, waits, len(client.requests)) == ("error", 1, [], 1)


@pytest.mark.parametrize(
    "failure",
    [
        status_error(anthropic.RateLimitError, 429),
        status_error(anthropic.InternalServerError, 529),
        anthropic.APIConnectionError(
            request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        ),
    ],
)
def test_busy_or_unreachable_is_retried(failure: Exception) -> None:
    waits: list[float] = []
    v = judge(ClaudeVision(FakeClient(failure, reply(GOOD))), MASKED, sleep=waits.append)  # type: ignore[arg-type]
    assert (v.state, v.attempts, waits) == ("partial", 2, [1])


def test_a_refusal_is_a_failure_not_worth_retrying() -> None:
    with pytest.raises(VisionError) as e:
        ClaudeVision(FakeClient(reply("", stop="refusal"))).assess(MASKED)  # type: ignore[arg-type]
    assert not e.value.retryable
