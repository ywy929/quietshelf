"""The vision step on Claude, used when an API key is configured.

It sees only the masked frame (§7.7). Its answer is held to a schema by structured outputs:
a whole percentage of the shelf that is bare, a confidence and one sentence. The state is not
asked for; the pipeline derives it from fixed lines (§7.8). Busy, overloaded or unreachable is
worth another try, and so is an answer out of shape; a refused key or request is not (§7.10).
The SDK's own retries are off, so the pipeline's three tries are the only ones.
"""

from __future__ import annotations

import base64
import json
import math
from typing import Any

import anthropic

from quietshelf.pipeline.vision import Assessment, VisionError

MODEL = "claude-opus-5-5"
SYSTEM = (
    "You look at one frame from a battery camera watching a shop shelf of tinned goods. "
    "Solid black boxes in the frame are privacy masks over people's faces: ignore them, and "
    "never describe a person. Judge only the shelf: what share of its product area, as a "
    "whole number from 0 to 100, is bare, how confident you are from 0 to 1, and one short "
    "sentence of evidence about the shelf. If no shelf is in view, say so in the sentence and "
    "give a low confidence."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "bare_pct": {"type": "integer"},
        "confidence": {"type": "number"},
        "sentence": {"type": "string"},
    },
    "required": ["bare_pct", "confidence", "sentence"],
    "additionalProperties": False,
}


class ClaudeVision:
    name = MODEL

    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        self._client = client or anthropic.Anthropic(max_retries=0, timeout=60.0)

    def assess(self, masked_jpeg: bytes) -> Assessment:
        image = base64.standard_b64encode(masked_jpeg).decode("ascii")
        try:
            response: Any = self._client.beta.messages.create(
                model=MODEL,
                max_tokens=4096,
                system=SYSTEM,
                # A plain judgement: low effort is enough, and the answer's shape is fixed.
                output_config={
                    "effort": "low",
                    "format": {"type": "json_schema", "schema": SCHEMA},
                },
                # On a policy decline, the API retries on the model it picks for the category.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/jpeg",
                                    "data": image,
                                },
                            },
                            {"type": "text", "text": "How bare is this shelf?"},
                        ],
                    }
                ],
            )
        except (anthropic.RateLimitError, anthropic.InternalServerError) as e:
            raise VisionError(f"busy ({e.status_code})", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise VisionError(f"refused ({e.status_code})", retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise VisionError("unreachable", retryable=True) from e
        if response.stop_reason == "refusal":
            raise VisionError("the model declined to judge this frame", retryable=False)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            body = json.loads(text)
            pct, confidence, sentence = body["bare_pct"], body["confidence"], body["sentence"]
        except (ValueError, KeyError, TypeError) as e:
            raise VisionError("the answer was not in shape", retryable=True) from e
        if (
            isinstance(pct, bool)
            or not isinstance(pct, int)
            or not 0 <= pct <= 100
            or isinstance(confidence, bool)
            or not isinstance(confidence, int | float)
            or not math.isfinite(confidence)
            or not 0 <= confidence <= 1
            or not isinstance(sentence, str)
        ):
            raise VisionError("the answer was out of range", retryable=True)
        return Assessment(float(pct), float(confidence), sentence.strip()[:280])
