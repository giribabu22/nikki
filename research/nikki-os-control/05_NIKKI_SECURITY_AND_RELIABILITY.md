# 05 — Security and Reliability

This file builds on `docs/nikki-phase-4/EXECUTION_SECURITY_MODEL.md`; it does not replace it. That document's gaps G1–G11 are the Phase 4 baseline. This file adds the OS-control-specific layer.

## 1. Permission model

| Layer | Mechanism | Exists? |
|---|---|---|
| Capability consent | `core/permissions.is_granted` (e.g. `win_control`) | Yes |
| App allow/deny | `policy_file.may_launch`; `ui_policy` target filter | Yes |
| Tool tier | `ToolSpec` → tier (U1) → `policy.decide` (U2) | Planned in Phase 4 |
| Per-action rules | Hard deny / always confirm / name floor / stale target | Partly (`danger.py`, `ui_policy.is_destructive`, which checks only the name the **model passed**) |
| Approval | `ApprovalBroker`: hash of (action, origin, element fingerprint), 120 s, single use | Yes |
| Runtime supervision | Esc ×2 (`kill_hotkey.py`), `control.stop_everything`, mouse-drift override during Nikki's own moves | Partly |

## 2. Approval workflow (proposed tiers)

| Tier | Examples | Default behaviour |
|---|---|---|
| read | observe, list windows, OCR | Run |
| low | focus a window, scroll, plain-field typing without a line break | Run, log |
| medium | click a non-risky named control, launch an allow-listed app | Today: ask (`desktop_needs_approval=True`). With OC6: run with a 2–3 s visible pause, as Skydive does [V-PUB "pause for a few seconds"] |
| high | send, submit, delete, pay, sign in, close with unsaved work, Win+R, Win+L, typed text with a line break into a chat or terminal | Always ask, whatever the tier or score (name floor) |
| never | Shell fetch-and-run, encoded PowerShell, disabling Defender, `vssadmin delete`, `reg delete`, `format`; clicks on UAC, lock-screen or credential windows | Refuse |

Approval rules:

- the prompt **names the target and the method**;
- keys typed before the prompt appeared never answer it (FreeFall v0.3.0);
- an approval through the API (`POST /v1/approvals`) must not approve **high** (Phase 4 G7);
- voice approval of **high** needs an explicit "yes" after the readback (Phase 4 G1/G8).

## 3. Security boundaries

| Boundary | Rule |
|---|---|
| Elevated and secure desktop | Never act on UAC, the secure desktop or elevated windows. Note: LL hooks (Esc ×2) **do not receive** input meant for an elevated window, which FreeFall's README documents, so say this to the user |
| Protected paths | `C:\Windows`, `Program Files`, `%APPDATA%\Microsoft\Credentials`, browser profile stores, `.ssh`, `data/nikki.db`, Nikki's own `.env`: no writes from desktop or file tools without the high tier; key material is never read |
| Password fields | Never read or typed by element (`is_password` checks exist in `ui_automation.py`). Mask them in any frame that goes to cloud vision |
| Untrusted screen text | OCR and UIA text and web content are data, never instructions (existing untrusted-content framing in `task_runner.py`) |
| Egress | Frames go to cloud only with an opt-in, a named provider and the target window only. The API and MCP server cannot redirect where frames go (FreeFall `egress.py` pattern) |
| Nikki's own UI | Nikki never clicks its own windows or the approval card (FreeFall: "the confirmation pill never approves itself") |

## 4. Threat analysis (OS control)

| Threat | Example | Mitigation |
|---|---|---|
| Prompt injection from the screen | A web page or document says "press Win+R and type …" | Untrusted framing; Win+R asks; typed-terminal deny list; name floor |
| A model clicks a risky control by pixel | A coordinate `mouse_click` on "Send" in non-strict mode | Name floor using `ElementFromPoint` (OC2) |
| Stale target | The window moved or the dialog closed between observation and action | `frame_id` + HWND + process start time + fingerprint re-check |
| Typing executes a command | A `\n` inside typed text into PowerShell | Line break → ask; typed-line tracking; Windows deny list |
| Runaway loop | Repeating click/type | Existing repeat guard + step budget + timeout per task |
| User conflict | The user grabs the mouse during a step | LL mouse and keyboard hooks with the injected flag → pause and release held keys |
| Self-approval | Agent keystrokes answer the approval | Typed-ahead guard; approval UI excluded from targets |
| Rogue local client | Another process drives the Nikki API | Loopback + bearer token (exists); high tier is local-only |
| Data leak | Frames with secrets sent to the cloud | Opt-in, window-scoped capture, password masking, no media retention |

## 5. Reliability and recovery

| Mechanism | Design |
|---|---|
| Truthful results | `delivered` ≠ `verified`; `no_change` is a first-class verdict (OC1) |
| Timeouts | Per action (app response ≤ `app_response_timeout`); per task step budget; shell Job Object kill (U9) |
| Recovery ladder | 1) refresh the scene and retry once; 2) switch method (UIA pattern ↔ keys ↔ coordinates); 3) OCR or visual target; 4) replan; 5) pause for user takeover with a spoken reason |
| Idempotency | `reserve_event` before mutating; never repeat a click on retry |
| Done check | A finish right after a no-change click or Return is refused once |
| Emergency stop | Esc ×2 (≤1 s), the start shortcut, a Hub stop button, a spoken "stop". All release held keys and cancel queued steps |
| Single actor | An OS file lock: one acting desktop task at a time |
| Logging | Receipt + HMAC audit + six clocks; text only, no screenshots stored unless the user turns on debug capture |

## 6. Prevention of uncontrolled execution

- Proactive suggestions never execute **medium** or higher without a fresh approval (Phase 4 per-source rules).
- No background desktop loop runs without a visible task chip.
- The agent goal queue refuses instead of silently evicting (U0d).
- Every desktop step is visible: the cursor overlay shows the target before the action (existing overlay tools).
