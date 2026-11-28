"""The bucket, as the pipeline uses it: read a raw frame, write the masked copy and the verdict,
move a poison frame aside, delete the raw, and list what is still waiting."""

from __future__ import annotations

import io
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from minio import Minio
from minio.commonconfig import CopySource
from minio.error import S3Error

META_PREFIX = "x-amz-meta-"


@dataclass(frozen=True)
class Stored:
    data: bytes
    metadata: dict[str, str] = field(default_factory=dict)
    content_type: str = "application/octet-stream"


class Store(Protocol):
    def get(self, key: str) -> Stored | None: ...
    def put(
        self, key: str, data: bytes, content_type: str, metadata: dict[str, str] | None = None
    ) -> None: ...
    def copy(self, source: str, target: str) -> None: ...
    def delete(self, key: str) -> None: ...


class MinioStore:
    def __init__(self, client: Minio, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def get(self, key: str) -> Stored | None:
        try:
            reply = self.client.get_object(self.bucket, key)
        except S3Error as e:
            if e.code == "NoSuchKey":
                return None
            raise
        try:
            data = reply.read()
            meta = {
                k[len(META_PREFIX) :].lower(): v
                for k, v in reply.headers.items()
                if k.lower().startswith(META_PREFIX)
            }
            return Stored(data, meta, reply.headers.get("Content-Type", ""))
        finally:
            reply.close()
            reply.release_conn()

    def put(
        self, key: str, data: bytes, content_type: str, metadata: dict[str, str] | None = None
    ) -> None:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", "datetime.datetime.utcnow", DeprecationWarning)
            self.client.put_object(
                self.bucket,
                key,
                io.BytesIO(data),
                len(data),
                content_type=content_type,
                metadata=dict(metadata or {}),
            )

    def copy(self, source: str, target: str) -> None:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", "datetime.datetime.utcnow", DeprecationWarning)
            self.client.copy_object(self.bucket, target, CopySource(self.bucket, source))

    def delete(self, key: str) -> None:
        self.client.remove_object(self.bucket, key)  # deleting what is gone is success

    def waiting(self, prefix: str = "quarantine/") -> Iterator[tuple[str, datetime]]:
        for obj in self.client.list_objects(self.bucket, prefix=prefix, recursive=True):
            if obj.object_name and obj.last_modified:
                yield obj.object_name, obj.last_modified
