from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PLATFORMS = (
    ("Windows", ("build-windows",), "artifacts/nikki-windows/*"),
    ("Ubuntu", ("build-ubuntu",), "artifacts/nikki-ubuntu/*"),
    ("macOS", ("build-macos", "build-macos-retry"), "artifacts/nikki-macos-*/*"),
)
LOG_LINES = 15
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ")
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")


def fetch(path: str) -> str:
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    request = urllib.request.Request(f"{base}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}")
    request.add_header("Accept", "application/vnd.github+json")
    token = os.environ.get("GH_TOKEN")
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def try_fetch(path: str) -> str:
    try:
        return fetch(path)
    except (urllib.error.URLError, OSError) as exc:
        print(f"Could not read {path}: {exc}")
        return ""


def log_excerpt(log: str) -> list[str]:
    lines = [_COLOUR.sub("", _STAMP.sub("", line)).rstrip() for line in log.splitlines()]
    errors = [i for i, line in enumerate(lines) if line.startswith("##[error]")]
    if not errors:
        return []
    start = max(0, errors[0] - LOG_LINES)
    return [line.replace("##[error]", "ERROR: ") for line in lines[start : errors[0] + 1] if line]


def problem(job: dict) -> tuple[str, list[str]]:
    if not job.get("steps"):
        return "GitHub had no machine free, so the build never started. Re-run the failed jobs later.", []
    bad = [s["name"] for s in job["steps"] if s.get("conclusion") in ("failure", "cancelled", "timed_out")]
    where = f' at "{bad[0]}"' if bad else ""
    notes = json.loads(try_fetch(f"check-runs/{job['id']}/annotations") or "[]")
    said = [
        n["message"].strip()
        for n in notes
        if n.get("annotation_level") == "failure" and not n["message"].startswith("Process completed with exit code")
    ]
    reason = f"The build {'stopped' if job.get('conclusion') == 'cancelled' else 'failed'}{where}."
    return " ".join([reason, *said]), log_excerpt(try_fetch(f"actions/jobs/{job['id']}/logs"))


def review(jobs: list[dict]) -> list[dict]:
    out = []
    for platform, names, files in PLATFORMS:
        mine = [j for j in jobs if j["name"].split(" ")[0] in names and j.get("conclusion") != "skipped"]
        built = any(j.get("conclusion") == "success" for j in mine)
        out.append({"platform": platform, "built": built, "files": files, "jobs": [] if built else mine})
    return out


def main() -> int:
    run = os.environ["GITHUB_RUN_ID"]
    results = review(json.loads(fetch(f"actions/runs/{run}/jobs?filter=latest&per_page=100"))["jobs"])
    summary = ["## Build results", ""]
    details: list[str] = []
    for result in results:
        if result["built"]:
            summary.append(f"- ✅ **{result['platform']}**: built and passed its checks")
            continue
        summary.append(f"- ❌ **{result['platform']}**: not published")
        if not result["jobs"]:
            details += ["", f"### {result['platform']}", "", "The build did not run."]
            print(f"::error title={result['platform']} build::The build did not run.")
        for job in result["jobs"]:
            reason, excerpt = problem(job)
            details += ["", f"### {result['platform']} ({job['name']})", "", reason, "", f"[Full log]({job['html_url']})"]
            if excerpt:
                details += ["", "````text", *excerpt, "````"]
            flat = reason.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title={result['platform']} build::{flat}")
    text = "\n".join([*summary, *details, ""])
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)

    missing = [r["platform"] for r in results if not r["built"]]
    notes = f"**Not available in this release:** {', '.join(missing)}.\n" if missing else ""
    Path("release-notes.md").write_text(notes, encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            handle.write("files<<END_FILES\n" + "".join(r["files"] + "\n" for r in results if r["built"]) + "END_FILES\n")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
