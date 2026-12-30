"""Actual Azure SDK request construction against a non-networking transport.

A deliberate transport abort captures the first request before any socket or
response parsing. These tests qualify request construction, not Azure service
response semantics.
"""
import unittest
from urllib.parse import urlsplit, parse_qs

from scripts.afo_packed_sdk_objects import (
    make_offline_sdk_objects, ENDPOINT, CONTAINER, NAMESPACE, HEAD_LIMIT,
)
from scripts.afo_compact_candidate import sha
from scripts.afo_packed_cloud_candidate import pack
from scripts.afo_recovery_checkpoint import encoded

try:
    from azure.core.pipeline.transport import HttpTransport
    from azure.core.exceptions import ServiceRequestError
    from azure.storage.blob import BlobLeaseClient
except ImportError:
    HttpTransport = None


class Captured(BaseException):
    """Stop at transport boundary without SDK retry or response decoding."""


if HttpTransport is not None:
    class CaptureTransport(HttpTransport):
        def __init__(self):
            self.requests = []
            self.fail_with_sdk_error = False

        def open(self):
            pass

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

        def send(self, request, **kwargs):
            self.requests.append((request, kwargs))
            if self.fail_with_sdk_error:
                raise ServiceRequestError("offline fixture injected connection error")
            raise Captured()


@unittest.skipIf(HttpTransport is None, "Azure SDK not installed locally; required hosted step")
class ActualSdkWireTests(unittest.TestCase):
    def setUp(self):
        self.transport = CaptureTransport()
        self.o = make_offline_sdk_objects(self.transport, "compact-fixture-wire")
        self.addCleanup(self.o.container.close)
        self.head = encoded({"x": 1})
        self.lease_id = "00000000-0000-4000-8000-000000000001"

    def capture(self, operation, method, key):
        previous = len(self.transport.requests)
        with self.assertRaises(Captured):
            operation()
        self.assertEqual(len(self.transport.requests), previous+1)
        request, _ = self.transport.requests[-1]
        url = urlsplit(request.url)
        self.assertEqual(url.scheme + "://" + url.netloc, ENDPOINT)
        self.assertEqual(url.path, "/" + CONTAINER + "/" + NAMESPACE + "compact-fixture-wire/" + key)
        self.assertEqual(request.method, method)
        self.assertNotIn("Authorization", request.headers)
        self.assertNotIn("sig", parse_qs(url.query))
        self.assertEqual(parse_qs(url.query).get("timeout"), ["10"])
        return request

    def test_create_only_single_put_and_range_get(self):
        request = self.capture(lambda: self.o.create("head.json", self.head), "PUT", "head.json")
        self.assertEqual(request.headers["If-None-Match"], "*")
        self.assertEqual(request.headers["x-ms-blob-type"], "BlockBlob")
        p = pack({"data": "fixture"})
        key = "packs/" + sha(p) + ".bin"
        request = self.capture(lambda: self.o.create(key,p), "PUT", key)
        self.assertEqual(request.headers["If-None-Match"], "*")
        request = self.capture(lambda: self.o.read("head.json"), "GET", "head.json")
        self.assertEqual(request.headers.get("x-ms-range") or request.headers.get("Range"),
                         f"bytes=0-{HEAD_LIMIT}")

    def test_lease_acquire_and_conditional_overwrite_headers(self):
        request = self.capture(self.o.acquire, "PUT", "head.json")
        self.assertEqual(request.headers["x-ms-lease-action"], "acquire")
        self.assertEqual(str(request.headers["x-ms-lease-duration"]), "-1")
        self.assertEqual(parse_qs(urlsplit(request.url).query)["comp"], ["lease"])
        # Acquire response deliberately not simulated; create a real SDK lease
        # handle with fixed fixture ID to inspect the subsequent request mapping.
        lease = BlobLeaseClient(self.o.container.get_blob_client(self.o.physical_prefix+"head.json"),
                                lease_id=self.lease_id)
        self.o._lease = lease
        request = self.capture(lambda: self.o.cas(self.head, '"etag-1"', lease), "PUT", "head.json")
        self.assertEqual(request.headers["If-Match"], '"etag-1"')
        self.assertEqual(request.headers["x-ms-lease-id"], self.lease_id)
        self.assertNotIn("If-None-Match", request.headers)
        for action, operation in (("renew",self.o.renew),("release",self.o.release)):
            request = self.capture(lambda: operation(lease), "PUT", "head.json")
            self.assertEqual(request.headers["x-ms-lease-action"], action)
            self.assertEqual(request.headers["x-ms-lease-id"], self.lease_id)
        self.assertIs(self.o._lease, lease)  # aborted release never clears ownership

    def test_sdk_connection_failure_not_retried(self):
        self.transport.fail_with_sdk_error = True
        with self.assertRaises(ServiceRequestError):
            self.o.create("head.json", self.head)
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.o.operations, 1)
