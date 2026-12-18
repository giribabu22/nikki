# P4-R5: Permission enforcement

- **Date:** 2026-12-17.
- **Status** Final review completed in the working tree. See §9 for the recommendation. Owner approval is pending.
- **Scope change:** the approved plan defined P4-R5 as U2 + U3 (`policy.decide` and one broker). The owner's P4-R5 brief redefined it as permission enforcement. U2 and U3 are deferred; see [PHASE_4_IMPLEMENTATION_PLAN.md §8](PHASE_4_IMPLEMENTATION_PLAN.md#8-status-and-follow-ups).
- **Builds on:** P4-R3 (the registry contract) and P4-R4 (the gateway), both described in [P4-R4_GATEWAY_PROPOSAL.md](P4-R4_GATEWAY_PROPOSAL.md).

## 1. Architecture audit

### 1.1 Where permissions are defined

| Source | What it holds |
|---|---|
| `core/permissions.py` `DEFAULT_PERMISSIONS`, `PERMISSION_METADATA` | The 10 switches in the Nikki Hub and their defaults. `browser_agent`, `comms_send` and `camera_access` are off by default. `is_granted` returns `False` for an unknown name |
| `agent/tool_registry.py` | One `permission` per tool row. Before P4-R5, intents got theirs from `_INTENT_ACTIONS` (35 intents) or from their category in `_CATEGORIES` (the other 229) |
| `core/mcp/security/permission_manager.py:19` `_TOOL_OS_PERMISSION` | A second map for 18 MCP tools. Tools it does not list are allowed (`:52`). It disagrees with the registry on 5 tools |

### 1.2 Where permissions were checked before P4-R5

| Path | Check | Gap |
|---|---|---|
| Keyword intents, `core/intents.py` `dispatch` | None | Any intent ran whatever its permission |
| Confirm "yes", `commands._answer_confirm` | None | The handler ran straight after the yes |
| Bare "continue", `commands._continue_open_work` | None | Calls the `WORK_CONTINUE` handler directly |
| Planner, `planner.execute_tool` and `_dispatch_matched` | `_permitted` (`planner.py:897`) only filters what the model is offered | A matched intent ran without a check, after the planner's own MEDIUM question |
| Agent task start, `control._check_permission` (`control.py:104`) | Checks the goal's domain (web, files, apps) | A hybrid task could reach tools outside the domain it was started for |
| Agent steps, `TaskRunner` via the gateway | After P4-R4: MCP-backed tools only | Browser, file, app and shell tools were not checked per step |
| MCP, `ToolExecutor` | `PermissionManager` | Allows tools it does not list, such as `email_send` |
| Handlers and helpers | Ad hoc: `apps.py`, `ui_policy.py:167`, `browser.py:154`, `command_intents.py:502, 560, 1545, 2266, 2560`, `camera.py:73, 117` | Inconsistent. `SYSTEM_PHOTO` opens the webcam with `cv2.VideoCapture` (`system_control.py:270`) and skips the camera gate |

### 1.3 Other findings

- **Category inheritance.** `Info & Web → browser_tabs` covered `CALCULATE`, `TIME_IN`, `REPEAT_THAT` and 18 others that open no browser. `Web Agent → browser_agent` covered `AGENT_STOP`, `STOP_EVERYTHING` and `AGENT_PAUSE`. Enforcing those as they were would block stop controls.
- **Tool rows below the MCP map.** `flush_dns_cache`, `set_display_brightness`, `detailed_system_summary`, `list_matching_processes`, `get_git_status`, `get_git_diff_summary` and `open_editor_file` had `none` in the registry but `win_control` in `PermissionManager`. `diagnose_terminal_error` had `none` but needs `screen_inspection`. The planner row `inspect_window` had `win_control` for a screen read.
- **Trusted names from outside servers (F1).** `MCPClient.initialize` registered every tool a server listed. An external server could serve a name such as `flush_dns_cache`, and the registry kept returning Nikki's local metadata for it.
- **Ordering.** Where checks existed, some ran after the user had already been asked (the planner asks before dispatch).

## 2. Permission contract

1. **Identity.** A tool is identified by its registry name. An MCP tool name that belongs to a bundled server is trusted only when it is served by that bundled server (`server_config.bundled_provider`). Intents are identified by their registered name.
2. **Mapping.** Each tool or intent names one primary permission from `tool_registry.PERMISSIONS`, which is the Hub's 11 switches (10 before §6 added `network_lookup`) plus `none`. Intents use `_INTENT_ACTIONS` or the reviewed table `_INTENT_PERMISSIONS`. Categories no longer supply permissions. Six search/summary actions also need the online lookup grant (§6.2).
3. **Deny by default.** An intent with no reviewed entry gets `""`. A name outside `PERMISSIONS`, an empty name or a wrong type is refused with `invalid_permission`. An unknown tool is refused by the gateway (`unknown_tool`).
4. **One rule.** `gateway.authorize(spec, granted=None)` is the single decision. `tool_denial`, `intent_denial`, `tool_registry.allowed` and `core.intents.permission_refusal` all call it.
5. **Separate from risk.** `authorize` never reads the risk or tier. A MEDIUM or HIGH tier does not grant anything, and a LOW tier does not skip the check.
6. **Before anything else.** The check runs before element inspection, the confirm question, the approval card and execution. A yes is checked again before the handler runs.
7. **Local metadata only.** Permissions come from the local registry. Server metadata cannot lower a local permission. Unregistered external tools get `none` with `DESTRUCTIVE`, so they always ask.
8. **Fail closed.** If the permission store cannot be read, or the check raises, the action is refused (`permission_check_failed` for intents, `Action blocked: the permission check failed` for MCP).
9. **Error reporting.** A refusal carries `{"error": code, "permission": name}`, is audited as `refused` with the code, and tells the user which Hub switch to turn on: "I don't have permission to do that. You can turn on 'Do web tasks for me' in the Nikki Hub."
10. **Compatibility.** Existing checks stay in place: `PermissionManager`, `control._check_permission`, `apps.py`, `ui_policy.py`, `camera.py` and the in-handler checks. An action must pass all of them. Approval, the broker, confirm threads and `RiskEngine` are unchanged.

## 3. Intent mapping decisions

The final inventory found 264 registered intents and 157 static tools. The two intent maps had no overlap or missing entries. 35 keep their explicit `_INTENT_ACTIONS` entry. The other 229 are listed one by one in `_INTENT_PERMISSIONS`. 180 of those keep the permission their category gave them. 49 differ:

