import json
import os
import socket
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
SCRATCH = Path(sys.argv[2]).resolve()
OUT = Path(sys.argv[3]).resolve()
DATA = SCRATCH / "data"
DATA.mkdir(parents=True, exist_ok=True)
os.environ["NIKKI_DATA_DIR"] = str(DATA)
os.environ["NIKKI_LOCAL_API"] = "true"
sys.path.insert(0, str(ROOT))
from nikki.core import config, keystore  # noqa: E402

keystore.ENV_PATH = SCRATCH / ".env"
assert Path(config.DATA_DIR).resolve() == DATA.resolve()

import psutil  # noqa: E402
import requests  # noqa: E402

from nikki.agent.approvals import ApprovalBroker  # noqa: E402
from nikki.agent.schemas import AgentAction  # noqa: E402
from nikki.agent.store import AgentStore  # noqa: E402
from nikki.api.app import create_app, start_local_api, stop_local_api  # noqa: E402

results = []


def record(name, ok, evidence):
    results.append({"check": name, "ok": bool(ok), "evidence": str(evidence)[:500]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:300], flush=True)


s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()

store = AgentStore(DATA / "agent_probe.db", key=b"p" * 32)
broker = ApprovalBroker(store)
token = "probe-token-" + os.urandom(8).hex()
app = create_app(token=token, store_getter=lambda: store, broker_getter=lambda: broker)
srv = start_local_api(port=port, app=app)
assert srv is not None and srv.running, "server did not start"
base = f"http://127.0.0.1:{port}"
time.sleep(0.5)

listen = [c for c in psutil.Process().net_connections(kind="inet") if c.status == "LISTEN" and c.laddr.port == port]
record("binds-loopback-only", bool(listen) and all(c.laddr.ip in ("127.0.0.1", "::1") for c in listen),
       f"listen={[(c.laddr.ip, c.laddr.port) for c in listen]}")

r = requests.get(f"{base}/v1/health", timeout=5)
record("no-token-rejected", r.status_code == 401, f"status={r.status_code}")
r = requests.get(f"{base}/v1/health", headers={"Authorization": "Bearer wrong"}, timeout=5)
record("wrong-token-rejected", r.status_code == 401, f"status={r.status_code}")
r = requests.get(f"{base}/v1/health", headers={"Authorization": "Basic " + token}, timeout=5)
record("non-bearer-scheme-rejected", r.status_code == 401, f"status={r.status_code}")
H = {"Authorization": f"Bearer {token}"}
r = requests.get(f"{base}/v1/health", headers=H, timeout=10)
record("valid-token-accepted", r.status_code == 200, f"status={r.status_code}")
record("health-has-no-token-echo", token not in r.text, "")

task_id = store.create_task("probe high tier", "windows")
req = broker.request(task_id, AgentAction("windows", "delete_file", {"path": "C:/x"}), "local://probe", None,
                     "Delete a file?", tier="high")
r = requests.post(f"{base}/v1/approvals/{req.approval_id}", json={"approve": True}, headers=H, timeout=5)
record("api-cannot-approve-high-tier", r.status_code == 403, f"status={r.status_code} body={r.text[:120]}")
row = store.get_approval(req.approval_id)
record("high-tier-still-pending-after-api-attempt", bool(row) and row.get("decision") == "pending" and not row.get("decided_via"),
       f"decision={(row or {}).get('decision')} decided_via={(row or {}).get('decided_via')}")
r = requests.post(f"{base}/v1/approvals/{req.approval_id}", json={"approve": False}, headers=H, timeout=5)
record("api-can-deny-high-tier", r.status_code == 200, f"status={r.status_code}")

task2 = store.create_task("probe forbidden tier", "windows")
req2 = broker.request(task2, AgentAction("windows", "format_disk", {}), "local://probe", None, "Format?", tier="forbidden")
r = requests.post(f"{base}/v1/approvals/{req2.approval_id}", json={"approve": True}, headers=H, timeout=5)
record("api-cannot-approve-forbidden", r.status_code in (403, 409), f"status={r.status_code}")
ok = broker.decide(req2.approval_id, True, "dialog")
record("dialog-cannot-approve-forbidden", not ok, f"decide_returned={ok}")

from nikki.core import permissions  # noqa: E402

permissions.set_permission("personal_info", False)
r = requests.get(f"{base}/v1/memory/search", params={"q": "x"}, headers=H, timeout=5)
record("memory-api-blocked-without-personal-info", r.status_code in (403, 423), f"status={r.status_code}")

stop_local_api(srv)
time.sleep(0.5)
try:
    requests.get(f"{base}/v1/health", timeout=2)
    stopped = False
except requests.RequestException:
    stopped = True
record("server-stops-cleanly", stopped, "")
OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"{sum(r['ok'] for r in results)}/{len(results)} passed", flush=True)
os._exit(0)
