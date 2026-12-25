import sys
import xml.etree.ElementTree as ET

for path in sys.argv[1:]:
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    tot = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    t = 0.0
    for s in suites:
        for k in tot:
            tot[k] += int(s.get(k, 0))
        t += float(s.get("time", 0))
    passed = tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"]
    print(f"{path}: tests={tot['tests']} passed={passed} failed={tot['failures']} errors={tot['errors']} skipped={tot['skipped']} time={t:.1f}s")
    for case in root.iter("testcase"):
        for child in case:
            if child.tag in ("failure", "error"):
                msg = (child.get("message") or "").splitlines()[0][:200] if child.get("message") else ""
                print(f"  {child.tag.upper()}: {case.get('classname')}::{case.get('name')} :: {msg}")
