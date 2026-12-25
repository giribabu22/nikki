# Low-RAM target and on-demand dependencies: requirements (2026-12-18)

Status: requirement for the feature audit. Not implemented, not approved.

## Goal

Nikki runs smoothly and accurately on a laptop with 2 GB of RAM, in the way Skydive does: a small client on the PC, with the heavy thinking done elsewhere.

Windows 11 itself takes about 1.5 GB, which leaves Nikki about 300–400 MB.

| Budget | Target |
|---|---|
| Idle working set, all Nikki processes | ≤ 250 MB |
| Peak during a voice turn or a browser task | ≤ 450 MB |
| Windows setup.exe | ≈ 100–130 MB (estimate) |

## Measured today (2026-12-18, dev machine, source run)

| Process | Working set | Private |
|---|---|---|
| main.py (app) | 2,129 MB | 2,953 MB |
| nikki.ai.local_llm_server (Gemma) | 880 MB | 4,122 MB |
| agent_browser_server + Edge | several hundred MB | — |

Slim build (dist/Nikki_Slim, built 2026-12-11) is 818 MB unpacked and its setup is 244 MB. The largest parts:

| Part | Unpacked | Used by |
|---|---|---|
| PySide6 (including 22 MB qml, 20 MB opengl32sw.dll, 7.6 MB translations) | 158 MB | UI; QtQuick only for the 3D avatar |
| cv2 | 114 MB | camera, gestures, hand play, presence |
| mediapipe | 94 MB | gestures, head pose |
| playwright (78 MB is node.exe) | 90 MB | browser tasks |
| av.libs + av | 67 MB | imported by faster_whisper |
| ctranslate2 | 62 MB | Whisper |
| speech_recognition (38 MB pocketsphinx-data) | 44 MB | pocketsphinx data is never used (no recognize_sphinx) |
| onnxruntime | 38 MB | Kokoro, MiniLM |

### Per-feature cost (scripts/measure_memory.py, 2026-12-18)

| Item | Working set |
|---|---|
| Importing the main window (nikki.ui.bubble), with nothing loaded yet | 156 MB in total |
| Whisper base, CPU int8 | +181 MB |
| Whisper small, CPU int8 | +366 MB |
| Kokoro voice | +385 MB |
| MiniLM memory embeddings | +144 MB |
| Camera + MediaPipe hands and face mesh | +176 MB |
| Playwright driver (node.exe) | +105 MB |

Importing the main window pulls in no camera, speech or AI library; they load only when used. A 2 GB Lite mode fits: about 156 MB of UI, plus Whisper tiny (about 75 MB, estimated), plus the Windows voice.

### Already in place

`resources.tiny_machine()` is true under 6 GB of RAM. On those machines Nikki already uses:

- Whisper tiny.en
- the 2D avatar
- the Windows light voice
- no MiniLM (because the profile is low)

The local Gemma server starts only when NIKKI_LLM_BACKEND is local or hybrid.

## Progress

| Commit | Change |
|---|---|
| 1d451b81 | Nikki drives the OS default browser (Chrome, Edge, Brave, Vivaldi). Firefox or Safari fall back to Edge (Windows) or Playwright's Chromium. |
| 004be10b | R-LR7 measurement script. SmolLM no longer installs Ollama by default on machines under 6 GB, so the cloud brain answers there. |

| 7d22453d | R-LR4: the Hub imports OpenCV on the first preview frame and scans cameras only when Devices opens. |

Done in the working tree on 2026-12-18 (commits follow):

- **R-LR1:** `nikki/core/packs.py` adds the camera (46 MB), gestures (52 MB, needs camera) and browser (43 MB) add-ons. Each is a set of pinned PyPI wheels, SHA-256 checked, unpacked into `<writable root>/packages`. Camera and gestures ask first. The browser add-on downloads by itself once the browser permission is on. The Hub Devices page has an Add-ons section. All three were tested from a clean Python: OpenCV, MediaPipe hands, and Playwright driving Chrome.
- **Slim spec:** cv2, mediapipe, playwright, PyAV, hf_xet, tkinter, pocketsphinx data, Qt translations, and the Linux/mac flac binaries are left out of the Windows build. Unpacked size went from 818 MB to 477 MB before the PyAV and hf_xet cut.
- **R-LR5:** onboarding has 4 pages (welcome, microphone, brain, ready). Speaker and camera are in the Hub. On a PC under 6 GB, the brain page recommends a cloud key and hides "Get Ollama".
- **R-LR6:** light is the default theme. `NIKKI_THEME=dark` keeps the old look, and `system` follows Windows. The light palette meets WCAG AA (tests/test_theme.py).

