# "Computer Control v1.0" proposal: review against the repo (2026-12-09)

An external proposal arrived on 2026-12-09. It covers a NestJS backend, a Node Playwright worker in Docker, a separate Python Windows agent, Postgres + Prisma and Redis + BullMQ. This document checks it against what Nikki already has. It keeps the proposal's new ideas and turns them into tasks that fit the existing Python core.

## Verdict

About 70% of the proposal is already built, in the stack chosen in D1 of
`NIKKI_COMPUTER_AGENT_PLAN.md`: one Python process with PySide6, and FastAPI on loopback as the seam.
The proposal assumes an "existing NestJS backend", but there isn't one. Adopting its stack would mean
rebuilding A2–A6 and B1 in three new runtimes, and the 8 GB, CPU-only budget (D2) could not take that.

**Keep** the proposal's new ideas: an isolated container browser, the extension bridge to the
user's own browser, approval before every desktop action, a search API with citations, and a global
stop. **Drop** its stack.

## What already exists, mapped to the proposal

| Proposal component | Already in Nikki | Notes |
|---|---|---|
| Computer action controller + unified `ComputerAction` | `agent/tool_registry.py` (one `ToolSpec` per tool, action class, permission, risk), `agent/schemas.py` | Same idea. Like the proposal, the AI never sets the risk; policy computes it |
| Permission engine | `agent/policy.py` (READ / NAVIGATE / INPUT / CONSEQUENTIAL / DESTRUCTIVE / SYSTEM), `core/permissions.py`, `agent/policy_file.py` | |
| Approvals bound to the exact action, single use, expiring | `agent/approvals.py`: hash of the action, origin and element fingerprint; 120 s TTL; `consume()` re-checks the hash; voice or dialog | Reuse and modification are rejected and tested (`tests/test_agent_approvals.py`) |
| Task orchestrator + queue | `agent/task_runner.py`: step loop, budgets, pause/resume/cancel, handover | Runs one task at a time, which matches the proposal's "sequential initially" |
| Action verifier | `agent/verifier.py`, per-tool verifiers (A4) | |
| Audit log | `data/nikki.db` audit, HMAC chain, `/v1/audit/verify` (A2, B1) | |
| REST + WebSocket API | `nikki/api/app.py`: `/v1/tasks`, `/v1/approvals`, SSE `/v1/events`, `/v1/audit`, bearer auth, loopback only | SSE does the job the proposal gives to WebSocket |
| Linux/isolated browser, Playwright | `agent/browser_session.py`: Nikki's own visible Chromium, separate profile, tabs, downloads to NikkiDownloads, idle close | Runs on the host, not in a container (see C5) |
| SSRF protection | `agent/net_guard.py` (resolves DNS, blocks private and metadata addresses), `agent/egress_proxy.py` | The proposal lists this as future work. It is done |
| Untrusted page content | `<tool_output untrusted>` fencing, injection guard | |
| Windows desktop (pywinauto/UIA) | `agent/apps.py` + `automation/ui_automation.py` (uiautomation), `perception/ocr.py` (WinRT OCR) | |
| Web research | research skill (fixed N+2 calls), `browser_mcp_server.fetch_webpage_summary` (HTTP fetch, no Chromium) | Search goes through DuckDuckGo, which shows automated browsers a human check (C3) |
| MCP | MCP client, `data/mcp_servers.json`, in-process tool servers | |
| Memory: task history + preferences | `nikki.db` tasks/steps, recall, episodes | |

## Not adopted, and why

| Proposal item | Decision | Why |
|---|---|---|
| NestJS backend, Node worker | No | Python owns Playwright, UIA, speech and the UI. A second runtime would add RAM use, an installer change and a second policy path |
| Postgres + Prisma | No | `nikki.db` (SQLite) holds tasks, approvals and the audit log. Postgres is a server process on an 8 GB machine, for a single user |
| Redis + BullMQ | No | The runner processes tasks one at a time, so a queue isn't needed. Revisit only if B5 triggers run several tasks at once |
| Separate Windows agent over an outbound WebSocket | No | The agent already runs inside the user's session. A second process creates an extra authentication surface and doesn't isolate anything |
| Browser Use | Not now | It is a second autonomous controller with its own LLM loop. It needs a strong model (cloud or 7B+), and D4/D5 rule that out by default. It would also bypass `policy.py` unless it were wrapped tool by tool |
| "Open Google" as a test | Replace with a search API (C3) | Scraping search pages hits bot checks. The 2026-12-03 rule is that Nikki never works around them |

