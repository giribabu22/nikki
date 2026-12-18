# 02 — FreeFall Source Code Analysis

- **Commit:** `8fc22dd` (v0.3.0, 2026-12-17) of https://github.com/walidboulanouar/freefall
- **Read only.** Nothing was executed and nothing was installed.
- **Earlier baseline:** `docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md` covers `4fbea32`. This file confirms or updates that audit at HEAD and does not repeat it.
- **Paths:** relative to the FreeFall repository root. Line numbers are as of `8fc22dd`.

## 1. Repository structure (763 files)

| Area | Path | Language | Role |
|---|---|---|---|
| Brain | `src/freefall/` | Python ≥ 3.11 | Planner loop, gate, decider, voice, MCP, WebSocket server |
| macOS app | `app/Sources/{FreefallApp,FreefallClient,FreefallCore}` | Swift | Menu bar, capture, accessibility (AX), input injection, overlay |
| Wire protocol | `protocol/freefall-protocol.v1.json`, `clients/protocol` | JSON Schema, Rust | Messages between brain and client |
| Shared client core | `clients/core/src/{runner,session,safety,plan,consent,privacy}.rs` | Rust | Session runner, consent, held keys |
| Windows client | `clients/windows/src/{uia,background,keys,hooks,frame,winlist,brain}.rs`, `win/{capture,input,ax,monitor}.rs` | Rust | UIA, WGC capture, SendInput, LL hooks, MSI |
| Linux client | `clients/linux/src/*` | Rust | AT-SPI, X11, portal, PipeWire |
| Rust port of the gate | `clients/brain/gate`, `clients/brain/lines` | Rust | Parity tests against the Python gate |
| Benchmarks | `BENCHMARKS.md`, `benchmarks/*.json`, `scripts/bench_*.py` | — | Offline, no model |

## 2. Important brain modules at HEAD

| Module | Lines | Function | Verified detail |
|---|---:|---|---|
| `brain/loop.py` | 2,559 | Planner loop | `_dispatch` 1302 · `_refocus` 1187 · `_repeats` 1998 · `_settle` 2124 · `_early_done` 2236 · `_verify_done` 2256 · `_replan_watch` 2035 |
| `safety/gate.py` | 2,118 (up from 1,210) | Allow, confirm or deny | `DENY_TEXT` 192 · `WINDOWS_DENY_TEXT` 286 · `LINE_BREAKS` 509 · `WINDOWS_SYSTEM_COMBOS` (Win+R, Win+L) 587 · `WINDOWS_CLOSE_COMBOS` 597 · `TypedLine` 1399 · `SENSITIVE_FIELD` 1544 · `floor` 1819 · `fast_allow` 1849 · `risk` 1864 · `assess` 1927 |
| `server/session.py`, `server/dispatch.py` | 1,793 + 699 | WebSocket session, confirmation flow | New since the earlier audit; owner-token handshake |
| `commands.py` | 716 | Line grammar and parser | One command per line |
| `instant.py` | 444 | Phrase → command, no model | "scroll down", "again", "a little more" |
| `elements.py` | 255 | Numbered element table | `stale_target` when role, name or rect changed (docstring line 8) |
| `decide/base.py` | 141 | Five questions | `addressed_to_agent` 84 · `target` 96 · `step_done` 108 · `risk` 116 · `needs_replan` 132 |
| `decide/local.py` | 259 | Offline heuristic decider | A conservative floor |
| `capture/gate.py` | 67 | `ChangeGate` | Grey 96×60 thumbnail, mean-abs-diff ≥ 1.5, heartbeat 2 s |
| `capture/ring.py` | 163 | `FrameRing(size=8)` | `wait_change_after(t, timeout, client_t)` 114 |
| `act/windows.py` | 291 | Python SendInput (brain-side CLI on Windows) | Records tagged with `OUR_TAG` from `_win32.py` |
| `act/interrupt_win.py` | 183 | `WH_KEYBOARD_LL` + `WH_MOUSE_LL`, listen-only | Tagged events ignored (lines 75, 83) |
| `safety/killswitch.py` | 31 | Esc twice within 1.0 s | Pure logic plus a flag |
| `safety/acting.py` | 101 | One acting agent per machine | `msvcrt.locking` on Windows (line 74) |
| `safety/egress.py` | 154 | Callers cannot redirect where frames go | MCP and hosted services |
| `redact.py`, `clock.py`, `telemetry.py` | — | Secret scrubbing; six per-action clocks | JSONL |

## 3. Execution flow (verified)

```
utterance ─► instant.py (phrase match, no model) ─────────────────┐
         └─► decider.addressed_to_agent                           │
frame ring (change-gated) + element table (#N) ─► planner model   │
planner streams text ─► LineParser ─► Command per line            │
   each line: gate.assess() starts at once (ensure_future)        │
   dispatcher (in order): refuses? → repeat guard → finalize      │
      (ask the user if needed) → _refocus target app → execute ◄──┘
after the stream: _settle()  wait_change_after(last_dispatch_t)
   no change after a click or Return → feedback "No visible screen change after X"
                                       → a later `done` is not accepted
done "summary" → _verify_done → decider.step_done(frame) → low p → keep working
user input (untagged event) → pause; Esc ×2 → stop + release held keys
```

### 3.1 Gate decision order (`safety/gate.py:1927-1995`, verified)

