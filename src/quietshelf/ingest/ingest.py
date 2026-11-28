"""One telemetry message at a time: check it, store it or reject it on the record, and say
whether the broker may forget it. A lost database is retried four times; after that the message
is left unacknowledged for the broker to deliver again."""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Mapping

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from quietshelf.ingest.store import Store
from quietshelf.telemetry import Refused, check

log = logging.getLogger(__name__)
RETRY_WAITS = (0.25, 0.5, 1.0, 2.0)


class Ingest:
    def __init__(
        self,
        store: Store,
        keys: Mapping[str, Ed25519PublicKey],
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._store = store
        self._keys = keys
        self._sleep = sleep
        self.counts: Counter[str] = Counter()

    def handle(self, topic: str, payload: bytes) -> bool:
        try:
            message: object = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            result: object = Refused("not-json", "not a JSON message")
        else:
            result = check(message, self._keys)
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
            except psycopg.Error as e:
                if isinstance(result, Refused):
                    log.exception("Could not even record a rejection.")
                    return False
                result = Refused("unstorable", str(e)[:200])
