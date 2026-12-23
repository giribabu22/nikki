import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
env = root / ".env"
secret_name = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.I)
values = []
for raw in env.read_text(encoding="utf-8-sig", errors="replace").splitlines():
    m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", raw)
    if not m or not secret_name.search(m.group(1)):
        continue
    v = m.group(2).strip().strip("'\"")
    if len(v) >= 8 and v.lower() not in {"true", "false", "none", "changeme"}:
        values.append(v)

patterns = {
    "openai_sk": re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    "anthropic": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "google_aiza": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "bearer": re.compile(r"Bearer\s+[A-Za-z0-9._\-]{20,}"),
    "github_pat": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    "kv_secret": re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[=:]\s*['\"]?(?!\[redacted|<redacted|\*)[A-Za-z0-9_\-]{16,}"),
}

targets = []
data = root / "data"
for p in data.glob("*.log*"):
    targets.append(p)
for sub in ("crashes", "history"):
    d = data / sub
    if d.is_dir():
        targets.extend(x for x in d.rglob("*") if x.is_file() and x.stat().st_size < 50_000_000)
for name in ("crash_reports.json", "conversation.jsonl", "dialogue_classifier_shadow.jsonl"):
    if (data / name).exists():
        targets.append(data / name)

print(f"secret values loaded from .env: {len(values)}")
total = 0
for p in targets:
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"{p.relative_to(root)}: unreadable ({exc.__class__.__name__})")
        continue
    exact = sum(text.count(v) for v in values)
    pat = {k: len(r.findall(text)) for k, r in patterns.items()}
    hits = exact + sum(pat.values())
    total += hits
    if hits:
        print(f"{p.relative_to(root)}: exact_env_values={exact} patterns={ {k: n for k, n in pat.items() if n} }")
print(f"files scanned: {len(targets)}  total hits: {total}")