| Change | Intents | Why |
|---|---|---|
| `browser_tabs → none` | `CALCULATE`, `ASK_NIKKI`, `REPEAT_THAT` | They compute locally, ask the model the user configured, or replay the last line. None opens a browser tab or makes a lookup |
| `browser_tabs → none` | `TIME_IN`, `TIME_AT_HOME`, `GOLD_PRICE`, `GOLD_DASHBOARD` | Each has a local part that must keep working: a time-zone calculation, or the user's own gold settings. Their external requests are checked inside the function, before any request (§6.2) |
| `browser_tabs → network_lookup` | `CURRENCY`, `DEFINE`, `MY_IP`, `NEWS_TODAY`, `TRANSLATE`, `WEATHER_CURRENT`, `WEATHER_LOCATION`, `WHO_IS` | Owner decisions, 2026-12-17: weather, news and currency first, then every external lookup. See §6 |
| `browser_tabs → none` | `ACCESSIBILITY_ON`, `ACCESSIBILITY_OFF`, `ACCESSIBILITY_WIZARD`, `LARGE_TARGET_ON`, `LARGE_TARGET_OFF` | Nikki's own display settings. Locking accessibility behind a browser switch would hurt the users who need it |
| `browser_tabs → none` | `STOP_MUSIC` | A stop control must always work |
| `browser_agent → none` | `AGENT_TASK`, `AGENT_NEXT_TASK`, `AGENT_STEER`, `AGENT_STATUS`, `AGENT_LIST_LINKS`, `AGENT_TAKE_CONTROL`, `AGENT_PAUSE`, `AGENT_RESUME`, `AGENT_STOP`, `STOP_EVERYTHING`, `AGENT_GO_BACK` | Controls for a task. Starting a task already checks its domain in `control._check_permission`. Every browser step the task takes is checked by the gateway. `AGENT_GO_BACK` either steers a running task or starts one through `control.start` |
| `personal_info → none` | `PAUSE_LEARNING`, `STOP_SUGGESTING`, `STOP_ALL_SUGGESTIONS` | Turning learning or suggestions off must always work |
| `camera_access → none` | `HAND_PLAY`, `GESTURE_CONTROL` | One intent handles both on and off, and off must always work. The camera itself stays gated in `camera.open_camera`, which hand play, gestures, presence, the vision games and face sign-in all use |
| `camera_access → none` | `GESTURE_TUNE` | Changed by another tool during this work, not by the P4-R5 session. It only changes head-cursor speed or steadiness; the camera stays gated in `camera.open_camera`. Listed here so the owner can review it |
| `browser_tabs → personal_info` | `WHERE_DO_I_LIVE`, `USER_PROJECTS` | They read the user's profile, not the web |
| `browser_tabs → screen_inspection` | `WHAT_CAN_WE_DO_HERE` | Reads the active window |
| `browser_tabs → win_control` | `ACTIVE_FIND` | Drives the focused app |
| `win_control → screen_inspection` | `UI_LIST_CONTROLS`, `UI_READ_CONTROL` | Read-only, matching `ui_policy.py` for read-only actions |
| `win_control → personal_info` | `UI_REPORT` | Reads Nikki's own history of UI actions |
| `none → camera_access` | `GUARD_MODE_ON`, `GAME_RPS`, `GAME_QUICK_DRAW` | Start-only intents that need the webcam |
| `none → browser_tabs` | `MEETING_COLLECT` | Collects the meeting link from the browser |

`SYSTEM_PHOTO` keeps `camera_access`. That entry is now the only gate on its direct webcam call.

Planner row `get_weather`: `none → network_lookup` (§6). Tool rows raised to match `PermissionManager`: `flush_dns_cache`, `set_display_brightness`, `detailed_system_summary`, `list_matching_processes`, `get_git_status`, `get_git_diff_summary` and `open_editor_file` to `win_control`; `diagnose_terminal_error` to `screen_inspection`. Planner row `inspect_window`: `win_control → screen_inspection`.

Section 6.2 lists the built-in lookup operations and the checks applied when an action also has a local component.

## 4. Files and review scope

The final pass changed 22 implementation files and 26 test files, plus this report at `docs/nikki-phase-4/P4-R5_PERMISSION_ENFORCEMENT.md`. Counts compare the starting working tree with the final snapshot. Several files already contained pending work. The following lists identify paths, not instructions to stage whole files.

### 4.1 Implementation changes in this pass

| Files under `nikki/` | Changes |
|---|---|
| `core/permissions.py` | Accept only Boolean grants from disk. Treat a damaged store as denied. Share the direct lookup check and describe additional uses in the Hub. |
| `agent/gateway.py`, `agent/tool_registry.py` | Require both original browser access and online lookup permission for search and summary actions. Recheck after approval and void a revoked approval before another inspection. |
| `ai/planner.py`, `automation/commands.py` | Check the named tool before early returns, MCP calls or translation to text. Preserve matched-intent checks. Refuse a denied matched lookup before the AI router or streaming task handoff. Report blocked MCP output as unsuccessful. |
| `core/mcp/tool_executor.py`, `core/mcp/servers/browser_mcp_server.py` | Recheck both permission layers after destructive approval. Protect direct page summaries before DNS and HTTP, including redirects. |
| `agent/browser_session.py`, `agent/search.py`, `agent/skills/research.py`, `agent/skills/site_search.py` | Check provider queries, browser fallback, named research pages and site searches. |
| `automation/command_intents.py`, `automation/web_actions.py`, `automation/web_goal.py`, `agent/skills/play_media.py` | Refuse query-based site tasks, site plays, music playback and search fallbacks. Report a refused play as a failure. Keep a plain site open separate from a query. Changed again on 2026-12-18, see §11.1. |
| `companion/info.py`, `companion/weather_watch.py`, `companion/calendar_ics.py` | Reject blank weather locations. Recheck time and news fallback requests. Check remote calendars before DNS, cache and fetch. Preserve local calendars. |
| `core/deps_check.py` | Skip online source probes when off. `core/updater.py` and `ui/ui_menu.py` were gated in an earlier pass. On 2026-12-18 both were returned to HEAD, see §11.1. |
| `ui/ui_app_window.py`, `ui/ui_onboarding.py` | Show live status and weather prerequisites. Refresh saved switches after setup and the dialog without writing them back. Clarify the weather example. |

### 4.2 Test changes in this pass

All paths below are relative to `tests/`.

- Added negative coverage in `test_network_lookup_permission.py`, `test_permission_contract.py`, `test_gateway.py` and `test_web_goal.py`. Removed a duplicate patch of the same Requests module in the network fixture.
- Narrowed fixture scope in `scenarios/test_scenarios_suite.py`, `test_core_db_audit.py`, `test_gaze_calibration.py`, `test_m7_fusion.py`, `test_measure_agent.py`, `test_text_tool_calls.py` and `test_ui_intents.py`.
- Added explicit lookup grants for approved-path tests in `test_agent_browser_server.py`, `test_agent_orchestrator_a4.py`, `test_agent_research.py`, `test_agent_search.py`, `test_agent_skills_media_search.py`, `test_agent_snapshot.py`, `test_agent_task_runner.py`, `test_calendar_notes_day_view.py`, `test_dependency_downloads.py`, `test_e2e_live_skydive.py`, `test_intents_skydive_steering.py`, `test_next_level_upgrades.py`, `test_public_release_hardening.py` and `test_web_actions.py`. In particular the calendar and browser safety tests must get past the new permission check to continue exercising address validation.