## Corrections to the pasted advice

1. **Nikki has no separate browser driver.** It does not use Selenium, ChromeDriver or EdgeDriver. The 90 MB is Playwright's own Node runtime (`playwright/driver/node.exe`). Playwright for Python always starts this process, including for `connect_over_cdp`. "Playwright CDP with the existing Edge" therefore saves nothing on disk or in RAM.
2. **Nikki already drives the installed Edge** on Windows (`browser_channel()` returns `msedge`, [browser.py](../../nikki/automation/browser.py), [browser_session.py:417](../../nikki/agent/browser_session.py)). It uses a dedicated profile folder (`<profile>-msedge`), not the user's everyday profile, and never opens a debugging port on the everyday browser. That already meets the advice's security requirement. Playwright's Chromium is downloaded only if Edge fails to start.

## Requirements

### R-LR1 On-demand dependency packs

Install nothing optional up front. Ask before each download, show its size, resume and verify it through `nikki/core/fetch.py`, and offer a "not now" that leaves the feature off.

| Pack | Downloaded when |
|---|---|
| Camera (OpenCV) | first time the camera is turned on |
| Gestures (MediaPipe) | first time gestures are turned on |
| Browser engine (Playwright + Node) | first browser task |
| Chromium | only if the installed Edge cannot start |
| Local brain (Ollama + Gemma) | the user chooses local AI |
| Whisper | first local speech-to-text |
| Kokoro voice | first time the enhanced voice is chosen |
| pocketsphinx data | never (remove from the build) |

Open problem: the frozen app cannot pip-install. Each pack must be a prebuilt, checked archive that the app can import (the same approach as the espeak/phonemizer voice wheels, commit e5b20a6). Native packs (cv2, mediapipe) need a build-time job that produces them per Python version and per platform.

### R-LR2 Browser engine choice

Keep the current Playwright path, but as an on-demand pack. Before replacing it, evaluate a pure-Python CDP client that talks to the installed Edge over a websocket: no Node process, about 80 MB less on disk and less RAM. The cost is that `browser_session.py`, `web_actions.py`, the egress proxy hookup and the page scripts would all move off the Playwright API. That work has to preserve:

- approvals
- task history and the audit log
- verification and undo
- the egress allowlist
- the dedicated profile

Treat WebView2 (Nikki's own embedded browser) and UI Automation as fallbacks, not replacements: WebView2 cannot reach the user's sites and sign-ins, and UI Automation is unreliable on dynamic pages.

### R-LR3 Lite mode for low-RAM PCs

Chosen automatically when total RAM is ≤ 4 GB; it can be overridden in the Hub.

| Part | What Lite mode uses |
|---|---|
| Brain | Cloud only. No Ollama, Gemma or local_llm_server. |
| Speech to text | Whisper tiny int8, or cloud speech-to-text |
| Voice | Windows built-in voice. Kokoro is opt-in. |
| Avatar | 2D sprite. No QtQuick3D. |
| Camera, gestures | Off |
| Memory recall | FTS5 only. No MiniLM embedding model. |

Open decision for the owner: on a 2 GB PC, Lite mode needs the internet and a cloud brain key.

### R-LR4 Load on use

No heavy import at startup. Known case: `import cv2` at the top of [ui_app_window.py:21](../../nikki/ui/ui_app_window.py). Build Hub pages when they are first opened. Start subprocesses (browser server, local LLM) only on first need, and stop them after they sit idle.

### R-LR5 Onboarding

About 2 steps: a mic check, then cloud or local brain, with a recommendation from detected RAM and GPU. Camera, permissions and the extras move to the Hub, where each one starts its pack download (R-LR1).

### R-LR6 UI

- A light colour theme by default; dark stays available.
- The lighter-to-run changes in R-LR4.

### R-LR7 Verification

- A memory profile script reports the working set at startup and for each feature.
- CI-style check: run the app under a Windows Job Object memory limit of 450 MB through a scripted voice turn and a browser task.
- Do at least one real run on a 2 GB machine or VM before calling the goal met.

## Order of work, once approved

1. R-LR7 measurement script and baseline
2. R-LR4 load on use
3. R-LR3 Lite mode
4. R-LR1 packs, with the build changes
5. R-LR5 onboarding
6. R-LR6 theme
7. R-LR2 CDP evaluation
