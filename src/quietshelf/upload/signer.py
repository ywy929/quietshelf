"""Presigned POST forms from MinIO (any S3-compatible store): the policy binds the object's
name, content type, metadata and size range, so the store refuses an upload that differs."""

from __future__ import annotations

import warnings
from datetime import UTC, datetime, timedelta

from minio import Minio
from minio.datatypes import PostPolicy


class MinioSigner:
    def __init__(self, client: Minio, bucket: str, public_url: str) -> None:
        self._client = client
        self._bucket = bucket
        self._url = f"{public_url.rstrip('/')}/{bucket}"

    def form(
        self, key: str, content_type: str, meta: dict[str, str], max_bytes: int, expires_s: int
    ) -> tuple[str, dict[str, str]]:
        policy = PostPolicy(self._bucket, datetime.now(UTC) + timedelta(seconds=expires_s))
        policy.add_equals_condition("key", key)
        policy.add_equals_condition("Content-Type", content_type)
        for name, value in meta.items():
            policy.add_equals_condition(f"x-amz-meta-{name}", value)
        policy.add_content_length_range_condition(1, max_bytes)
        with warnings.catch_warnings():
            # The client library calls datetime.utcnow(), which Python now deprecates.
            warnings.filterwarnings("ignore", "datetime.datetime.utcnow", DeprecationWarning)
            fields = dict(self._client.presigned_post_policy(policy))
        fields["key"] = key
        fields["Content-Type"] = content_type
        for name, value in meta.items():
            fields[f"x-amz-meta-{name}"] = value
        return self._url, fields