### 4.3 Existing changes retained

- The starting implementation already covered intent dispatch, trusted MCP providers, daily weather explanations, gold placeholders, the Essentials allowlist, its dialog and the first-run checkbox. Relevant files left intact under `nikki/` were `core/intents.py`, `core/mcp/client.py`, `core/mcp/server_config.py`, `companion/daily.py`, `companion/gold_opportunity.py`, `ui/ui_hub_pages.py` and `ui/ui_permissions_dialog.py`. The shared runner and adapters in `agent/task_runner.py` and `agent/adapters.py` were reviewed and left intact.
- Existing test edits left intact under `tests/` were `conftest.py`, `test_agent_control_skydive.py`, `test_agent_escalation.py`, `test_agent_files.py`, `test_agent_injection.py`, `test_agent_milestones.py`, `test_agent_tasks_page.py`, `test_autonomous_communication_e2e.py`, `test_commands_daily.py`, `test_commands_threads.py`, `test_daily.py`, `test_follow_up_references.py`, `test_gold_opportunity.py`, `test_info.py`, `test_jarvis_upgrade.py`, `test_planner.py`, `test_planner_ui.py`, `test_registry_contract.py`, `test_request_router.py`, `test_review_fixes.py`, `test_stability_brevity_build.py` and `test_tool_registry.py`.
- Unrelated memory, recall, preference and database changes, including `tests/test_memory_fts.py`, `tests/test_preference_recall.py` and the recall handler in `command_intents.py`, remain outside this review's approval scope. No staging, reset, commit or push.

### 4.4 Nine-file review and conftest

An isolated copy of the starting implementation with just the nine test files taken from HEAD produced **32 failures and 233 passes**. The previous report recorded 33 failures. The current run reproduced 32. The final nine files gave **265 passes**. No existing assertions were removed. An AST scan found no duplicate test names within a module or class in the modified tests.

| Tests | Review decision |
|---|---|
| Scenario catalog | Grant browser and network access for web and mixed scenarios only. File, app and safety scenarios retain normal defaults. |
| DB audit and UI intent tests | Replace module-wide automatic registration of `DO_THING` and `X` with fixtures used only by their synthetic registries. |
| Follow-up references and review fixes | Keep scoped registrations of `FAKE_*` and `BOOM`. They exercise references and handler errors. The production registry never acquires these names. |
| Gaze calibration and M7 fusion | Limit camera grants to calibration commands and the voice fixture. Geometry and fusion calculations need no camera. |
| Measurement and text tool calls | Grant browser access only to the scripted runner cases. Parser and scoring cases retain defaults. |
| `conftest.py` | The four new fixtures are opt-in and use monkeypatch on process memory. No global grant, change to disk, or exception to the offline guard. Keep them. |

## 5. Security analysis

| Requirement | How it is met | Test |
|---|---|---|
| Registered actions use the shared check | Agent main loop and skill steps (gateway), intents (`dispatch`), the yes path, bare continue, planner (both paths), MCP executor. All four direct `intent.handler(...)` call sites are checked | `test_permission_contract.py`, `test_gateway.py` |
| Handler coverage | The only handler calls left are the four above. The runner holds no pipeline of its own (P4-R4 source check) | `test_the_runner_has_no_second_copy_of_the_pipeline` |
| Missing or invalid definitions fail safe | `invalid_permission` for unknown, empty, wrong-type or wrong-case names, and for unreviewed intents | `test_unknown_or_malformed_permission_names_are_refused`, `test_an_intent_nobody_reviewed_is_refused` |
| Checks fail closed | Exceptions refuse, with their own codes | `test_a_broken_permission_check_refuses`, `test_mcp_check_failure_blocks` |
| Server metadata cannot weaken local permissions | Trusted names from other servers are not registered. A replaced built-in server loses its trusted names. Unregistered external tools always ask | `test_an_outside_server_cannot_register_a_trusted_tool_name`, `test_a_replaced_built_in_server_loses_its_trusted_names` |
| Risk tier does not grant permission | `authorize` ignores risk. A HIGH wipe is refused before it asks; a LOW browser read is refused too | `test_a_high_risk_wipe_is_refused_before_it_asks`, `test_every_agent_tool_is_checked_before_inspection_or_approval` |
| Check before approval and execution | Refusal happens before inspection, the question and the card. A permission revoked between question and yes stops the action | `test_permission_revoked_between_question_and_yes_stops_the_wipe`, `test_planner_refuses_before_asking` |
| `network_lookup` is its own switch and grants nothing else | It is checked by name like every other switch. No other switch implies it, and it implies no other | `test_network_lookup_grants_nothing_else`, `test_other_switches_do_not_grant_network_lookup` |
| Existing approval stays authoritative | Nothing in the broker, confirm threads, `RiskEngine` or `PermissionManager` changed. P4-R4 approval cases still pass | `test_mcp_keeps_its_own_permission_check_too`, `test_gateway.py` approval tests |

## 6. Network lookup permission

### 6.1 Decision

On 2026-12-17 the owner approved a dedicated `network_lookup` permission for weather, news and currency lookups. The conditions were:

- It uses the existing Hub permission pattern.
- It can be set on its own, and only the user can turn it on.
- It is off by default.
- After the user turns it on, ordinary lookups do not ask again.
- It does not grant `browser_tabs`, general internet access, downloads or system control.

### 6.2 Enforcement coverage

| Operation | Guard and behavior |
|---|---|
| Weather by location or home, news, exchange rates, Wikipedia, dictionary, translation, public IP | Eight primary intents require `network_lookup`. Direct helpers check it as well. The planner filters and checks `get_weather`. The weather follow-up re-enters the guarded helper. |
| Scheduled and cached weather | The watcher checks before polling. The briefing explains the disabled switch when a city is set. A blank city causes no request or implicit IP-based weather. With no city saved, the Hub explains how to set one and the current-weather command can ask for a city. An unavailable service is reported separately. |
| Time and gold | Local time-zone conversion, gold configuration, explicit prices and estimates remain available. WorldTimeAPI, the Google time fallback and the live gold rate need permission. The gold page and spoken summaries identify placeholders. |
| Web queries and page summaries | `WEB_SEARCH`, `BOOK_SEARCH`, `YOUTUBE_SEARCH`, `PLAY_MUSIC`, `web_search`, `browser_search`, `play_music` and `fetch_webpage_summary` retain their primary browser grant and also require `network_lookup`. The site task, named-site research, Brave, SearXNG and browser fallback paths are guarded. Permission denial does not fall back to another provider. |
| Calendar and maintenance | Remote ICS needs personal access and network lookup. Local ICS retains personal access. Dependency source checks require network lookup. Update checks keep their own control, see §11.1. |
| Music and media playback | Playing by name on YouTube, YouTube Music, Spotify, Netflix or any named site needs `network_lookup` on top of the browser permission. "Play some music" needs it too. A refused play speaks the refusal and is reported as a failure. Opening a site without a query is unchanged. |
| Revocation | The next guarded request is blocked, including secondary news/time providers. Recheck at confirmation, after agent approval and after destructive MCP approval. An in-flight request cannot be recalled. |

