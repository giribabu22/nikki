# 01 — Skydive and FreeFall: Research Findings

- **Date:** 2026-12-17
- **Method:** I read FreeFall's source in a scratch clone and never ran it. Skydive information comes from public pages only. Nikki's repository was read without changes.
- **Labels:** **[V-SRC]** verified in source code · **[V-PUB]** stated in a public primary source · **[V-PRESS]** reported by the press only · **[INF]** my inference · **[UNK]** not publicly available

---

## 0. Two meanings of "Skydive" in this repository

| Meaning | Where | Status |
|---|---|---|
| **OpenAI Skydive.** A ChatGPT desktop feature, announced 2026-12-14 | openai.com/index/meet-skydive | This is the product this research covers |
| **Nikki's internal "Skydive spec"** | `docs/NIKKI_SKYDIVE_GAP_ANALYSIS_AND_PLAN.md` (2026-12-15), `tests/test_agent_control_skydive.py`, `scripts/scenario_eval.py` and others: 193 mentions in 24 files | A target specification for Nikki: an Electron/React, Postgres/Redis stack and an 8-step loop. **No public OpenAI source describes Skydive this way** [V-PUB, by absence] |

**Recommendation:** treat Nikki's "Skydive" docs and tests as Nikki's own spec, not as a description of OpenAI's product. Nothing in this research supports the Electron, Postgres or Redis parts of that spec.

---

## 1. OpenAI Skydive

### 1.1 Sources

| # | Source | Date | Read? |
|---|---|---|---|
| S1 | https://openai.com/index/meet-skydive/ | 2026-12-14 | Yes, primary source |
| S2 | https://deploymentsafety.openai.com/gpt-6-1-terra/skydive (system card appendix, §10) | Appendix added 2026-12-14 | Partly: the first ~40k characters verbatim, the rest only as a summary |
| S3 | https://www.itpro.com/artificial-intelligence/agentic-ai/everything-you-need-to-know-about-skydive-openais-new-computer-agent | 2026-12-15 | Yes |
| S4 | https://interestingengineering.com/ai-robotics/openai-skydive-chatgpt-desktop-control | 2026-12-14 | Yes |
| S5 | https://www.pcgamer.com/software/ai/openai-claims-its-new-chatgpt-feature-is-better-at-using-your-computer-than-you/ | 2026-12-15 | Headline only; the article body was cut off |
| S6 | https://fastcompany.com/91658001/openai-skydive-ai-model-release | — | **Not read:** HTTP 403 |
| S7 | FreeFall's own comparison page, `docs/freefall-vs-openai-skydive/index.html` in the FreeFall repo | 2026-12-15 | Yes. It is a competitor's page, and it marks most Skydive cells "Not checked" |

### 1.2 Verified capabilities

| Area | Finding | Label | Source |
|---|---|---|---|
| Observation | "a live video feed of the entire desktop so the model can see the screen continuously, including while actions are running." It does not take a screenshot for each step | V-PUB | S1 |
| Voice | "your voice goes straight into the model as a stream of audio tokens" | V-PUB | S1 |
| Actions | "click, type, and navigate through your apps on your desktop"; it can also draw overlays, circles and annotations; mouse speed is adjustable by the user | V-PUB | S1 |
| Execution layer | "rebuilt the software that connects the model to your computer." No API or method is named | V-PUB (no details) | S1 |
| Pipelining | It "will often start working on the first step of a task while you're still describing the full request" | V-PUB | S1 |
| Model | The GPT-6 family; Default and Fastest tiers (Fastest only on Pro 500) | V-PUB | S1 |
| Speed | 17× faster (Default) and 26× faster (Fastest) at "see new information and click", compared with the same model on ChatGPT's existing computer use (GPT-6.1 Terra, Fast tier). On OSWorld 2.1: about 2 minutes per task instead of 11, with "similar" accuracy | V-PUB | S1, S3, S4 |
| Stop | On-screen stop button, Esc twice, or the start shortcut again | V-PUB | S1 |
| Takeover | "will always prioritize user inputs over agent inputs … take control at any time by moving your mouse" | V-PUB | S1 |
| Pauses | It will "ask for your review and pause for a few seconds before taking certain actions, like sending a message or permanently deleting files" | V-PUB | S1 |
| Real-time safeguards | "a faster two-step system that monitors responses and computer actions in real time and intervenes" before an action proceeds. First-tier probes escalate to a second-tier reasoning system | V-PUB (S1). S2's wording came through a summary, so treat it as paraphrase |
| Retention | No screen images, video or audio are saved. A transcript, a text summary of the screen and an action record may be kept if a safety check flags something | V-PUB | S1 |
| Platform | ChatGPT desktop app for macOS. Windows "soon", with no date | V-PUB | S1, S4 |
| Known limit | "still has to wait for apps and websites to respond just as you do" | V-PUB | S1 |
| Red-team results | 18 human red teamers, about 400 hours, 31 findings; 4,598 automated attack candidates | S2, summary only | S2 |

