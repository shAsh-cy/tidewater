"""ObjectStore over an S3-compatible service, for ``s3://``, ``s3a://`` and ``s3n://`` locations."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import boto3
import botocore.config
import botocore.exceptions

from tidewater.core.errors import (
    ObjectNotFoundError,
    PathSafetyError,
    PermanentStoreError,
    StoreError,
    TransientStoreError,
)
from tidewater.core.types import ObjectInfo
from tidewater.store.location import parse_location

S3_SCHEME = "s3"
"""What ``parse_location`` folds ``s3``, ``s3a`` and ``s3n`` into."""
_NOT_FOUND_CODES = frozenset({"NoSuchKey", "NoSuchBucket", "NotFound", "404"})
_TRANSIENT_CODES = frozenset(
    {
        "SlowDown",
        "Throttling",
        "ThrottlingException",
        "RequestTimeout",
        "RequestTimeoutException",
        "InternalError",
        "ServiceUnavailable",
        "RequestLimitExceeded",
        "OperationAborted",
    }
)
_RANGE_PAST_END_CODES = frozenset({"InvalidRange", "416"})


def split_s3_location(path: str) -> tuple[str, str, str]:
    """Split ``s3://bucket/key`` into (scheme, bucket, key).

    The location is parsed by ``store.location``, the one parser of the package, so the
    three S3 schemes in any letter case are accepted here exactly as the path guard accepts
    them. The scheme is returned as it was written, because ``list`` answers in the
    spelling it was asked in.
    """
    try:
        location = parse_location(path)
    except PathSafetyError as err:
        raise PermanentStoreError(f"not an S3 location: {path}") from err
    if location.scheme != S3_SCHEME:
        raise PermanentStoreError(f"not an S3 location: {path}")
    return path.partition("://")[0], location.authority, location.path.removeprefix("/")


def classify_s3_error(path: str, err: Exception) -> StoreError:
    """Map a botocore exception to the store error hierarchy."""
    if isinstance(err, botocore.exceptions.ClientError):
        error = err.response.get("Error", {})
        code = str(error.get("Code", ""))
        status = int(err.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0)
        if code in _NOT_FOUND_CODES or status == 404:
            return ObjectNotFoundError(path)
        if code in _TRANSIENT_CODES or status >= 500 or status == 429:
            return TransientStoreError(f"{path}: {code or status}")
        return PermanentStoreError(f"{path}: {code or status}")
    transient = (
        botocore.exceptions.ConnectionError,
        botocore.exceptions.HTTPClientError,
        botocore.exceptions.ResponseStreamingError,
    )
    if isinstance(err, transient):
        return TransientStoreError(f"{path}: {type(err).__name__}")
    return PermanentStoreError(f"{path}: {type(err).__name__}")


_BOTO_ERRORS = (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError)


class S3Store:
    """Objects in S3 buckets. ``created_ms`` is the object's LastModified time."""

    def __init__(
        self,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
        *,
        path_style: bool = True,
    ) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=botocore.config.Config(
                s3={"addressing_style": "path" if path_style else "virtual"},
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    @property
    def client(self) -> Any:
        """The boto3 client, exposed so tests can attach a botocore Stubber."""
        return self._client

    def put(self, path: str, data: bytes) -> None:
        _scheme, bucket, key = split_s3_location(path)
        try:
            self._client.put_object(Bucket=bucket, Key=key, Body=data)
        except _BOTO_ERRORS as err:
            raise classify_s3_error(path, err) from err

    def get(self, path: str) -> bytes:
        _scheme, bucket, key = split_s3_location(path)
        try:
            body: bytes = self._client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except _BOTO_ERRORS as err:
            raise classify_s3_error(path, err) from err
        return body

    def get_range(self, path: str, offset: int, length: int) -> bytes:
        _scheme, bucket, key = split_s3_location(path)
        if offset < 0 or length < 0:
            raise PermanentStoreError(f"invalid range {offset}+{length} for {path}")
        if length == 0:
            return b""
        try:
            response = self._client.get_object(Bucket=bucket, Key=key, Range=f"bytes={offset}-{offset + length - 1}")
            body: bytes = response["Body"].read()
        except botocore.exceptions.ClientError as err:
            if str(err.response.get("Error", {}).get("Code", "")) in _RANGE_PAST_END_CODES:
                return b""
            raise classify_s3_error(path, err) from err
        except botocore.exceptions.BotoCoreError as err:
            raise classify_s3_error(path, err) from err
        return body

    def head(self, path: str) -> ObjectInfo:
        _scheme, bucket, key = split_s3_location(path)
        try:
            response = self._client.head_object(Bucket=bucket, Key=key)
        except _BOTO_ERRORS as err:
            raise classify_s3_error(path, err) from err
        return ObjectInfo(
            path=path,
            size_bytes=int(response["ContentLength"]),
            created_ms=int(response["LastModified"].timestamp() * 1000),
        )

    def exists(self, path: str) -> bool:
        try:
            self.head(path)
        except ObjectNotFoundError:
            return False
        return True

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        scheme, bucket, key_prefix = split_s3_location(prefix)
        token: str | None = None
        while True:
            arguments: dict[str, Any] = {"Bucket": bucket, "Prefix": key_prefix}
            if token is not None:
                arguments["ContinuationToken"] = token
            try:
                page = self._client.list_objects_v2(**arguments)
            except _BOTO_ERRORS as err:
                raise classify_s3_error(prefix, err) from err
            for entry in page.get("Contents", ()):
                yield ObjectInfo(
                    path=f"{scheme}://{bucket}/{entry['Key']}",
                    size_bytes=int(entry["Size"]),
                    created_ms=int(entry["LastModified"].timestamp() * 1000),
                )
            if not page.get("IsTruncated"):
                return
            token = page.get("NextContinuationToken")
            if not token:
                raise TransientStoreError(f"{prefix}: truncated listing without a continuation token")

    def delete(self, path: str) -> None:
        _scheme, bucket, key = split_s3_location(path)
        try:
            self._client.delete_object(Bucket=bucket, Key=key)
        except _BOTO_ERRORS as err:
            raise classify_s3_error(path, err) from err