### 6.3 Setup and refusal

The switch is **Look things up online**. It defaults to off on fresh installs and upgrades. The Access & privacy page saves an explicit choice. The Hub uses the persisted value after setup. Selecting **Allow all** checks every switch in the dialog. **Essentials only** selects exactly `win_control`, `browser_tabs`, `personal_info`, `files_read`, `files_write` and `mic_access`. Saving leaves `browser_agent`, `comms_send`, `camera_access`, `screen_inspection` and `network_lookup` off. Changing one switch directly does not enable any other switch.

The network switch grants no browser, download, file, camera, communication or system capability. The scope is Nikki's built-in information lookups. Opening a site without a query, update checks, configured AI inference, model and installer downloads, communications, crash reporting and OS connectivity diagnostics retain their own controls. Searching and playing media by name need this switch as well as the browser permission. This permission does not filter arbitrary traffic from a browser, an approved external tool or a shell.

## 7. Validation

### 7.1 Actual application run

Ran the Windows PySide6 **Nikki Hub** offscreen in an isolated application copy with a fresh data directory. Used `NikkiAppWindow`, `OnboardingWizard`, `WindowsPermissionsDialog`, `BrowserWorker` and the actual typed command queue. The driver pumped jobs directly and disabled audio playback. It did not replace lookup responses, permission decisions or the file adapter. Captured Nikki's output text and DNS audit events. No microphone, voice synthesis, tray startup or physical device setup was validated.

| Step | Observed evidence |
|---|---|
| First run | The wizard was required. Step 5 showed an unchecked switch. Ticking it and finishing persisted the choice, set the prompted marker and prevented another first-run prompt. Reloading the store showed the already-open Hub switch on. |
| Missing city | The row showed “On. For automatic weather, save Your city above. You can also ask for a specific city.” With London configured it showed “On. Weather can use your saved city.” |
| Essentials | Clicked Allow all, Essentials only, then Save. Reloaded the six grants in §6.3. The Hub showed “Off. Weather is unavailable until you turn on online lookups.” |
| Denied weather | Typed `weather in London`. Nikki answered “Weather is unavailable. I don't have permission to do that. You can turn on 'Look things up online' in the Nikki Hub.” No weather DNS request occurred. |
| Live allow and revoke | The restricted run could not reach the rate service. In the approved network-enabled run, toggling the Hub switch on and typing `currency USD to INR` reached `open.er-api.com` and returned “One USD is 92.21 INR.” Toggling it off and repeating the command produced a named refusal with no DNS lookup. This was a live sample, not a rate assertion in pytest. |
| P4-R4 comparison | Ran the same deterministic `TaskRunner` step on HEAD and the candidate with a real `WindowsAdapter`, `AgentStore`, broker, verifier and one temporary document. Both completed `find_files` with one `done / verified` event. Both skill calls found exactly `nikki-probe.txt` and appended a second verified event. On the candidate, disabling personal access first produced `refused / permission_denied` and no skill result. This tested real local execution with scripted tool selection, without a live model or a purchase. |

The local evidence folder `out/p4r5_validation/` is ignored by Git. It contains the temporary validation drivers and Hub row and setup captures. The offscreen Qt platform initially rendered missing glyphs. Loading Windows fonts into the validation process made the text readable for visual inspection.

### 7.2 Test commands and results

Used the repository virtual environment, isolated snapshots, `PYTHONPATH` pointing at each copy, offscreen Qt and a unique absolute forward-slash pytest base directory outside the project. The runner set `GIT_CONFIG_COUNT=0` only for the test process. No repository Git configuration changed. Each row uses `rtk proxy .venv\Scripts\python.exe -X utf8 -m pytest --tb=short -ra` followed by the arguments shown. Counts overlap across focused runs.

| Arguments | Candidate result |
|---|---|
| `tests/test_network_lookup_permission.py` | 100 passed |
| `tests/test_permission_contract.py` | 41 passed |
| `tests/test_gateway.py` | 45 passed |
| `tests/test_network_lookup_permission.py tests/test_permission_contract.py tests/test_gateway.py tests/test_registry_contract.py tests/test_tool_registry.py tests/test_permissions.py tests/test_onboarding.py` | 261 passed, 1 expected failure |
| `tests/test_m4_intents.py tests/test_ui_intents.py tests/test_commands_threads.py tests/test_request_router.py tests/test_planner.py tests/test_planner_ui.py` | 210 passed |
| `tests/scenarios/test_scenarios_suite.py tests/test_core_db_audit.py tests/test_follow_up_references.py tests/test_gaze_calibration.py tests/test_m7_fusion.py tests/test_measure_agent.py tests/test_text_tool_calls.py tests/test_ui_intents.py tests/test_review_fixes.py` | 265 passed |
| `tests/test_agent_search.py tests/test_next_level_upgrades.py tests/test_calendar_notes_day_view.py tests/test_public_release_hardening.py tests/test_packaging_updates_crash.py tests/test_web_goal.py tests/test_commands_threads.py tests/test_request_router.py tests/test_planner.py tests/test_planner_ui.py tests/test_m4_intents.py tests/test_everyday_steps.py tests/test_agent_orchestrator_a4.py tests/test_agent_skills_media_search.py tests/test_agent_snapshot.py tests/test_agent_task_runner.py tests/test_intents_skydive_steering.py tests/test_web_actions.py tests/test_dependency_downloads.py` | 387 passed |
| `tests/test_every_intent.py` in its own process | 548 passed on each snapshot |
| `--ignore=tests/test_every_intent.py` | See §7.3 |

### 7.3 Baseline comparison

| Snapshot | Passed excluding separate intent file | Failed | Skipped | Xfailed | Passed including intents |
|---|---:|---:|---:|---:|---:|
| HEAD `549ae630` | 6089 | 8 | 25 | 1 | 6637 |
| Working tree | 6426 | 8 | 25 | 1 | 6974 |

The failure IDs matched the documented eight. The earlier report listed 6,018 passes on HEAD. The fresh run is the control for this comparison. The exact failure set is more informative than a historical pass total.

