"""Fixed synthetic-only manual two-runner Azure smoke; no portal interaction."""
import asyncio
import json
import os
import re
import sys

from .afo_cloud_journal import AzureObjects, SyntheticHandoff, recover_remote
from tests.test_afo_durable_recovery import fixture, valid


async def run(phase, collection, expected):
    from azure.identity import AzureCliCredential
    from azure.storage.blob import BlobServiceClient

    if not re.fullmatch(r"synthetic-n4-[0-9]{1,20}-[0-9]{1,4}", collection):
        raise ValueError("Invalid run-specific synthetic collection")
    if phase == "first" and expected or phase == "second" and not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Invalid handoff witness")
    now, basis = fixture()
    basis = dict(basis, collection_id=collection)
    calls = []

    async def fetch(item):
        if phase == "first" and item["afo_id"] == "01-002":
            raise SyntheticHandoff()
        calls.append(item["afo_id"])
        return valid(item)

    with AzureCliCredential() as credential:
        with BlobServiceClient("https://stskogkolldata.blob.core.windows.net",
                               credential=credential, retry_total=0,
                               connection_timeout=10, read_timeout=10) as service:
            objects = AzureObjects(service.get_container_client("national-algdata"), collection)
            result = await recover_remote(objects, basis, fetch, lambda: now, asyncio.sleep,
                                          initialize=phase == "first",
                                          expected_head=expected or None,
                                          controlled_handoff=phase == "first")
            if phase == "first":
                assert result["handoff"] and calls == ["01-001"]
            else:
                assert not result["handoff"] and result["receipt"]["complete"]
                assert calls == ["01-002", "01-003"]
            print(json.dumps({"phase": phase, "head": result["head"], "fake_fetches": len(calls),
                              "logical_storage_operations": objects.operations,
                              "portal_requests": 0, "production_write": False}))
            if phase == "first":
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                    f.write("head=" + result["head"] + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in {"first", "second"}:
        raise SystemExit("Expected first/second, synthetic collection, handoff hash")
    asyncio.run(run(*sys.argv[1:]))