## New work, as tasks

| # | Task | Size | Default |
|---|---|---|---|
| C1 | **Strict desktop approvals**: every agent-chosen Windows desktop action (`app_open`, `app_focus`, `app_type`, `app_click`, `app_close`, and file writes) asks first. Today `app_open`, `app_focus` and `app_type` run without asking. Add a policy flag and a Hub toggle (Tasks › Safety). Direct voice commands count as the request itself, so they are not asked twice | S | On |
| C2 | **App allowlist** for `app_open`, editable in the Hub. Anything outside the list is blocked, not asked about | S | Known apps from `app_launcher` |
| C3 | **Search provider interface** (`agent/search.py`): DuckDuckGo HTML (current), Brave Search API, and self-hosted SearXNG, chosen in settings, with keys in `core/keystore.py`. Add a `sources` table in `nikki.db` (url, title, retrieved_at, sha256, excerpt), and research answers cite `[n]` sources. Hub: a "Sources" panel on each task | M | DDG; API key optional |
| C4 | **Global stop**: the phrase "Nikki, stop everything", a tray item, a hotkey and `POST /v1/stop`. These cancel the running task, expire pending approvals and close the agent browser. Audited | S | On |
| C5 | **Isolated browser in Docker (opt-in)**: `infrastructure/docker/` with the `mcr.microsoft.com/playwright` image running `playwright run-server`, published on `127.0.0.1` only. `BrowserSession` connects with `chromium.connect(ws_endpoint)` when `NIKKI_AGENT_BROWSER=docker`. No Node worker: Python stays in control, and the same policy and verifier apply. The image tag must match the pinned Playwright version | M | Off |
| C6 | **Use the user's own Chrome/Edge through an extension**: register Microsoft's Playwright MCP in "extension" mode as an MCP server, and route its tools through `policy.py` + approvals, as a new `user_browser` target. Pairing is explicit, so it never attaches silently and no CDP port is opened | M | Off |
| C7 | **Proposal test checklist in the A6 suite**: reject → no execution; replayed approval → rejected; modified action → rejected; stop → halted; Docker down → C5 tools blocked with a clear message | S | – |

Order: C1 → C2 → C4 → C7 → C3 → C5 → C6. The first four are small safety tasks inside existing files.

## Status (2026-12-09)

All seven are built, each in its own commit, with the recommended answers to E1–E6.

| # | Commit | What differs from the plan above |
|---|---|---|
| prep | 282c6e8 | `app_launcher` opens built-in Windows apps by program name and refuses loose fuzzy matches. This also changes voice "open …" commands |
| C1, C2 | e8ee91f | C1 covers the `app_*` tools only. File tools already have undo and keep their own rules. Both rows are in Hub › Tasks › Safety |
| C4 | f0ba674 | The hotkey is Ctrl+Alt+Shift+X (`NIKKI_STOP_HOTKEY`). It is also in the tray menu as "Stop all tasks" |
| C7 | 038c7e9 | The checks found a false "verified": after a refusal, the model's "Opened." counted as success. `verifier.py` now reports a step that didn't run as uncertain. The Docker-down check came with C5 |
| C3 | c526765 | There is no new `sources` table. Sources (url, title, retrieved_at, sha256) are in the task's live view and its "finished" event. The saved report ends with the source list (title, URL, when read), but the hash isn't saved. The search page stays the default; Brave and SearXNG are chosen in Hub › Tasks › Web search |
| C5 | 2a2dd91 | Live check: a page loaded inside the container, and private addresses were refused, including a page's own navigation. The address check runs on each request the remote page makes, with a DNS lookup cached per host. It can't stop a host that changes its DNS answer to a private address after the first lookup |
| C6 | 12537eb | Tools are `mybrowser_*`, offered only when the goal names the user's own browser. The bridge is `@playwright/mcp@0.0.86`, pinned. Its tool names and arguments were checked against the live bridge. Pairing with the extension has not been run, because it needs the user. Setup is in `docs/USER_BROWSER_SETUP.md` |

