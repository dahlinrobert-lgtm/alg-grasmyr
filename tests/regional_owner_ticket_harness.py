"""PR-only isolated fixture qualification, not an actual owner approval."""
from pathlib import Path
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time

from scripts import algdata_source_budget as budget
from scripts import regional_checkpoint_r5 as r5
from scripts import regional_combined_broker_r5b as combined
from scripts import regional_owner_ticket_r5b as ticket
from scripts import regional_portal_probe_r5b as portal
from scripts.plan_regional_expansion_r4 import ZIP_SHA
from scripts.review_regional_portal_probe import retained_plan
from tests.regional_combined_broker_harness import Witness,fixture_html,cert
from tests.test_regional_owner_ticket import fixture_ticket


def run(artifact):
    assert ZIP_SHA==ticket.ARTIFACT_SHA
    candidate,requests=retained_plan(Path("."),artifact)
    report=[r for r in requests if portal.exact_report_url(r["url"])][0]
    # Synthetic context only. PR checkout revision is read, not claimed to be
    # authorized main. Digest pins bind the actual local fixture code/workflow.
    revision=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    policy=budget.Policy(30,600,4800)
    pins={"workflow_sha256":r5.digest(Path(".github/workflows/review-regional-owner-ticket.yml").read_bytes()),
          "runner_sha256":r5.digest(Path(__file__).read_bytes()),
          "containment_sha256":r5.digest(Path("tests/regional_combined_broker_harness.py").read_bytes()),
          "custody_sha256":r5.digest(Path("scripts/regional_owner_ticket_r5b.py").read_bytes()),
          "policy_sha256":r5.digest(policy.canonical().encode())}
    with tempfile.TemporaryDirectory(prefix="r5ticket-") as tmp:
        root=Path(tmp);key,crt=cert(root,"fixture")
        custody=root/"custody";custody.mkdir(mode=0o700)
        now=lambda:int(time.time()*1000)
        start=now()
        t,_,ctx=fixture_ticket()
        t.update(ticket_id=secrets.token_hex(16),revision=revision,not_before_ms=start,
                 not_after_ms=start+90000,**pins)
        raw=r5.canonical(t)
        ctx.update(checkout_sha=revision,approved_sha=revision,current_main_sha=revision,
                   approved_ticket_sha256=r5.digest(raw),**pins)
        with ticket.PrivateAttempt(custody) as attempt:
            claim=attempt.claim(raw,ctx,now())
            path=root/"ledger.db"
            ledger=budget.Ledger(path,policy,create=True)
            server=Witness(path,key,crt,"ok",fixture_html(candidate,report,"ok"))
            token=secrets.token_hex(32)
            broker=combined.CombinedBroker(ledger,budget.Window(start,claim["deadline_ms"]),now,
                candidate,requests,f"https://127.0.0.1:{server.port}",crt,token)
            sock=root/"broker.sock";config=root/"config.json"
            config.write_text(json.dumps({"socket":str(sock),"port":server.port,"token":token,
                                          "fault":"ok","candidate":candidate}));config.chmod(0o600)
            listener=combined.tls.SocketServer(sock,broker);sock.chmod(0o600);listener.timeout=.2
            command=["sudo","unshare","--net","--","bash","-c",
              'set -euo pipefail; ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; test -z "$(ip route show)"; exec runuser -u "$1" -- env -i HOME="$2" PATH="$3" PLAYWRIGHT_BROWSERS_PATH="$4" "$5" -m tests.regional_combined_broker_harness --child "$6"',
              "_",os.environ["USER"],os.environ["HOME"],os.environ["PATH"],
              os.path.join(os.environ["HOME"],".cache/ms-playwright"),sys.executable,str(config)]
            child=subprocess.Popen(command)
            try:
                end=time.monotonic()+35
                while child.poll() is None and time.monotonic()<end and now()<claim["deadline_ms"]:
                    listener.handle_request()
                assert child.poll()==0,"isolated child failure or timeout"
                result=broker.receipt()
                assert result["status"]=="COMBINED_FIXTURE_PASS"
                assert not server.unpaid and server.opaque==[True]
                assert [x[0] for x in server.hits]==["/","/report"] and result["charges"]==2
                receipt=attempt.finish(result,now())
                assert receipt["status"]=="FIXTURE_CUSTODY_PASS"
                assert all(receipt[k] is False for k in ticket.FLAGS)
                assert {x.name for x in custody.iterdir()}=={"attempt.json","receipt.json"}
                assert all(x.stat().st_mode&0o777==0o600 for x in custody.iterdir())
            finally:
                if child.poll() is None:child.kill();child.wait()
                listener.server_close();server.close();ledger.close()
        with ticket.PrivateAttempt(custody) as again:
            try:again.claim(raw,ctx,now())
            except (ValueError,FileExistsError):pass
            else:raise AssertionError("consumed fixture was replayable")
        print(json.dumps({"status":"OWNER_TICKET_FIXTURE_PASS","charges":2,"arrivals":2,
                          "replay_denied":True,"private_digest_receipt":True,
                          **ticket.FLAGS},sort_keys=True),flush=True)


if __name__=="__main__":
    if len(sys.argv)!=3 or sys.argv[1]!="--hosted-fixture":
        raise SystemExit("explicit hosted fixture flag and pinned artifact required")
    run(Path(sys.argv[2]))
