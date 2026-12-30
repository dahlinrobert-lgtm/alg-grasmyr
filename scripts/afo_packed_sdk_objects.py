"""N4c.2a SDK-shaped bounded storage seam, offline only.

The real SDK factory only creates an anonymous .invalid endpoint with an
explicit transport. There is deliberately no production container factory,
credential discovery, workflow dispatch or source entry point.
"""
from __future__ import annotations

import re

from .afo_compact_candidate import canonical, sha
from .afo_packed_cloud_candidate import PREFIX, PACK_LIMIT, LIMIT, unpack

ENDPOINT = "https://offlinepackedfixture.invalid"
CONTAINER = "national-algdata"
NAMESPACE = "national-algdata/report3-recovery-n4-packed-synthetic/"
COLLECTION = re.compile(r"compact-fixture-[a-zA-Z0-9_-]{1,48}")
PACK_KEY = re.compile(r"packs/([0-9a-f]{64})\.bin")
ETAG = re.compile(r'"[^"\r\n]{1,128}"')
HEAD_LIMIT = 4096
TIMEOUT = 10


class SdkPackedObjects:
    """Map the strictly fixture-only journal protocol to SDK blob methods.

    prefix is the existing journal's logical fixture identity; physical_prefix
    is the distinct bounded storage path. No mapping accepts a caller URL
    or a real account. The injected container in unit tests is a double.
    """

    def __init__(self, container, collection, *, if_not_modified, limit=LIMIT):
        if (getattr(container, "url", None) != f"{ENDPOINT}/{CONTAINER}"
                or getattr(container, "container_name", None) != CONTAINER
                or not isinstance(collection, str) or not COLLECTION.fullmatch(collection)
                or if_not_modified is None or type(limit) is not int
                or not 30 <= limit <= LIMIT):
            raise ValueError("Exact offline SDK namespace and grant required")
        self.container = container
        self.prefix = PREFIX + collection + "/"
        self.physical_prefix = NAMESPACE + collection + "/"
        self.condition = if_not_modified
        self.limit, self.operations = limit, 0
        self._lease = None

    @staticmethod
    def _maximum(key):
        if key == "head.json":
            return HEAD_LIMIT
        if isinstance(key, str) and PACK_KEY.fullmatch(key):
            return PACK_LIMIT
        raise ValueError("Forbidden object key")

    @classmethod
    def _validate(cls, key, raw):
        if not isinstance(raw, bytes) or not 0 < len(raw) <= cls._maximum(key):
            raise ValueError("Object byte bound")
        if key == "head.json":
            if not isinstance(canonical(raw), dict):
                raise ValueError("Head must be canonical object")
        elif sha(raw) != PACK_KEY.fullmatch(key).group(1) or not isinstance(unpack(raw), dict):
            raise ValueError("Pack identity or envelope mismatch")

    def _blob(self, key):
        self._maximum(key)
        return self.container.get_blob_client(self.physical_prefix + key)

    def count(self):
        if self.operations >= self.limit:
            raise RuntimeError("Storage grant exhausted")
        self.operations += 1

    def _require_lease(self, lease):
        if lease is None or self._lease is not lease:
            raise ValueError("Foreign or inactive lease")

    def create(self, key, raw):
        self._validate(key, raw)
        self.count()
        self._blob(key).upload_blob(raw, length=len(raw), overwrite=False,
                                    max_concurrency=1, timeout=TIMEOUT)

    def read(self, key):
        maximum = self._maximum(key)
        self.count()
        response = self._blob(key).download_blob(offset=0, length=maximum + 1,
                                                max_concurrency=1, timeout=TIMEOUT)
        # Inspect the properties of this same download (not a separate call).
        etag = response.properties.etag
        if not isinstance(etag, str) or not ETAG.fullmatch(etag):
            raise ValueError("Missing or invalid strong ETag")
        result = bytearray()
        for chunk in response.chunks():
            if not isinstance(chunk, bytes) or len(result) + len(chunk) > maximum:
                raise ValueError("Download exceeded object bound")
            result.extend(chunk)
        raw = bytes(result)
        self._validate(key, raw)
        return raw, etag

    def acquire(self):
        if self._lease is not None:
            raise ValueError("Lease already held")
        self.count()
        lease = self._blob("head.json").acquire_lease(lease_duration=-1, timeout=TIMEOUT)
        if lease is None:
            raise ValueError("Missing acquired lease")
        self._lease = lease
        return lease

    def renew(self, lease):
        self._require_lease(lease)
        self.count()
        lease.renew(timeout=TIMEOUT)

    def release(self, lease):
        self._require_lease(lease)
        self.count()
        lease.release(timeout=TIMEOUT)
        self._lease = None  # Only after acknowledged release.

    def cas(self, raw, etag, lease):
        self._validate("head.json", raw)
        self._require_lease(lease)
        if not isinstance(etag, str) or not ETAG.fullmatch(etag):
            raise ValueError("Exact strong ETag required")
        self.count()
        self._blob("head.json").upload_blob(
            raw, length=len(raw), overwrite=True, etag=etag,
            match_condition=self.condition, lease=lease, max_concurrency=1, timeout=TIMEOUT)


def make_offline_sdk_objects(transport, collection, *, limit=LIMIT):
    """Actual Azure SDK, anonymous fixed .invalid endpoint, injected transport.

    Transport must be a non-networking test fixture. It is not created here,
    and no live configuration or credential is accepted.
    """
    from azure.core import MatchConditions
    from azure.core.pipeline.transport import HttpTransport
    from azure.storage.blob import ContainerClient
    if not isinstance(transport, HttpTransport):
        raise ValueError("Explicit SDK test transport required")
    if not isinstance(collection, str) or not COLLECTION.fullmatch(collection):
        raise ValueError("Invalid fixture collection")
    if type(limit) is not int or not 30 <= limit <= LIMIT:
        raise ValueError("Invalid grant")
    container = ContainerClient(
        account_url=ENDPOINT, container_name=CONTAINER, credential=None,
        transport=transport, retry_total=0, retry_connect=0, retry_read=0,
        retry_status=0, retry_to_secondary=False,
        connection_timeout=TIMEOUT, read_timeout=TIMEOUT,
        max_single_put_size=PACK_LIMIT, max_single_get_size=PACK_LIMIT + 1,
        max_chunk_get_size=PACK_LIMIT + 1, use_env_settings=False,
    )
    return SdkPackedObjects(container, collection, limit=limit,
                            if_not_modified=MatchConditions.IfNotModified)