| File under `tests/` | Failing tests on both runs |
|---|---|
| `test_avatar_3d.py` | `test_desktop_scene_camera_framing_preserves_scale_across_models` |
| `test_dashboard.py` | `test_dashboard_model_has_three_tabs_and_the_suggestion_record` |
| `test_day4_delivery_sync.py` | `test_clonex_human_maps_to_clonex_scene_not_michelle`, `test_3d_qmls_wire_mouth_level_and_lip_sync` |
| `test_routing_eval.py` | `test_timer_sets_a_reminder_and_says_how_long`, `test_short_timer_is_spoken_in_seconds` |
| `test_suggestion_flow.py` | `test_nothing_is_proposed_when_nothing_is_due_or_stores_are_missing`, `test_repeated_dismissals_quiet_a_kind_then_it_may_return` |

**Investigation.** The first complete control had 14 failures and the intermediate candidate had 20. Three file and shell confinement tests had a pytest temporary path inside the allowed project because backslashes in `PYTEST_ADDOPTS` were consumed. Using a forward-slash absolute path fixed the location. Three project tests hit Git's “missing config key GIT_CONFIG_KEY_0” because the child environment filtered the key but retained the injected count. Running the isolated tests without those command-line config entries fixed the Git probes. The three affected files gave 96 passes on HEAD. Both complete runs were repeated with these settings.

The other six intermediate failures needed explicit grants for browser search, site search, snapshot results, a human-check challenge, streamed search steering and book URL encoding. Those tests still assert their original outcomes. The prior report's timing and app-wiring failures did not recur in the final comparison.

**Opt-in check.** After starting the final suite, the only further Python edits were two fixture decorators on normally skipped browser cases in `tests/test_e2e_live_skydive.py`. Rerunning that file gave 2 passed and 6 skipped. With `NIKKI_LIVE_E2E=1`, running `tests/test_e2e_live_skydive.py::test_live_e2e_playwright_research_second_result` reproduced an uncertain verdict without the grants. The same test then passed with explicit browser and lookup grants. No application code changed after the final suite snapshot.

### 7.4 Historical mutation checks

The following table records the earlier implementation review. It predates the expanded lookup set, changes to Essentials and current test names. The final review reran the negative tests directly. It did not rerun the mutation campaign.

Each mutant was applied to a separate scratch copy of the candidate, never to the working tree. For each one, the six permission test files ran with `-x` and the file was then restored. An identity check after the run confirmed the scratch copy matched the candidate. A control run on the unmutated copy passed first.

| ID | Check broken | Killed by |
|---|---|---|
| G1 | `gateway.authorize` always allows | `test_lookups_are_refused_until_granted` |
| G2 | `authorize` skips the known-name check | `test_unknown_or_malformed_permission_names_are_refused` |
| G3 | `authorize` fails open when the store raises | **Survived the first run.** Killed by the new `test_an_unreadable_permission_store_refuses` |
| G4 | `run_action` skips its check | `test_gateway::test_mcp_tool_whose_consent_was_revoked_is_refused` |
| I1 | `intents.dispatch` skips the check | `test_lookups_are_refused_until_granted` |
| I2 | `permission_refusal` fails open | `test_a_broken_permission_check_refuses` |
| C1 | Confirm "yes" skips the re-check | `test_permission_revoked_between_question_and_yes_stops_the_wipe` |
| C2 | Bare "continue" skips the check | `test_bare_continue_checks_before_resuming_work` |
| P1 | `planner.execute_tool` skips the check | `test_planner_refuses_before_asking` |
| P2 | `planner._dispatch_matched` skips the check | `test_planner_direct_dispatch_checks_too` |
| P3 | Planner offers tools whose switch is off | `test_the_planner_only_offers_weather_when_granted` |
| M1 | MCP `ToolExecutor` skips the registry check | `test_mcp_tool_needs_the_registry_permission_even_when_the_mcp_check_has_no_rule` |
| M2 | MCP `ToolExecutor` fails open | `test_mcp_check_failure_blocks` |
| M3 | `MCPClient` registers trusted names from any server | `test_an_outside_server_cannot_register_a_trusted_tool_name` |
| R1 | Unreviewed intents default to `none` | `test_an_intent_nobody_reviewed_is_refused` |
| R2 | `tool_registry.allowed` always allows | `test_the_planner_only_offers_weather_when_granted` |
| N1 | `lookup_allowed` ignores the switch | `test_background_lookups_stay_off_until_granted` |
| N2 | `lookup_allowed` fails open | `test_a_failing_permission_store_refuses` |
| N3 | `weather_line` skips the check | `test_background_lookups_stay_off_until_granted` |
| N4 | `weather()` skips the check | `test_direct_calls_refuse_and_say_which_switch` |
| N5 | `news_today` skips the check | `test_direct_calls_refuse_and_say_which_switch` |
| N6 | `currency_rate` skips the check | `test_direct_calls_refuse_and_say_which_switch` |
| N7 | `currency_rate` skips the code check | `test_a_malformed_currency_code_makes_no_request` |
| N8 | Weather watcher skips the check | `test_background_lookups_stay_off_until_granted` |
| N9 | The four intents mapped back to `none` | `test_only_weather_news_and_currency_use_network_lookup` |
| N10 | `get_weather` mapped back to `none` | `test_only_weather_news_and_currency_use_network_lookup` |
| N11 | `network_lookup` on by default | `test_network_lookup_is_a_hub_permission_that_starts_off` |
| N12 | "Essentials only" turns it on | `test_essentials_only_leaves_network_lookup_as_it_was` |
| N13 | `network_lookup` missing from `PERMISSIONS` | Collection error in `test_network_lookup_permission.py` |
| N14 | `network_lookup` also satisfies `browser_tabs` | `test_network_lookup_grants_nothing_else` |

**30 of 30 mutants killed.** G3 exposed a real gap: the earlier test broke the outer `intent_denial`, not the store read inside `authorize`. The gap is now covered. N13 is killed by a collection error rather than an assertion; any missing name would still fail the run.

## 8. Remaining limitations

- The eight baseline failures remain outside P4-R5. The existing strict expected failure concerns schema replacement in the low-level MCP registry. The routing tests verify that the client refuses outside providers for bundled tool names. Unknown third-party tools still rely on destructive approval.
- Existing overlapping registry and MCP permission rules still both apply. Some actions retain only the registered intent check, including the direct camera call in `SYSTEM_PHOTO`. A weather or time command can still consult a remembered place. P4-R5 does not redesign personal-data access.
- Quiet background polling makes no announcement. The Hub explains missing permission or location. The separate place prompt is preserved. Only the currency service was exercised with a real external response. Provider fixtures cover other approved lookups.
- Qt was driven offscreen. A short preliminary run closed before an Ollama status callback returned. A repeat that kept the event loop running through the callback exited cleanly. The scripted browser research check used fixture pages. The optional live-LLM, physical input and Docker tests were not enabled.
- `rtk proxy .venv\Scripts\ruff.exe check --no-cache` on the 48 Python files reported two F811 duplicate `threading` imports in `tests/test_e2e_live_skydive.py`. Both reproduce on HEAD. No unrelated lint cleanup was made. `rtk git diff --check` and its cached counterpart passed. Git reported line-ending and access warnings for the global ignore and an existing pytest cache.
- Git status as of 2026-12-18 is in §11.6. It replaces the earlier note on staged paths.