E6 (2026-12-09): Playwright 1.49.0 → 1.65.2 for the Python package, the `run-server` command and the Docker image (`v1.65.2-noble`). By then Edge 158 already ran under 1.49, so the reason is the browsers Nikki ships. Playwright's fallback Chromium and the container's Chromium were a year behind (131), and the agent opens arbitrary web pages with them. Under 1.65.2 these checks passed: Edge 158 on this PC, Chromium 159 in the container, and the address guard in both. A client and container on different versions now get a message naming both versions, instead of "the container isn't running".

## Status (2026-12-10)

| # | Commit | What it does |
|---|---|---|
| K1, K2 | f462309 | SearXNG search as a second Docker service, bound to `127.0.0.1:8080`, run as a non-root user with a fresh secret on each start. Hub › Tasks › Docker services checks, starts and stops both containers. Nothing starts unless the user presses Start |
| fix | 75023dd | The learning-coverage test pins its clock to noon, so it no longer fails near midnight |
| deps | b4c4105 | `fastapi` and `uvicorn` are declared. The loopback API needed them, but only the dev venv had them installed |
| follow-ups | e0f4b96 | While a task runs: "click …", "scroll down", "go back", "search for … instead". After research: "open the second link", "read the other results", "what links did you find", for 15 minutes. "After that research …" lines up a task (up to three) and "instead, research …" switches now. Research skips "are you a person?" pages, reads a spare result instead and says how many it skipped |
| Hub | a95c69b | Tasks page: type a task, "Do next", tell the running task what to do, Go back, the lined-up tasks, links from the last search (read one, read the rest, or open one in your own browser), and editable limits. Help has a "Web Tasks" section |
| K3 | 26ecfc4 | `infrastructure/docker/tests.Dockerfile` runs the suite on Linux, as a normal user under Xvfb, with tini as the first process. Files that only make sense on Windows are listed in `tests/windows_only.txt`. It found two real Linux bugs (measure_agent missed browser processes without `.exe`; the talk hotkey said "off" before checking a bad key) and two tests that leaned on this PC's state (the agent-browser mode in `.env`, and free memory) |

Retest on 2026-12-10: the full Windows suite on Playwright 1.65.2 had no failures, about 4,680 tests. `test_every_intent` failed only on two intents from the routing work, which have no phrases yet. In the live research run, three real sources were read through SearXNG, and blocked pages were skipped.

Linux, same day: the first finished run had 164 failures. With the fixes in c591b55 and 26ecfc4, the full working tree passed on Linux (40 tests skipped). On 26ecfc4 alone, two failures remain, and both are already at HEAD: a 3D scene file that isn't in git, and three settings registered only in uncommitted work. The two intents now have phrases in `test_every_intent`.

## Decisions to confirm

| # | Decision | Recommendation |
|---|---|---|
| E1 | Stack: keep Python core (D1) vs adopt NestJS/Postgres/Redis | **Keep Python.** Take the ideas, not the stack |
| E2 | C1 scope: approval for every *agent* desktop action, but not for direct voice commands such as "open Notepad" | **Yes.** Otherwise every voice command would be asked twice |
| E3 | Docker browser (C5) | **Opt-in, off by default.** Docker Desktop's WSL2 VM, plus a 1.5–2 GB container limit, does not fit the 8 GB target next to Ollama. The container is headless, so the user can't take over for logins or human checks unless noVNC is added |
| E4 | User's own browser (C6) | **After C1–C5.** The Playwright MCP extension needs Node (`npx`), which the slim installer doesn't ship. Make it a "developer setup" option first |
| E5 | Search API (C3) | **Brave Search API** (free tier, needs a key) or **SearXNG** (self-hosted, no key, but it is another container). DDG stays as the no-setup fallback |
| E6 | Playwright version | Upgrade from 1.49 to the same version as the C5 Docker image. This also fixes Edge 158 under 1.49 (see the smollm memory note). Needs a run of the agent tests |

## Problems in the proposal's own code, if any of it gets reused

- The worker listens on `0.0.0.0:3100` with no authentication, and Compose publishes it. Any local process could drive the browser.
- The first Dockerfile runs `node src/index.js`, but the TypeScript is never compiled (the proposal corrects this in §13).
- The Python snippets in §8 are collapsed onto one line, and `execute()` is cut off.
- The `@types/express@5` and `zod@4` pins have not been checked together. Playwright 1.56.1 doesn't match this repo's 1.49 pin.
- `getByRole(role as any)` passes an unvalidated role straight from the request.
