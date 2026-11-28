"""One telemetry message at a time: check it, store it or reject it on the record, and say
whether the broker may forget it. A lost database is retried four times; after that the message
is left unacknowledged for the broker to deliver again."""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from collections.abc import Callable

import psycopg

from quietshelf.ingest.store import Store
from quietshelf.telemetry import KeyLookup, Refused, check

log = logging.getLogger(__name__)


def _printable(text: str) -> str:
    """Text that Postgres will take: no NUL and no lone surrogates."""
    return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")[:200]


RETRY_WAITS = (0.25, 0.5, 1.0, 2.0)


class Ingest:
    def __init__(
        self,
        store: Store,
        keys: KeyLookup,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._store = store
        self._keys = keys
        self._sleep = sleep
        self.counts: Counter[str] = Counter()

    def handle(self, topic: str, payload: bytes) -> bool:
        """True when the broker may forget the message: stored, repeated, or rejected on the
        record. False only while the database is unreachable. Nothing a sender can put in a
        message makes this raise or stall: one such message once stopped ingest for good."""
        try:
            message: object = json.loads(payload)
        except (ValueError, RecursionError):  # bad JSON, bad UTF-8, or a number too long
            result: object = Refused("not-json", "not a JSON message")
        else:
            try:
                result = check(message, self._keys)
            except Exception as e:  # noqa: BLE001 - a key file or a check that cannot cope
                log.exception("A message could not be checked.")
                result = Refused("unusable", _printable(f"{type(e).__name__}: {e}"))
        waits = iter(RETRY_WAITS)
        while True:
            try:
                if isinstance(result, Refused):
                    self._store.reject(topic, payload, result)
                    self.counts[f"rejected:{result.reason}"] += 1
                else:
                    self.counts[self._store.write(result)] += 1  # type: ignore[arg-type]
                return True
            except psycopg.OperationalError as e:
                wait = next(waits, None)
                if wait is None:
                    log.error("The database is unreachable; the message is left for redelivery.")
                    return False
                log.warning("Database error (%s); trying again in %s s.", e, wait)
                self._sleep(wait)
                try:
                    self._store.reconnect()
                except psycopg.OperationalError:
                    pass
            except (psycopg.Error, ValueError) as e:  # ValueError covers text Postgres refuses
                if isinstance(result, Refused):
                    log.exception("Could not even record a rejection; the message is dropped.")
                    self.counts["lost"] += 1
                    return True
                result = Refused("unstorable", _printable(f"{type(e).__name__}: {e}"))