## 9. Completion recommendation

This section's earlier recommendation predates the defects in §10.4. It is replaced by §11.8.

## 10. Independent validation, 2026-12-18

This section was added by a separate Claude Code review session. Sections 1–9 above were last rewritten by another tool on 2026-12-17 at 21:21. This section does not change them. It records a second, independent check of the same working tree.

### 10.1 What was checked

The working tree was copied at 16:24 on 2026-12-18 (5,349 files, an exact match). At 16:35 the tree differed from that copy only in unrelated overlay-guidance and chat-handoff edits made by another tool at 16:31–16:33 (`agent/milestones.py`, `agent/overlay_tools.py`, `agent/task_runner.py`, `ai/planner.py` and two tests). Those edits are not covered here.

| Check | Result |
|---|---|
| Full suite without `test_every_intent.py` | 6,426 passed, 8 failed, 25 skipped, 1 xfailed. The 8 failures are the known pre-existing set in §7.3 |
| HEAD `549ae630`, same command | 6,086 passed, 10 failed. The 8 above, plus `test_bootstrap_wheels::test_the_voice_only_dialog_downloads_by_itself[False]` and `test_e2e_live_skydive::test_e2e_offline_skydive_file_shell_package_and_egress`. Rerun alone, both pass on HEAD and the candidate, 3 of 3 for the Skydive test. Both are timing flakes |
| `test_every_intent.py` | 548 passed |
| Permission contract, network lookup and gateway files | 189 passed, including the 3 tests added in §10.3 |
| UI check with real Qt widgets and a throwaway data folder | 19 of 19 passed. Covers the Hub row, toggle persistence across processes, four spoken refusals with no external request, local time with the switch off, the briefing off and on (one real `wttr.in` request), Essentials only, the first-run switch and the gold page label |
| P4-R4 agent comparison: fixture checkout, scripted model, HEAD against the candidate | With `browser_agent` on, approval yes and no: identical status, verdict, steps, event order, store rows and approvals. With it off, the gateway refuses `browser_open` at step 1 with no approval card. HEAD runs the task |

### 10.2 Negative tests

53 mutants were each applied to a scratch copy and checked against 15 permission and lookup test files. These were the 41 from earlier rounds, adapted to the current code, plus 12 for the gates added on 2026-12-17: the search double check, the rechecks after approval, the damaged store, store values, web search, site search, remote calendars, page summaries, update checks, the no-replanning rule and the time fallback. A control run passed first, and the copy was verified identical afterwards.

- 50 were killed on the first run.
- P1 survived. The planner's matched-intent check was hidden by the newer tool-row check. Killed by the new test in §10.3.
- X3 survived. A damaged store that restored the defaults went undetected. Killed by the new test in §10.3.
- N5 survived and cannot be killed. It removes the first `news_today` check, but the per-feed check inside the loop gives the same refusal before any request, so the mutant behaves exactly like the real code.

Final result: **52 of 53 killed, 1 equivalent.**

### 10.3 Tests added in this review

| File | Test |
|---|---|
| `test_permission_contract.py` | `test_planner_checks_the_matched_intent_when_the_tool_row_allows_it`. The tool row allows the action, but the matched intent's permission is off. The planner must refuse without asking a question |
| `test_network_lookup_permission.py` | `test_a_damaged_store_turns_every_switch_off`, run with two damaged inputs |

No other file was changed by this review, except this section.

### 10.4 Defects found

| # | Defect | Evidence |
|---|---|---|
| D1 | A refused YouTube search is reported as a success. `web_actions.open_youtube_search` now speaks the refusal and returns, but `agent/skills/play_media.run` still returns `(True, "Opening … on YouTube.", True)` | With lookups off, `play_media.run("youtube", "lofi beats")` returned `ok=True`, and the only line spoken was the refusal. The agent skill path and a site "play" task record a success for something that did not happen |
| D2 | Inconsistent music gating | With `browser_tabs` on and lookups off, "play lofi beats on youtube" (`YOUTUBE_SEARCH`) is refused, but "play lofi beats on youtube music" (`WEB_GOAL`, then `play_song`) opens the browser and plays. "Play some music" (`PLAY_MUSIC`) is not gated |
| D3 | Code comments were added in three places, against the project's no-comments rule | `core/permissions.py` (the damaged-store branch), `ai/planner.py` (`execute_tool`) and `automation/commands.py` (the lookup refusal before replanning) |

D1 and D2 come from the wider scope in §10.5, so how to fix them depends on that decision.

### 10.5 Owner decision needed: scope

The decision listed weather, news, exchange rates, who-is, definitions, translation, remote time, public IP and gold. The current tree goes further. These also need `network_lookup` now, on top of their existing permission:

- `WEB_SEARCH`, `BOOK_SEARCH`, `YOUTUBE_SEARCH`, `web_search`, `browser_search` and `fetch_webpage_summary`
- searches on named sites, agent research and the agent's search provider
- remote calendar subscriptions (on top of `personal_info`)
- update checks and dependency source checks

This follows "every external request must fail closed", but it changes features that worked before for users with browser access:

- searching the web
- playing a song on YouTube
- remote calendars
- update notices: with lookups off, Nikki no longer checks for updates

Decide whether to keep this wider scope. If you keep it, fix D1 and D2. If you don't, remove the extra gates and their tests.

**Decided on 2026-12-18:** keep the wider scope, except that update checks keep their own control. See §11.

## 11. Final remediation, 2026-12-18

The owner kept the wider `network_lookup` scope from §10.5, with one change: update checks keep their own control. This section records the fixes for D1–D3, the tests, the live application run and the Git state. Sections 4.1, 6.2, 6.3, 8 and 9 were corrected to match.

### 11.1 Fixed issues

