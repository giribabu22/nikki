import sys
import xml.etree.ElementTree as ET


def outcomes(path):
    res = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        key = f"{case.get('classname')}::{case.get('name')}"
        status = "passed"
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                status = child.tag
        res[key] = status
    return res


base = outcomes(sys.argv[1])
new = outcomes(sys.argv[2])
bad = ("failure", "error")
print("baseline bad:", sum(v in bad for v in base.values()), " new bad:", sum(v in bad for v in new.values()))
print("\n== bad in NEW, bad in BASELINE (pre-existing):")
for k in sorted(new):
    if new[k] in bad and base.get(k) in bad:
        print("  ", k)
print("\n== bad in NEW, passed in BASELINE (newly failing vs baseline):")
for k in sorted(new):
    if new[k] in bad and base.get(k) == "passed":
        print("  ", k)
print("\n== bad in NEW, absent from BASELINE (new test or renamed):")
for k in sorted(new):
    if new[k] in bad and k not in base:
        print("  ", k)
print("\n== bad in BASELINE, passed in NEW (fixed since):")
for k in sorted(base):
    if base[k] in bad and new.get(k) == "passed":
        print("  ", k)
print("\n== bad in BASELINE, absent from NEW:")
for k in sorted(base):
    if base[k] in bad and k not in new:
        print("  ", k)
print("\nskipped in new:", sum(v == "skipped" for v in new.values()), " tests only in new:", len(set(new) - set(base)), " only in base:", len(set(base) - set(new)))
