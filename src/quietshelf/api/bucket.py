"""The bucket as the read broker sees it. Listing and reading use the service's own client;
links are signed by a second client set to the public address the browser uses, with the
region given so that signing needs no call to the store."""

from __future__ import annotations

import warnings
from datetime import timedelta

from minio import Minio
from minio.error import S3Error


class MinioBucket:
    def __init__(self, client: Minio, signer: Minio, bucket: str) -> None:
        self._client = client
        self._signer = signer
        self._bucket = bucket

    def listing(self, prefix: str) -> list[tuple[str, float]]:
        return [
            (o.object_name, o.last_modified.timestamp())
            for o in self._client.list_objects(self._bucket, prefix=prefix, recursive=True)
            if o.object_name and o.last_modified
        ]

    def read(self, key: str) -> bytes | None:
        try:
            reply = self._client.get_object(self._bucket, key)
        except S3Error as e:
            if e.code == "NoSuchKey":
                return None
            raise
        try:
            return reply.read()
        finally:
            reply.close()
            reply.release_conn()

    def sign(self, key: str, seconds: int) -> str:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", "datetime.datetime.utcnow", DeprecationWarning)
            return self._signer.presigned_get_object(
                self._bucket, key, expires=timedelta(seconds=seconds)
            )
