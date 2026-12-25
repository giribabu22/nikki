import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

CATS = [
    ("installation/deployment", r"p6r5|packaging|slim_build|stability_brevity_build|bootstrap_wheels|m8_setup|dependency_downloads|optional_extras|packs|supervisor|single_instance|main_startup|native_crash_log|public_release_hardening|linux_session|ollama_mac_linux|windows_only_list"),
    ("security/permissions", r"p6r2|permission|approval|gateway|r13a_security|injection|terminal_execute|agent_policy|agent_shell|agent_files|agent_window_guard|windows_privacy|ui_privacy|core_keystore|keystore|api_v1|api_skydive|reauth|guard\b|mcp_confirm|mcp_injection|mcp_registry|comms_server|office_server|network_lookup|intent_high_risk|kill_hotkey|stop_everything|redact|audit|egress|docker_services"),
    ("reliability/recovery", r"p6r3|save|core_db|agent_recovery|reminder_durability|tts_worker_resilience|local_brain_background|pipeline_hardening|m8_reliability|leftovers|app_log|debug_log|phase2_lifecycle|mcp_restart|mcp_tool_errors|mcp_idle|meeting_join_retry|interrupt_resume|work_state"),
    ("voice", r"stt|tts|voice|kokoro|wake_word|barge_in|speech|listening|hearing|light_voice|lip_sync|streaming_stt|audio|thinking_sound|question_listening|typed_cut_in|tap_interrupt"),
    ("automation/agent", r"agent_|ui_automation|desktop|window_|win32|app_launcher|system_control|everyday|web_|browser|nuace|driver_contract|skydive|ui_policy|screen_inspector|perception_capture|icon_targets|mouse|task_runner|file_goal|lazy_browser|default_browser|scenarios"),
    ("memory/persistence", r"memory|recall|semantic|episodic|beliefs|preference|threads|follow_up|history|digests|session_journal|relationship_memory|decision_memory|settings|reminder|notes|calendar|profile"),
    ("performance", r"p6r4|perf|startup|warmup|lazy|residency|execution_profile|latency|low_ram|resources|camera_performance|tts_performance|hub_lazy|mcp_lazy|router_shortlist|planner_shortlist|http_pool"),
    ("end-to-end", r"e2e|m1_session|m2_scenarios|m3_|turn_smoke|scenario|routine_simulations|day\d"),
]


def cat_of(classname):
    name = classname.split(".")[-1]
    for cat, pat in CATS:
        if re.search(pat, name):
            return cat
    return "other (UI/companion/conversation/etc.)"


root = ET.parse(sys.argv[1]).getroot()
agg = defaultdict(lambda: {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0})
fails = defaultdict(list)
for case in root.iter("testcase"):
    cat = cat_of(case.get("classname") or "")
    a = agg[cat]
    a["tests"] += 1
    status = "passed"
    for child in case:
        if child.tag == "failure":
            status = "failed"
        elif child.tag == "error":
            status = "errors"
        elif child.tag == "skipped":
            status = "skipped"
    a[status] += 1
    if status in ("failed", "errors"):
        fails[cat].append(f"{case.get('classname')}::{case.get('name')}")
print(f"| Category | Tests | Passed | Failed | Errors | Skipped |")
print("|---|---:|---:|---:|---:|---:|")
tot = defaultdict(int)
for cat in [c for c, _ in CATS] + ["other (UI/companion/conversation/etc.)"]:
    a = agg.get(cat)
    if not a:
        continue
    for k, v in a.items():
        tot[k] += v
    print(f"| {cat} | {a['tests']} | {a['passed']} | {a['failed']} | {a['errors']} | {a['skipped']} |")
print(f"| **Total** | **{tot['tests']}** | **{tot['passed']}** | **{tot['failed']}** | **{tot['errors']}** | **{tot['skipped']}** |")
for cat, items in fails.items():
    print(f"\n{cat}:")
    for i in items:
        print("  ", i)
