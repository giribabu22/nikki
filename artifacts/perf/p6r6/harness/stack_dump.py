import json, sys, collections
d = json.load(open(sys.argv[1], encoding="utf-8"))
r = d["runs"][0]
print("spikes:", r["ui_lag"]["spikes"])
print("metrics:", {k: r["metrics"].get(k) for k in ("live.ready_s", "live.ui_lag.post_ready_max_s", "live.main_cpu_pct.idle_mean", "live.main_rss_mb.peak", "live.mcp_loaded_during_run")})
keys = [k for k in r if "stack" in k.lower() or "sample" in k.lower()]
print("keys:", keys, list(r.keys())[:40])