1. `rule_check`: hard **deny** (shell fetch-and-run, encoded PowerShell, disabling Defender, Windows destructive commands typed into a terminal), or always **confirm** (close, quit or send combos, Win+R, Win+L, a line break inside typed text).
2. `fast_allow`: `el_press` or `el_type` into a plain named text field skips the decider. This never applies to password fields, dialogs or names that contain risk words.
3. `risk()`: the decider's score, with a timeout. If the decider fails, the offline heuristic decides. **A malformed answer → confirm** ("no usable risk score").
4. Return in a known text field asks, unless it is a single-line search field, an address field, or an editor app (on macOS only). This rule was added after a "low score sent a chat message" incident (comment cites dev #353).
5. **Name floor** (`floor`, 1819): if the target, or the title of a dialog around it, contains a risky word, the action asks whatever the score. Backing-out buttons (Cancel, No) are exempt. The code comment records the evidence: the same press scored 0.93, 0.70 and 0.36, and at 0.36 a report was deleted without asking.

### 3.2 Windows client (Rust, verified from its README and source)

| Concern | Implementation |
|---|---|
| Capture | Windows.Graphics.Capture, D3D11 readback, WIC JPEG, longer edge 1920. Private mode composites only the target app's windows on black |
| Accessibility | `IUIAutomation` with `ElementFromHandleBuildCache`. Password values are never cached or read; a password field is never acted on by element |
| Background acting | Invoke, Toggle, SelectionItem, ExpandCollapse and Value patterns; `SetFocus`; messages posted to the target's own windows. **The pointer never moves** |
| Drive acting | `SendInput` tagged with `EVENT_TAG`; typing one character at a time with 15 ms pacing; typed text over 1,000 characters refused; typing stops on user input, a held modifier or a focus change. **Refused today in the headless client** |
| Takeover | LL keyboard and mouse hooks on their own thread, never swallowing input. If the hook loop fails, the session stops |
| Elevated windows | Esc ×2 may not reach the hooks while an elevated window has focus (README). **The same limit applies to Nikki** |
| Brain trust | 32-byte owner token; mutual HMAC-SHA256 challenge before the client acts on any command |
| Packaging | WiX MSI, PSF-signed embeddable Python, hash-locked wheels, `python -I -B` |

## 4. Dependencies (`pyproject.toml`, exact pins)

`mcp==1.30.0`, `httpx==0.29.0`, `websockets==15.0.1`, `pillow==13.0.0`, `mss==10.2.0`, `pydantic`, `uvicorn`, `starlette`, `msgpack`, `pywin32==312` (Windows only), `pyobjc-*` (macOS). There are no vendor SDKs: every provider adapter is a thin `httpx` client. Pinning everything exactly is a deliberate choice for an input-injecting tool (a comment in `pyproject.toml` says so).

## 5. Changes since Nikki's earlier audit (`4fbea32` → `8fc22dd`)

| Change | Relevance to Nikki |
|---|---|
| Return in a focused chat or text field asks first; the confirmation pill never approves itself; typed-ahead keys never answer a confirmation | **High.** Nikki's voice and keyboard approvals need the same guard against stale input answering a prompt |
| Win+L and Win+R ask; lock-screen, log-out and Force Quit shortcuts are never sent | Add to Nikki's hotkey policy |
| Background mode refuses actions that would steal focus | Relevant to "visible execution" |
| Password fields blacked out in every frame before it leaves the machine | **High** if Nikki sends frames to cloud vision |
| Owner-token handshake between brain and client | Relevant if Nikki's API or MCP server accepts control from outside |
| Clicks never repeat on retries | Matches Nikki's `reserve_event` idempotency |
| The gate grew by about 900 lines (fetch run by an interpreter, ANSI-C escapes, heredocs) | Port the *test cases*, not the regexes |

## 6. Reusable concepts, ranked for Nikki

| Rank | Concept | Source | Port method |
|---|---|---|---|
| 1 | Name floor under coordinate clicks | `gate.py:1819` | Re-implement in `policy._mouse_decision` with a UIA `ElementFromPoint` lookup |
| 2 | Settle, no-change feedback, refuse `done` after no change | `loop.py:2124` | Re-implement in the Nikki verifier; use `DesktopScene` frames |
| 3 | Stale-target refusal | `elements.py`, `uia.rs:203` | `frame_id` + HWND + element fingerprint re-check |
| 4 | Typed-text rules: line breaks, Windows deny list, `TypedLine` | `gate.py:286, 509, 1399` | Port the test cases into `danger.py` |
| 5 | Tagged input + LL mouse hook takeover | `interrupt_win.py`, `act/windows.py` | Nikki uses pyautogui and cannot tag its input: check the `LLMHF_INJECTED` flag instead |
| 6 | Malformed decider answer → ask; offline floor | `gate.py:1864-1995` | `nikki/agent/decide.py` (proposed as F2) |
| 7 | Change-gated frame ring, only while a task is active | `capture/gate.py`, `ring.py` | Pure Pillow; fits a CPU budget |
| 8 | One acting agent lock | `safety/acting.py` | Small |
| 9 | Six clocks | `clock.py` | Write into the existing store |
| 10 | Stale or typed-ahead input never answers a confirmation | v0.3.0 notes, `server/dispatch.py` | Apply to `ApprovalBroker` |

**Do not reuse:** the Swift app, the Rust clients (unproven at driving a real desktop, and they would add a Rust toolchain), the provider adapters (Nikki's `llm.py` already covers them), the `live/*` realtime cloud sessions (they conflict with local-first), and the Dexter pointer lane (it needs a GPU server).

**Licence:** MIT. Adapted code needs the notice kept. Nikki's no-comments rule means one `THIRD_PARTY_NOTICES.md` file, as the earlier audit says in §9.1.
