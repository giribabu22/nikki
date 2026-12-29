# Rust native / UI Help integration audit

## Scope and audit checkpoint (2026-12-29)

P6-R5 remains paused. No default switch, BUADive dependency, Rust engine rewrite,
commit, push, merge, or history modification is authorized by this work.
The working tree already contains extensive staged and unstaged native-engine work;
this audit describes that working tree, not merely HEAD.

## Actual execution map before fixes

The six categories are in `ui/ui_agent_tasks.py:TASK_CATEGORIES`, on Tasks, not
`ui/ui_hub_help.py`. Category selection only changes explanatory text and examples.
Run selected example calls `_start_desktop_example` (despite accepting every
category), resets the task kind to Auto, and calls `control.start` directly.
The request box also calls `control.start`. Consequently even “Stop the current
task” is submitted as a new task instead of reaching the stop intent.

Help Try -> `NikkiAppWindow._execute_guide_prompt` -> `_send_user_message` ->
`BrowserWorker.submit_typed` -> worker command queue -> `commands.handle`.
Recognized speech reaches the same `commands.handle`, with voice source metadata.
Help phrase examples instead prefill the chat box. `commands.handle` handles
conversation/confirmation, quick controls, planning and intent dispatch;
`everyday.dispatch_checked` adds observation/retry around `REGISTRY.dispatch`.
Registry dispatch checks Gateway intent permissions and confirmation before the
handler. Planner `run_task` reaches `control.start` through agent intents/everyday.

| Category | Existing execution route | Audit finding |
| --- | --- | --- |
| Website | control -> goals/web_goal -> TaskRunner -> BrowserAdapter -> AgentServerLink -> agent browser server/browser session | Browser automation is separate from desktop Rust. UserBrowserAdapter is an explicit optional shared-browser interface. Keep both. |
| Desktop | control -> apps goal -> TaskRunner -> WindowsAdapter -> get_driver -> Python WindowsDriver or RustControlDriver | Runner already uses selected driver. Ordinary OPEN_APP still uses app_launcher/os.startfile; window and UI intent handlers have separate direct execution paths. |
| Files | control -> file goal -> WindowsAdapter local file tools -> agent/files.py | The Windows adapter name does not imply desktop execution: file tools retain allowed roots, path checks, overwrite protection and undo. Examples overpromise duplicate finding/PDF reading. |
| Developer | control -> goal + runner plan classification -> WindowsAdapter shell/MCP developer tools -> shell.py/dev_tools_server | Terminal names can classify developer work as apps before the runner's developer check. Project-specific examples presume AccessHub/ALMS roots and services. |
| Voice | STT -> worker -> commands.handle -> REGISTRY/planner/control | Category Run bypasses this route; actual spoken/text commands share it but retain source-specific confirmation. |
| Multi-step | planner/everyday or control -> TaskRunner plans -> Gateway for each action -> selected adapter | Existing observation, approval, recovery, receipt and verification mechanisms should be reused, not replaced. |

TaskRunner tool schemas come from adapters and `tool_registry`; `gateway.resolve`
selects by registered tool. `gateway.run_action` authorizes, classifies policy,
inspects targets, requests and consumes bound approvals, executes adapters, and
records receipts through `results` and `verifier`. RustControlDriver supervises
JSON-line IPC to nikki-ctl; native_action enters the native Rust action executor.
The Tasks page receives runner events/store views, approval state, screenshots,
step verdicts and final results. API task starts use `start_for_api`; API chat
uses the conversation worker. An accepted task is not a completed action.

## Legacy connections and root causes

- `drivers._default_windows_backend` and settings deliberately default to Python.
  This is retained; native remains explicit opt-in.
- `command_intents` OPEN_APP/OPEN_ROUTINE/OPEN_EMAIL, system screenshot and window
  handlers use app_launcher, system_control and win32_windows outside TaskRunner.
- `ui_intents` and `window_controller` directly select native drivers, but their
  `_rust_driver` helpers swallow initialization errors and return None, permitting
  Python fallback. UI click/type also default missing verification to True.
- `app_launcher`, `agent/apps`, `drivers/windows`, `ui_automation`, system_control
  and win32_windows remain compatibility implementations used by Python mode.
  Deleting these would break the retained default and unrelated functions.
- `web_actions` hands-free browser commands and browser_mcp_server tab/URL helpers
  coexist with the agent browser and user-browser bridge. These are distinct
  browser capabilities, not replacements for the Rust desktop engine.
- `everyday` has browser/file rescue paths and maps unknown/unchecked to “done”.
  Native task submission must not trigger legacy rescue or premature verification.
- `_active_adapters` falls back to all adapters when the required domain adapter
  is absent, allowing a browser to be offered for an unavailable desktop route.
- Category examples mix browser, developer and desktop operations and assume
  private project names. Categories are explanatory, not authorization boundaries.

## Implementation and validation

Audit checkpoint recorded before code changes. Changes, exact checks and live
verification results will be appended after implementation. No readiness claim
is made at this checkpoint.
