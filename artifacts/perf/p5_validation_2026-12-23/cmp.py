import sys, xml.etree.ElementTree as E
def load(p):
    r = E.parse(p).getroot(); s = r if r.tag == 'testsuite' else r[0]
    bad = {}
    for tc in s.iter('testcase'):
        for kind in ('failure', 'error'):
            el = tc.find(kind)
            if el is not None:
                bad[f"{tc.get('classname')}::{tc.get('name')}"] = (kind, (el.get('message') or '')[:150].replace('\n', ' '))
    return {k: s.get(k) for k in ('tests','failures','errors','skipped','time')}, bad
for p in ('full_r2.xml','full_cur.xml','intent_r2.xml','intent_cur.xml'):
    print(p, load(p)[0])
_, a = load('full_r2.xml'); _, b = load('full_cur.xml')
print("\n== fail only in CURRENT (candidate R3+ regressions):")
for k in sorted(set(b) - set(a)): print(" ", k, "|", b[k][1])
print("\n== fail only in R2-only:")
for k in sorted(set(a) - set(b)): print(" ", k, "|", a[k][1])
print("\n== fail in both:", len(set(a) & set(b)))
for k in sorted(set(a) & set(b)): print(" ", k, "|", a[k][1][:110])
