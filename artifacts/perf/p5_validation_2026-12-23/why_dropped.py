import os, sys, tempfile
os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-why-")
os.environ["NIKKI_EMBED_MODEL"] = "off"
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from nikki.core import config
assert Path(config.DATA_DIR).resolve() == Path(os.environ["NIKKI_DATA_DIR"]).resolve()
from nikki.ai import planner
cases = [("get me into excel","open_app"),("pull up file explorer","open_app"),("get powerpoint running","open_app"),
 ("tell me at 4 to join the client call","set_reminder"),("make sure i remember to pay rent on friday","set_reminder"),
 ("jot down that the wifi password is on the fridge","add_note"),("my laptop is so slow these days","system_status"),
 ("rename all screenshots on my desktop by date","run_task")]
for text, need in cases:
    os.environ["NIKKI_PLANNER_SHORTLIST"]="false"; full = planner.tool_definitions(text); del os.environ["NIKKI_PLANNER_SHORTLIST"]
    q = planner._shortlist_query_tokens(text)
    sc = {t["function"]["name"]: planner._shortlist_score_tool(q, t) for t in full}
    kept = [t["function"]["name"] for t in planner._shortlist_tools(text, full)]
    top = sorted(((v,k) for k,v in sc.items() if v>0), reverse=True)[:4]
    print(f"{text!r}: tokens={[w for w,_ in q]} full={len(full)} kept={len(kept)} need={need} score={sc.get(need,'absent')} top={top}")