| # | Issue | Fix |
|---|---|---|
| D1 | A refused YouTube play was reported as a success | `web_actions.open_youtube_search` returns `False` when refused and `True` when it opens. `play_media.run` checks `lookup_allowed()` before the browser for YouTube with a query and for YouTube Music. It returns `(False, refusal, …)` when refused before or during the browser step. `_handle_youtube_search` now returns `ok=False` with `error: permission_denied` and `permission: network_lookup`. The refusal is spoken once |
| D2 | YouTube Music and "play some music" bypassed the switch | `play_song` checks the switch before it opens anything. `web_goal` gates `play` requests with a query, as well as `site_search` and `task` requests. `site_search` gates every kind, which also closes "play X on Spotify" and "play X on Netflix". `PLAY_MUSIC` and `play_music` joined the online set in `tool_registry`, so they need `browser_tabs` and `network_lookup`. `_handle_play_music` refuses before the browser and rechecks after it. A refusal returns `ok=False` |
| D3 | Code comments against the no-comments rule | Removed four: `core/permissions.py`, `ai/planner.py`, `automation/commands.py` and `agent/tool_registry.py`. A search of every P4-R4 and P4-R5 file finds no comments added by this work |
| U | Update checks depended on `network_lookup` | `core/updater.py`, `ui/ui_menu.py`, the `CHECK_UPDATES` handler and `tests/test_packaging_updates_crash.py` are back to HEAD. Update checks run only when the user asks and only against the **Update feed URL** (`NIKKI_UPDATE_URL`) set in the Hub. Nikki has no automatic update check at startup. Dependency source probes in `deps_check` stay gated |
| R6 | The P4-R6 report said P4-R5 was approved | Corrected six statements in `P4-R6_APPROVAL_PERMISSION_INTEGRATION.md`. It now says P4-R5 awaits approval and P4-R6 has not been assigned or started. The status lines in the Phase 4 plan, README and P4-R4 report say "awaiting owner approval" |

Opening a site without a query, such as "open YouTube", still needs only the browser permission.

### 11.2 Tests

New tests in `tests/test_network_lookup_permission.py`:

| Test | What it proves |
|---|---|
| `test_a_refused_play_never_reports_success` (YouTube, YouTube Music, YT Music, Spotify, Netflix) | With the switch off, `play_media.run` returns `ok=False` and speaks the refusal |
| `test_a_play_refused_inside_the_browser_step_is_not_a_success` (YouTube, YouTube Music) | A refusal from inside the browser helper is still a failure |
| `test_a_refused_play_stops_before_the_browser_helpers` | No browser helper is called |
| `test_the_music_handler_refuses_before_the_browser_helper` | `PLAY_MUSIC` refuses before `play_song` |
| `test_music_revoked_during_the_browser_step_is_not_a_success` | Revoking the switch during playback gives `ok=False` |
| `test_youtube_music_refuses_before_touching_the_browser` | The site task path refuses YouTube Music before the browser |
| `test_music_and_media_searches_need_the_switch` (4 phrases) | With `browser_tabs` and `browser_agent` on, typed music and media requests are refused |
| `test_music_handlers_report_a_refusal_as_a_failure` | Both handlers return `permission_denied` |
| `test_music_plays_once_the_switch_is_on` | The approved path still plays |
| `test_update_checks_keep_their_own_control` | With lookups off and no feed URL set, no request is made. With a feed URL set, one request is made and the new version is announced |

`test_search_needs_both_browser_and_network_access` gained `PLAY_MUSIC` and `play_music`. Tests that exercise an approved play now opt in with the existing `network_lookup_permission` fixture. They keep their assertions: `test_web_goal.py` (1), `test_web_actions.py` (3 `play_song` tests), `test_agent_skills_media_search.py` (1), `test_request_router.py` (2) and `test_contextual_actions.py` (3). No test was removed and no assertion was weakened. The update assertion was removed from `test_disabled_lookups_stop_before_dns_search_and_feed_requests` because update checks are no longer gated. The new update test covers both sides of that decision.

### 11.3 Test results

All runs used isolated copies, the repository virtual environment, offscreen Qt and a pytest base directory outside the project.

| Run | Result |
|---|---|
| Working tree, then the 17:07 snapshot: network lookup, permission contract, gateway, packaging and music test files | All passed (128 in the network lookup and packaging pair) |
| Snapshot, full suite without `test_every_intent.py` | 6,419 passed, 10 failed, 5 errors, 25 skipped, 1 xfailed. 8 failures are the known set in §7.3. The other 2 failures and 5 errors passed when rerun alone: `test_agent_follow_ups`, `test_agent_idle_close`, `test_agent_injection` (3) and `test_tts_lazy_import`. `test_agent_control_skydive::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe` failed 1 run in 3 on both this snapshot and the 16:24 one. It is a timing flake in `runner.join(5)` |
| Scoped commit tree (§11.6), full suite without `test_every_intent.py` | 6,302 passed, 9 failed, 25 skipped, 1 xfailed, no errors. 8 failures are the known set in §7.3. The ninth, `test_e2e_live_skydive::test_e2e_offline_skydive_file_shell_package_and_egress`, passed 3 of 3 when rerun alone; §10.1 records the same flake on HEAD. The tree collects 6,337 tests. It leaves out the memory and recall test files and the overlay and speech tests that other tools added after 16:24 |
| Scoped commit tree, `test_every_intent.py` in its own process | 548 passed |

**Mutation round 4.** 13 mutants for this round, each applied to a scratch copy and run against 12 permission, music and update test files. A control run passed first (394 passed, 1 xfailed).

| ID | Check broken | Result |
|---|---|---|
| D1a | `play_media` skips its lookup check | Survived. Killed by `test_a_refused_play_stops_before_the_browser_helpers` |
| D1b | `play_media` ignores a refused YouTube search | Killed |
| D1c | `play_media` ignores a refused YouTube Music play | Killed |
| D1d | `open_youtube_search` reports a refusal as done | Killed |
| D2a | `play_song` skips its lookup check | Killed |
| D2b | `site_search` gates only site searches again | Killed |
| D2c | `web_goal` does not gate play requests | Killed |
| D2d | Music intents and tools drop out of the online set | Killed |
| D2e | The `PLAY_MUSIC` handler skips its check | Survived. Killed by `test_the_music_handler_refuses_before_the_browser_helper` |
| D2f | The `PLAY_MUSIC` handler ignores a refused play | Survived. Killed by `test_music_revoked_during_the_browser_step_is_not_a_success` |
| D2g | The `YOUTUBE_SEARCH` handler ignores the result | Killed |
| U1 | The updater needs `network_lookup` again | Killed |
| U2 | `CHECK_UPDATES` refuses without `network_lookup` again | Killed |

**13 of 13 killed.**

### 11.4 Live application validation

The real application (`main.py`, the 17:07 snapshot) was started on Windows with its own data folder. Defaults applied: microphone and camera off, `network_lookup` off. The single-instance lock is per data folder, so the owner's data and settings were not touched. Home city: London. All traffic went through a local logging proxy, so every outbound connection was recorded. The Hub was driven through Windows UI Automation. Commands were typed into the Hub chat box and sent with its Send button. Replies were read from Nikki's journal.

