import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
for i, r in enumerate(d["runs"]):
    m = r.get("milestones", {})
    print(f"run{i+1} milestones:", {k: v for k, v in m.items()})
    lag = r.get("ui_lag") or {}
    print("  ui_lag keys:", list(lag)[:12])
    big = [x for x in (lag.get("events") or lag.get("samples") or []) if isinstance(x, (list, dict))]
    print("  big lags:", big[:5])
    print("  log lines with 3D/QML/avatar:", [l for l in r.get("log_tail", []) if "3D" in l][:5])