### 1.3 Not publicly available [UNK]

None of the sources I could read disclose the following:

- the frame rate, resolution or display scope of the video feed;
- how input is injected, and whether any accessibility API is used;
- how it confirms that an action succeeded, and how it recovers from errors;
- its internal planner structure;
- Skydive-specific prompt-injection numbers (the card gives only family-level figures);
- a list of apps or sites it refuses;
- how long the "few seconds" pause lasts.

Any statement about these internals would be invention, so this research does not make one.

### 1.4 Inferences, labelled [INF]

- **Success checking:** because the model watches continuously while it acts, it can probably see whether an action worked with no separate verification step. This is not stated anywhere.
- **Takeover:** "user inputs over agent inputs" implies that the client can tell user input from its own injected input, as FreeFall does with tagged events. This is not stated.
- **Speed:** the 17–26× gain comes from removing the screenshot → model → action round trip. That requires a cloud model with streaming video input. **This cannot be reproduced on an 8 GB CPU-only machine with local models.**

### 1.5 What matters for Nikki

| Skydive concept | Usable by Nikki? |
|---|---|
| Continuous video to a realtime model | Cloud only, and against local-first; at most an opt-in mode later |
| Starting the first step while the user is still speaking | Yes, at small scale: streamed partial transcripts with deterministic instant intents |
| User input always wins over the agent | **Yes. High value, low cost** (see 05 §6) |
| Esc ×2 / stop button / start shortcut | Nikki already has Esc ×2 and `control.stop_everything` |
| Pause plus review before send or permanent delete | **Yes.** It matches the risk-tier approval model |
| A real-time action monitor that sits separately from the planner | Yes: a deterministic gate plus an optional small decider (FreeFall's design) |
| Storing no screen media, keeping only text records | Yes. Matches Nikki's local audit design |

---

## 2. FreeFall (summary; details in 02)

- **Repository:** https://github.com/walidboulanouar/freefall, HEAD `8fc22dd` (v0.3.0, 2026-12-17), MIT licence. Nikki's earlier audit `docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md` studied `4fbea32`; 306 files changed since then (+30,324 lines).
- **Positioning:** "The #1 open-source alternative to OpenAI Skydive" (README). It was launched the night Skydive launched (S7).

### 2.1 Advertised vs implemented

| Advertised | In the source | Label |
|---|---|---|
| Voice and screen agent "for macOS" | Swift app in `app/Sources/` plus Python brain in `src/freefall/` | V-SRC |
| Windows preview | Rust client `clients/windows/` with UIA, WGC, SendInput and low-level (LL) hooks. **Drive mode (real mouse and keyboard) is refused by the headless Windows client** (`clients/core/src/runner.rs:63-72`: "drive mode needs the app's consent flow"). The MSI's Start menu entry runs **dry-run only**. Background mode (UIA patterns and posted messages) needs `--private APP` | V-SRC |
| Windows tested | A CI end-to-end test runs against a WinForms-style fixture on `windows-latest` (`clients/windows/README.md`, "Tests"). The README says the drive fixes have "none … run on a real desktop yet" | V-SRC |
| "Asks only before sending, deleting, paying or entering a password" | Gate order: rules → fast path → risk score → name floor (`src/freefall/safety/gate.py:1927-1995`) | V-SRC |
| "Commands run as they stream" | `brain/loop.py` `_dispatch` (1302) with `StreamGuard` | V-SRC |
| "Change-gated" capture | `capture/gate.py` `ChangeGate`: 96×60 grey thumbnail, threshold 1.5, 2 s heartbeat | V-SRC |
| Local model | Ollama is supported; the default local planner is **Qwen3-VL 4B** (`docs/release-notes/v0.3.0.md`). That is too heavy for 8 GB on CPU only [INF] | V-SRC / INF |
| Browser automation | **None.** A browser is pixels plus the accessibility tree; `open` takes a URL | V-SRC |
| "Over 300 automated tests" | The `tests/` and `app/Tests` trees exist; I did not count or run them | V-SRC (partly) |

### 2.2 Key conclusion

FreeFall's lasting value for Nikki is its **brain-side discipline**: one gate for every action, a name floor, typed-text deny rules, line-break and Return rules, settle-and-no-change feedback, a check of `done` against the screen, stale-element refusal, tagged-input takeover, a one-agent lock and per-action clocks. Its Windows *execution* layer is Rust, has not been proven to drive a real desktop, and does no browser work. Nikki already acts on real Windows, so it should not port that layer.
