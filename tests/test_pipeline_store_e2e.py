from typing import Any

import pytest
from conftest import BUCKET

from quietshelf.pipeline.store import MinioStore

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning"),
]


def test_the_store_round_trips_metadata_copies_deletes_and_lists(minio: Any) -> None:
    store = MinioStore(minio[0], BUCKET)
    key = "quarantine/cam-harbour-1/20261129/roundtrip.jpg"
    store.put(
        key,
        b"\xff\xd8frame\xff\xd9",
        "image/jpeg",
        {"trigger": "motion", "captured-at": "1800000000"},
    )
    got = store.get(key)
    assert got is not None and got.data == b"\xff\xd8frame\xff\xd9"
    assert got.metadata == {"trigger": "motion", "captured-at": "1800000000"}
    assert got.content_type == "image/jpeg"
    assert key in [k for k, _ in store.waiting()]
    store.copy(key, "poison/cam-harbour-1/20261129/roundtrip.jpg")
    store.delete(key)
    store.delete(key)  # deleting what is gone is fine
    assert store.get(key) is None
    assert store.get("poison/cam-harbour-1/20261129/roundtrip.jpg") is not None
