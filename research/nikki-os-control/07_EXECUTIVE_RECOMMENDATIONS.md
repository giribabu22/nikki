# 07 — Executive Recommendations

## Bottom line

Nikki does not need a new OS-control stack. It already acts on real Windows: 15 of the 20 live D0 scenarios pass.

What it lacks is **honesty and discipline per action**:

- results that tell the truth;
- safety checks bound to what is actually under the cursor;
- takeover by any user input;
- a single per-action pipeline.

FreeFall shows, in readable source, how to do each of these. Skydive shows the product targets: user input always wins, pause before irreversible actions, Esc ×2, no media retention. Skydive's speed comes from streaming video to a cloud model, which an 8 GB CPU-only machine cannot reproduce.

## Adopt from FreeFall (verified in source)

1. Name floor: a risky target name asks whatever the score (`safety/gate.py:1819`).
2. Settle → "no visible change" feedback → refuse `done` after no change (`brain/loop.py:2124, 2256`).
3. Stale-target refusal on role, name or rect change (`elements.py`).
4. Typed-text rules: line breaks, the Windows deny list, typed-line tracking (`gate.py:286, 509, 1399`).
5. Listen-only LL keyboard and mouse hooks that ignore the agent's own input (`act/interrupt_win.py`).
6. A malformed decider answer → ask; the offline heuristic is the floor (`gate.py:1927-1995`).
7. Change-gated frames, sampled only while acting (`capture/gate.py`).
8. One acting agent lock; six clocks; typed-ahead keys never answer an approval.

## Learn from Skydive (public statements only)

- User input always has priority over agent input.
- A short visible pause plus review before send or permanent delete, rather than asking at every step.
- Several stop paths: a button, Esc ×2, the start shortcut.
- A real-time action monitor that sits separately from the planner.
- Do not store screen images or audio; keep text records only when something is flagged.
- Start the first step while the user is still speaking. For Nikki that means instant deterministic intents, not a realtime model.

## Avoid

- Porting FreeFall's Rust Windows client: drive mode is refused in the headless client and has never run on a real desktop.
- Continuous screen capture while idle.
- Local VLMs of about 4B parameters on CPU (FreeFall's local default is Qwen3-VL 4B).
- Letting a model's risk score be the only safety check.
- A second execution pipeline next to Phase 4's `gateway.py`.
- Treating Nikki's internal "Skydive spec" (Electron, Postgres, Redis) as OpenAI's design.

## Recommended architecture

The 12 roles sit on the existing modules and pass through the Phase 4 gateway: observe → plan → `policy.decide` (rules, then stale check, then name floor, then tier) → broker → execute → verify → recover → receipt and clocks. Supervision hooks can pause or stop at any point. See 03.

## Technology stack

- **Python only:** WGC capture (existing), WinRT OCR on regions, `uiautomation` with `ElementFromPoint`, Pillow change gating, ctypes LL hooks, psutil with Job Objects, Playwright for the browser.
- **No new runtime dependencies** for OC1–OC5.
- **Cloud vision** only when the user opts in, and window-scoped.

## Complexity

| Phase | Size | Phase | Size |
|---|---|---|---|
| OC1 truthful results | M | OC4 targeting and recovery | L |
| OC2 safety binding | M | OC5 clocks | S–M |
| OC3 takeover | M | OC6 risk tiers | M |
| OC7 release gate | M | | |

In total this is roughly 6–9 one-commit tasks of size M, plus one L. All of it sits after Phase 4 U0, U1 and U4.

## Critical risks

1. **CPU-only planning is slow and unreliable.** Measured at 7.6–18.9 s per step, and every CPU model failed the 4-action fixture. Multi-step desktop tasks on the target machine need deterministic paths or cloud help.
2. **Takeover can be blind:** LL hooks do not see input aimed at elevated windows.
3. **Approval fatigue vs safety:** a product decision.
4. **Concurrent edits** by another tool in the same tree. Commits must use a private index (project memory).
5. **The decider score varies from call to call** (FreeFall saw 0.93, 0.70 and 0.36 for the same action), so the name floor is mandatory.

## Next steps (after P4-R2, only with approval)

1. Finish Phase 4 U0 → U1 → U4.
2. OC1 (F1): remove the false `verified: True`.
3. OC2 (F3 + F5): name floor, typed-text rules, stale target.
4. OC3 (F4): full takeover.
5. OC5 (F7): measure on the real 8 GB CPU machine.
6. OC4 and the OC6 owner decision, then the OC7 release gate.

## Questions for the project owner

1. **Hardware target:** the 8 GB CPU-only profile or the RTX 4060 development machine? Which one sets the performance gates?
2. **Approval policy:** keep asking at every desktop step, or move to Skydive and FreeFall style (a short pause for medium actions, an explicit ask only for irreversible ones)?
3. **Cloud vision:** allowed for desktop grounding? If so, window-scoped with password masking, and from which provider?
4. **Takeover method:** the injected-flag check now, or a tagged `SendInput` actuator?
5. **Text-only local models:** build FreeFall's line lane (F6), or require a tools-capable model or the cloud for multi-step desktop tasks?
6. **"Skydive" naming:** rename Nikki's internal Skydive spec and tests to avoid confusion with OpenAI's product?
7. **Elevated windows:** should Nikki ever offer to run elevated, or always stop and hand over?