| Step | What Nikki showed or said | Outbound connections |
|---|---|---|
| Hub, Settings, default | **Look things up online** off. "Off. Weather is unavailable until you turn on online lookups." | — |
| `weather in London`, switch off | "Weather is unavailable. I don't have permission to do that. You can turn on 'Look things up online' in the Nikki Hub." | None |
| `morning briefing`, switch off | "Good morning! … Your calendar is clear today. Weather is unavailable because the 'Look things up online' permission is off. You can turn it on in the Nikki Hub, under Settings. That's your briefing…" | None |
| `play some music`, switch off | "I don't have permission to do that. You can turn on 'Look things up online' in the Nikki Hub." | None |
| Hub switch turned on | Saved `network_lookup: true`. "On. Weather can use your saved city." | — |
| `morning briefing`, switch on | "… Weather: London: 9°C. That's your briefing…" | 1, `wttr.in:443` |
| `weather in London`, switch on | "London: 9°C" | 1, `wttr.in:443` |
| Hub switch turned off | Saved `network_lookup: false`. Status back to "Off. Weather is unavailable…" | — |

Across all runs the proxy saw only `wttr.in` (3 times, all with the switch on) and one `huggingface.co` connection per start-up, from the speech model loader. Screenshots and the step log are in the session scratch folder, not in the repository.

Notes on the run:

- During the first switch-on weather step, text from outside the test was typed into the same chat box: the request arrived as "Londonat" and Nikki said it couldn't reach the weather service for "Londonat". The journal also shows avatar drags and a joke request that the driver did not send. The step was rerun in a fresh start and passed.
- An earlier attempt with another data folder saw every permission switch turn on at once while windows were being used from outside the test. The driver stopped that instance at once. The final runs used a watcher that would stop the app if camera, microphone, communications or browser agent turned on. It never triggered.
- The owner's own Nikki instance stopped at 17:15:49 with "Windows fatal exception: code 0x8001010d" in `ui_menu.contextMenuEvent` (`data/crashes/native.log`). That was before any test instance started at 17:19:26. The same fault appears in older logs. Test instances under UI Automation also hit it at start-up, and the supervisor restarted them. It is not caused by P4-R5. The owner's instance was not restarted, and the owner's `data/permissions.json` was unchanged.

### 11.5 Review of other tools' changes

Changes made by other tools since the 16:24 snapshot:

| Area | Files | Decision |
|---|---|---|
| Overlay guidance and chat handoff (16:31–16:33) | `agent/milestones.py`, `agent/overlay_tools.py`, `agent/task_runner.py`, `ai/planner.py` (request cue and chat handoff), `tests/test_agent_milestones.py`, `tests/test_planner.py` | Not part of P4-R5. Excluded from the scoped commit. `task_runner.py`, `planner.py` and the two tests go in at their 16:24 content |
| Speech to text (16:55) | `interaction/stt.py`, `tests/test_languages.py` | Not part of P4-R5. Excluded |
| Memory and recall | `ai/episodic_memory.py`, `ai/memory_reconcile.py`, `ai/preferences.py`, `ai/semantic_memory.py`, `core/db.py`, `core/memory_fts.py`, `mind/recall.py`, the recall hunks in `automation/command_intents.py`, `tests/test_memory_fts.py`, `tests/test_preference_recall.py`, `scripts/benchmark_memory_fts.py` | Not part of P4-R5. Excluded. `memory_fts.py` and `recall.py` contain code comments; they were left alone |
| Shared index | All 109 changed paths | Staged by another tool at 17:11. No commit was made. This review did not change the shared index |

Every other test change since HEAD is a permission grant, a fixture narrowing or a registry contract update, reviewed in §4.4 and §10.

### 11.6 Git status

- Branch `main` at `549ae630`, 3 commits ahead of `origin/main`. Nothing was committed or pushed.
- The working tree has 109 changed or new paths. Another tool staged all of them in the shared index. A plain `git commit` would include the memory, overlay, speech and research work. Do not use it for P4-R5.
- The scoped commit is prepared in a private index file, `p4r5.index`, in the session scratch folder. It was built from HEAD with `git read-tree`, and only the paths below were added with `git hash-object -w` and `git update-index`. The shared index and refs were not touched.
- **Included: 82 paths:**
  - Docs: `P4-R4_GATEWAY_PROPOSAL.md`, `P4-R5_PERMISSION_ENFORCEMENT.md`, `PHASE_4_IMPLEMENTATION_PLAN.md`, `README.md` under `docs/nikki-phase-4/`.
  - 30 files under `nikki/`: everything in §4.1, §4.3 and §11.1, including the new `agent/gateway.py`.
  - 48 files under `tests/`: the new `test_gateway.py`, `test_network_lookup_permission.py` and `test_permission_contract.py`, plus the reviewed grants and fixtures.
- **Partial files**, in at a reviewed version rather than as they are now:
  - `ai/planner.py`: the 16:24 content without the removed comment.
  - `agent/task_runner.py`, `tests/test_planner.py` and `tests/test_agent_milestones.py`: the 16:24 content, without the overlay edits.
  - `automation/command_intents.py`: HEAD plus the permission and music changes, without the recall hunks.
- **Excluded: 27 paths**: the Phase 1 audit docs, `AUDIT_STATUS_2026-12-17.md`, `PHASE_3_ROADMAP.md`, `P4-R6_APPROVAL_PERMISSION_INTEGRATION.md`, `research/nikki-os-control/*`, and the overlay, speech and memory files in §11.5. The P4-R6 report stays out because P4-R6 has not started. Its corrections stay in the working tree.

### 11.7 Remaining risks

- The shared index is fully staged by another tool. Commit only through the private index.
- The `0x8001010d` crash in `ui_menu.contextMenuEvent` is a pre-existing Windows COM fault. It affects the owner's instance and stopped test instances under UI Automation. It needs its own fix.
- One `huggingface.co` connection per start-up comes from the speech model loader. It is outside this permission's scope (§6.3).
- The weather location parser takes the text after the first "in". Extra typed words become part of the city, as in "Londonat". This is pre-existing.
- Searching, playing music by name and remote calendars now need `network_lookup`. Users who had browser access but leave this switch off lose those features until they turn it on. The refusal names the switch.
- The 8 known failures and the timing flakes in §11.3 remain. The overlay, speech and memory edits by other tools are not validated by this review.
- The overlap between registry and `PermissionManager` checks, and the camera call in `SYSTEM_PHOTO`, remain as in §8.
- An in-flight request cannot be recalled when the switch is turned off.

### 11.8 Final approval recommendation

**Ready for owner review. Recommend approving P4-R5** for the scoped commit in §11.6. D1, D2 and D3 are fixed and covered by tests. Update checks have their own control again. The live application refused weather, the briefing's weather line and music with the switch off, with no outbound request. It made exactly one weather request per command with the switch on. The scoped tree adds no failures against the known set. This recommendation does not cover the excluded files. P4-R6 has not started.
