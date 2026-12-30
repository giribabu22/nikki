<div align="center">

# Nikki

**A private, CPU-first 3D desktop companion — tap to talk, native desktop & browser automation, hands-free accessibility, and voice-driven mock interviews.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platforms: Windows · Linux · macOS](https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux%20%7C%20macOS-0078D6?logo=windows&logoColor=white)](https://github.com/giribabu22/nikki)
[![CI](https://github.com/giribabu22/nikki/actions/workflows/ci.yml/badge.svg)](https://github.com/giribabu22/nikki/actions/workflows/ci.yml)
[![GitHub Release](https://img.shields.io/github/v/release/giribabu22/nikki?include_prereleases&label=Release)](https://github.com/giribabu22/nikki/releases/tag/v5.0.2)

![Nikki 3D Showcase](docs/media/nikki_showcase.png)

</div>

Nikki is a small 3D (or 2D) character who lives on your Windows taskbar. She walks around the bottom of your screen, talks with you by voice, remembers what you tell her, and helps with everyday tasks: reminders, music, quick lookups, app launching, mini-games, hands-free browsing, and mock interviews. She also has manners — she waits for you to stop typing before speaking and stays quiet during meetings or media playback.

### Why Nikki?

- **Tap-to-Talk Privacy:** The microphone only opens when you tap her or press **Ctrl+Alt+N** — no always-listening loop. Everything she remembers stays locally in `data/`, camera features are opt-in, and the AI brain is optional (local or API).
- **Local CPU Voice & Speech (No GPU Needed):** Each avatar has a matching voice generated locally on your CPU via Kokoro TTS, paired with local speech recognition.
- **Hands-Free Accessibility Mode:** Built-in head-cursor steering, blink/dwell clicking, and voice-driven web/app control with a guided Calibration Wizard.
- **Profile-Aware Interview Buddy:** Voice-driven mock interviews tailored to your CV, projects, and target level, with persistent scoring and weak-topic drills.

### What's New in v5.0 / v5.0.2

- **One Engine, One Browser:** Desktop and browser automation now run through the native Rust UIA engine (`nikki-ctl.exe`) in the browser you already have open — no Playwright, no separate browser profile, and no Docker services.
- **Phases A–G Desktop Agent:** Host/App orchestration (`desktop_orchestrator.py`), hybrid visual grounding (`visual_grounding.py`), executable workflow procedures (`workflow_procedures.py`), live session HUD, and model-tier routing (`model_router.py`).
- **Redacted Error Reporting (`v5.0.2`):** Centralized `app_log.report_error()` and global `sys`/`threading`/`asyncio`/Qt hooks print redacted `[Nikki ERROR]` lines to `stderr` and save them to `data/nikki.log` (set `NIKKI_ERROR_PRINTS=false` to quiet console output).
- **Quieter Expected Warnings (`v5.0.2`):** Missing optional `winrt`/`winsdk` bindings in OCR and non-admin `Access is denied` on the Windows `Security` event log no longer spam error output.

<div align="center">

![Nikki Live Demo](docs/media/nikki_demo.gif)

</div>

MIT licensed (see [LICENSE](LICENSE)). Bundled 3D models keep their own terms ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Design notes and plans: [docs/INDEX.md](docs/INDEX.md). Version history: [docs/CHANGELOG.md](docs/CHANGELOG.md).

**Contents:** [Install / Try It](#install--try-it) · [A Real Conversation](#a-real-conversation-with-nikki) · [Quick start](#quick-start) · [Using Nikki](#using-nikki) ·
[Avatars](#avatars) · [Accessibility Mode](#accessibility-mode) · [Actions](#what-she-does-every-action) ·
[Behavior modes](#how-she-decides-the-behavior-director) · [Voices](#her-voice) ·
[Commands](#everything-you-can-say-and-click) · [Privacy](#privacy) ·
[Modules](#project-layout-every-module) · [Development](#development) ·
[License](#license-and-credits)

## Install / Try It

### Option 1: Prebuilt Release (`v5.0.2` — Windows, Ubuntu/Linux & macOS)
Download the latest **`v5.0.2`** build from [**GitHub Releases (`v5.0.2`)**](https://github.com/giribabu22/nikki/releases/tag/v5.0.2) — no Python installation required (voice models download automatically or via **Right-click → Download Voice Models...**):

| Platform | Formats (`v5.0.2`) | Download |
| :--- | :--- | :--- |
| **Windows 10/11** | Installer `.exe` (`Nikki_Slim_Setup_v5.0.2.exe`) & Portable `.zip` (`Nikki_v5.0.2_Slim_Portable_windows_*.zip`) | [**Download for Windows**](https://github.com/giribabu22/nikki/releases/tag/v5.0.2) |
| **Ubuntu / Linux** (22.04 or newer, x86_64) | Debian `.deb` (`nikki-slim_5.0.2_*.deb`) & `.tar.gz` (`Nikki_v5.0.2_Slim_linux_*.tar.gz`) | [**Download for Linux**](https://github.com/giribabu22/nikki/releases/tag/v5.0.2) |
| **macOS** (Apple silicon `arm64` only; Intel Macs are not supported) | Disk Image `.dmg` (`Nikki_v5.0.2_Slim_macOS_*.dmg`) & Portable `.zip` | [**Download for macOS**](https://github.com/giribabu22/nikki/releases/tag/v5.0.2) |

On a Mac or Linux PC, read **[Nikki on macOS and Linux](docs/MAC_AND_LINUX.md)** first: which file to pick, the one-time "Open Anyway" step on macOS, and what still works only on Windows.

### Option 2: 4-Line Python Quick Start
Requires **Windows 10/11** and **Python 3.11** (no GPU needed):

```bash
git clone https://github.com/giribabu22/nikki.git && cd nikki
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

> Everything in `.env` is optional — defaults give you a working companion out of the box (`copy .env.example .env` if you want to customize).

## A Real Conversation with Nikki

Tap Nikki (or press **Ctrl+Alt+N**) once — she stays listening for ~6 seconds after each reply so you can keep talking naturally without re-tapping.

<!-- Custom user screenshot/demo: drop your own image or GIF into docs/media/ and embed it below! -->

<table>
  <tr>
    <td width="190" align="center">
      <img src="docs/media/michelle_poses/michelle_wave_f1.png" width="160" alt="Michelle waving" /><br/>
      <sub><b>Tap-to-Talk &amp; OS Actions</b></sub>
    </td>
    <td>
      <b>1. Natural greeting + follow-up window (no re-tapping)</b><br/>
      <code>You:</code> [tap / Ctrl+Alt+N] <i>"Hey Nikki, how's the weather in Hyderabad?"</i><br/>
      <code>Nikki:</code> <i>"It's 29°C and partly cloudy in Hyderabad. Anything else?"</i><br/>
      <code>You:</code> <i>"Yeah, what time is it in Tokyo right now?"</i><br/>
      <code>Nikki:</code> <i>"It's 3:30 PM in Tokyo."</i><br/><br/>
      <b>2. OS &amp; inside-app action (with safe confirmation)</b><br/>
      <code>You:</code> <i>"Open Notepad and type: Finish the API migration by Friday."</i><br/>
      <code>Nikki:</code> <i>"Opened Notepad and typed that in. Should I save it?"</i><br/>
      <code>You:</code> <i>"Yes, save it as todo.txt."</i> → <code>Nikki:</code> <i>"Saved todo.txt."</i>
    </td>
  </tr>
  <tr>
    <td width="190" align="center">
      <img src="docs/media/michelle_poses/michelle_cheer_f1.png" width="160" alt="Michelle cheering" /><br/>
      <sub><b>Photo, Recording &amp; Screen Vision</b></sub>
    </td>
    <td>
      <b>3. Built-in webcam photo &amp; screen recording</b><br/>
      <code>You:</code> <i>"Take a photo"</i> → saves a timestamped PNG to <code>Pictures\Nikki\</code>.<br/>
      <code>You:</code> <i>"Record my screen"</i> ... <i>"Stop recording"</i> → saves video to <code>Videos\Nikki\</code>.<br/><br/>
      <b>4. Screen Vision (on-demand, never continuous)</b><br/>
      <code>You:</code> <i>"What's on my screen? Summarize this error."</i><br/>
      <code>Nikki:</code> Captures the active window once and explains the traceback or page.
    </td>
  </tr>
  <tr>
    <td width="190" align="center">
      <img src="docs/media/nikki_demo.gif" width="160" alt="Nikki 3D live demo" /><br/>
      <sub><b>Web Tasks &amp; Hand Gestures</b></sub>
    </td>
    <td>
      <b>5. Browser / web tasks (in the browser you have open)</b><br/>
      <code>You:</code> <i>"Play some lo-fi focus music on YouTube."</i><br/>
      <code>Nikki:</code> Opens YouTube in your browser and starts playback.<br/><br/>
      <b>6. Hands-free Accessibility &amp; Hand Gestures</b><br/>
      <code>You:</code> <i>"Start gesture control"</i> or <i>"Calibration wizard"</i><br/>
      <code>Nikki:</code> Enables head-cursor steering, blink/dwell clicks, or webcam hand gestures.
    </td>
  </tr>
  <tr>
    <td width="190" align="center">
      <img src="docs/media/michelle_poses/michelle_dance_f1.png" width="160" alt="Michelle dancing" /><br/>
      <sub><b>Reminders &amp; Interview Buddy</b></sub>
    </td>
    <td>
      <b>7. Reminders + Profile-aware Interview Buddy</b><br/>
      <code>You:</code> <i>"Remind me in 20 minutes to stretch, and start a 15 minute senior Python interview."</i><br/>
      <code>Nikki:</code> <i>"Reminder set for 20 minutes. Starting a 15-minute senior Python mock interview — ready for your first question?"</i>
    </td>
  </tr>
</table>

### Creator Highlights (Great for Shorts, Reels & Demos)

Filming a YouTube Short, Instagram Reel, or tech demo? These 15–30 second moments show Nikki best on camera:

| 15–30s Demo Moment | What to Say / Show | Why It Pops on Video |
| :--- | :--- | :--- |
| **Local Voice + 3D Body Language** | Tap Nikki (`Ctrl+Alt+N`), ask a question, show her nodding & lip-syncing | Runs 100% on CPU with Kokoro TTS — no cloud lag or always-listening mic |
| **Hand Play & Gestures** | Say *"start gesture control"* or *"rock paper scissors"* | Real-time webcam hand tracking interacting with a 3D taskbar companion |
| **Screen Vision + Notepad** | Ask *"what's on my screen?"* or *"open Notepad and type..."* | Instant OS + browser automation with safe spoken confirmation |
| **Photo & Screen Recording** | Say *"take a photo"* or *"record my screen"* / *"stop recording"* | One-sentence media capture saved straight to `Pictures\Nikki` / `Videos\Nikki` |
| **Interview Buddy** | Say *"start a 15 minute senior Python interview"* | Live voice mock interview tailored to your CV with a scored breakdown |

> Full creator scripts, Reels hooks, and launch assets: [docs/LAUNCH_CHECKLIST.md](docs/LAUNCH_CHECKLIST.md).

## Quick start

Needs Windows 10/11 and Python 3.11. No GPU needed: her voice and speech
recognition both run on the CPU, and the whole install is about 1 GB (her
voice and speech models, ~0.5 GB more, download on first use).

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # everything in it is optional; defaults give you a working pet
python main.py
```

Browser tasks (music, meetings, web tasks) run in the browser you already
have open, on Windows, through the Rust engine `nikki-ctl.exe`. Build it once
with `cargo build --release -p nikki-ctl` in `native/`; the installers include
it. On macOS and Linux Nikki can only open a page for you, for now.

The heavy features are optional extras, each a separate install (see the
bottom of [requirements.txt](requirements.txt), or `pip install -e .[name]`):
`hq-voice` (OmniVoice), `gestures` (hand-gesture control) and
`local-brain` (on-device LLM). A feature whose extra is missing says so
and stays off. Neural memory recall needs no extra: it runs on onnxruntime
(`python scripts/fetch_embed_model.py` fetches its model once).

On first start, a short setup asks your name and city. Every setting in
`.env` is optional. [.env.example](.env.example) documents each one: the AI
brain, app awareness, notifications, presence scan, weather, birthday, and
more. Ignore them all for a first run and turn on what you want later.

The first time she speaks, Nikki downloads her voice (~340 MB, once, into
`data/models/kokoro/`); until it's there she uses Windows' built-in voice.
The first time you ask for something that needs a browser (music, a YouTube
search, joining a meeting), she opens a new tab in your own browser, so the
sites you're signed in to there just work.

Want the face-match gate? Enroll first, *then* turn it on. Flipping
`NIKKI_AUTH_REQUIRED=true` before enrolling, or with no
`NIKKI_FALLBACK_PASSPHRASE` set, can lock the pet out with no way back in:

```bash
python -m nikki.interaction.face_auth "Your Name"
```

Then set `NIKKI_AUTH_REQUIRED=true` and `NIKKI_FALLBACK_PASSPHRASE=...` in `.env`.

Platform note: Nikki is built and tested on Windows. Several optional
features (`pycaw` music sense, notifications, window avoidance, OS idle
detection, the app launcher, inside-app automation) use Windows-only APIs and
quietly turn themselves off elsewhere.

### Standalone Packaging, Model Downloader, Auto-Update & Crash Reports

- **PyInstaller / Inno Setup / MSIX build:** [packaging/nikki.spec](packaging/nikki.spec),
  [packaging/nikki_slim.spec](packaging/nikki_slim.spec), [packaging/installer_slim.iss](packaging/installer_slim.iss),
  and [packaging/Package.appxmanifest](packaging/Package.appxmanifest) package Nikki
  (`python scripts/build_package.py --format check|pyinstaller|msix --slim`).
  Release tags (`v*`) build Windows (`.exe`/`.zip`), Ubuntu/Linux (`.deb`/`.tar.gz`), and
  macOS Apple silicon (`.dmg`/`.zip`) artifacts via GitHub Actions.
  Frozen builds automatically keep user data under `%LOCALAPPDATA%\Nikki`.
- **Zero-terminal Model Downloader:** Right-click → **Download Voice Models...**
  (or say *"download models"*) opens a GUI progress dialog
  (`nikki/core/model_downloader.py`, `nikki/ui/ui_model_downloader.py`) to fetch
  the local speech and voice models with no terminal.
- **Auto-Update:** Right-click → **Check for Updates...** (or say
  *"check for updates"*) checks `NIKKI_UPDATE_URL` and verifies SHA-256 checksums
  before staging an installer (`nikki/core/updater.py`).
- **Opt-in Crash Reports:** Off by default (`NIKKI_CRASH_REPORTS=false`).
  Uncaught tracebacks are scrubbed of usernames/tokens locally under
  `data/crashes/` and only uploaded if you opt in via Setup or the menu and
  configure `NIKKI_CRASH_REPORT_URL` (`nikki/core/crash_reporter.py`).

## Using Nikki

Tap Nikki (or press **Ctrl+Alt+N** from any app), then say your request
-- no wake word needed, the tap is the activation. She waits about 8 seconds
for you to start; if you haven't, she says "I'm listening." once and waits
6 more. While the mic is open, other apps that are playing sound are turned
down to a fifth of their volume and put back afterwards, so she can hear you
over music (`NIKKI_DUCK_WHILE_LISTENING=false` turns that off). After she answers, she
keeps listening for about 6 seconds, so you can just carry on: ask the next
thing, or answer her question ("Should I click Save in Notepad?" ->
"yes") without tapping again. Stay quiet, say "that's all", or say bye to
end it. When she asks *you* something on her own -- a reminder check-in,
"want to take a break?" -- she listens for your answer as soon as she's
finished asking, so that needs no tap either (staying quiet just leaves the
question for later). Turn this off with right-click -> **Keep listening after I answer**
or the Hub's **Hands-free** switch (or `NIKKI_CONVERSATION_MODE=false`); like every
switch in the Hub and the menu, your choice is saved to `.env` and kept after a restart.
Change or disable the hotkey with
`NIKKI_TALK_HOTKEY` (e.g. `ctrl+shift+space`, or `off`). **Feature Status**
shows both.

- "weather in Hyderabad"
- "time in Tokyo"
- "who is Alan Turing"
- "search for the capital of France"
- "play some music, [song name]"
- "open youtube [search]"
- "open [any installed app name]"
- "start gesture control" / "stop gesture control"
- "news today"
- "tell me a joke"
- "remind me in 10 minutes to stretch"
- "read my clipboard" / "copy some text I want to save"
- "play trivia" / "word guess" / "guess the number"
- "rock paper scissors" (also "stone paper scissors" or "rps"): a best-of-three
  with a "shoot!" countdown; she reads your hand with the camera, or you can
  just say your move
- "learn my face" (or "learn my face as <name>"): about 15 automatic photos
  added to your face enrollment. With the face gate on, only right after she
  has checked it's you (face, passphrase or a Windows unlock)
- "play hide and seek" / "play memory cards" / "reaction time" (unlock at
  Close Friend)
- "relationship status" (exact affection tier + nickname at Best Friend)
- "ask nikki <anything>" (forces an AI answer, needs the on-device brain or `NIKKI_LLM_API_KEY`)
- "mute" / "unmute" (kept from the original; with tap-to-talk this mostly
  matters if you want Nikki to ignore everything except "unmute" for a while)

### Tell her who you are

Copy [`profile.example.json`](profile.example.json) to `data/profile.json`
and fill in your role, experience, projects, skills and the roles you're
interviewing for (it's git-ignored, like the rest of `data/`). With it,
every AI reply knows what you do -- "how's the migration going" lands on
the right project -- and Interview Buddy stops being a quiz app: see below.
Delete anything you'd rather she didn't know; a missing file changes
nothing. `nikki/core/profile.py` reads it.

### Interview Buddy

A voice-driven mock interview: she asks, you answer out loud, she reacts,
and at the end you get a score with strengths, weak areas and concrete
next steps, saved to `data/interviews.json` so the next session on that
topic opens with what needed work last time.

- **Topics:** node.js, nestjs, typescript, react, system design, aws,
  serverless, postgresql, redis, docker, devops, java, python, leadership,
  hr, communication -- or ask "what interview topics can I practice".
- **Say it in one sentence:** "start a 30 minute senior system design
  interview". Level (beginner / intermediate / senior / lead), type
  (technical / behavioral / system design / coding / HR / mixed) and length
  (5 / 15 / 30 / 60 min) are all optional. With a profile, the level
  defaults to the one in its `interview.default_level`.
- **With a profile** she interviews *you*: questions are pitched at your
  level and stack, behavioral and HR rounds ask about your own projects
  ("walk me through ALMS -- what was the hardest call?"), and the AI
  interviewer has your CV in front of it, so follow-ups build on what you
  actually built. Senior/lead sessions start with harder, production-shaped
  questions.
- **Offline too:** without the AI brain she runs from a built-in question
  bank and scores concept coverage honestly (or says plainly that she
  can't score). With `NIKKI_LLM_BACKEND=local` or `NIKKI_LLM_API_KEY` the
  questions, reactions and the final evaluation come from the model.
- "practice my weak topic", "revise my last interview" and "interview
  stats" (average, trend, strongest and weakest topic) use the saved history.
  The right-click **Interview Buddy** menu and **Interview Dashboard** do
  the same without speaking.

### Accessibility Mode

**Accessibility Mode** is Nikki's named hands-free control and browsing suite
(`nikki/perception/accessibility.py`, `nikki/ui/ui_accessibility_wizard.py`):

- **Calibration Wizard:** Right-click Nikki → **Accessibility Mode > Calibration Wizard...**
  (or say *"calibration wizard"* / *"accessibility wizard"*). Guides you through
  enabling Accessibility Mode, recentering head-cursor steering, picking a steadiness
  preset (`Steady` / `Balanced` / `Fast`), verifying a large-target hit, and
  optionally running the 5-point eye-gaze calibration.
- **Large-Target Mode:** Enlarges calibration dots, speech-bubble typography,
  clickable web links/buttons (injected CSS hit padding and focus rings), and
  steadies head-cursor steering (`large target mode on` / `off`).
- **Hands-free browsing:** With Accessibility Mode on (or using *"browse to \<site\>"*),
  a tester with no hands on the mouse can complete a browsing task by voice:
  *"browse to wikipedia.org"* / *"open website wikipedia.org"*, *"search \<query\>"*,
  *"scroll down"* / *"scroll up"*, *"read this page"*, *"click link \<name\>"* /
  *"open first result"*, and *"go back"* / *"go forward"*.
- Persists in `data/accessibility.json` (override with `NIKKI_ACCESSIBILITY_MODE=true`
  and `NIKKI_LARGE_TARGET_MODE=true`).

### Web tasks (Windows, off by default)

Nikki can work in a new tab of the browser you have open, where you may be
signed in: research and compare, or fill in a form. Turn it on in the Hub under **Permissions > "Do web tasks for
me"**, then say *"research the best budget headphones"*, *"go to
example.com and find the pricing"* or *"use your browser to ..."*.

- Anything that submits, buys, sends, uploads, deletes or changes account
  settings waits for your yes, in a card or by voice. Passwords, card numbers
  and codes are never typed for you: she pauses, and you say *"take control"*
  and type them yourself.
- *"What are you doing"*, *"pause"*, *"carry on"*, *"stop the task"* and
  *"take control"* work by voice. The Hub's **Tasks** page shows each step,
  past tasks and the limits; `data/automation_policy.json` can only make her
  ask more often, never less.
- Follow-ups work by voice, typed chat or buttons in **Tasks**:
  - While a task runs, tell it what to do next: *"click the reviews tab"*,
    *"scroll down"*, *"go back"*, *"search for red shoes instead"*.
  - After research, every link she found is listed with ✓ for the ones she
    read: say *"open the second link"*, *"read the other results"* or *"what
    links did you find"*. These follow-ups work for 15 minutes after a task.
  - *"After that research ..."* lines up the next task, and *"instead,
    research ..."* switches now. *"Stop everything"* also drops what's lined
    up.
- You can type a task straight into the Tasks page, choose research or "do it
  in the browser", and change the step, time and page limits there.
- She says "done" only when every step was checked against the page or the
  file system. Local and private addresses are never opened, and downloads
  stay in `Downloads/NikkiDownloads` until she moves one into Documents,
  Desktop, Pictures, Music, Videos or Downloads.
- Limits live in `.env` (`NIKKI_AGENT_*`) and in Hub › Tasks › Limits. Cost and speed are in
  [docs/AGENT_MEASUREMENTS.md](docs/AGENT_MEASUREMENTS.md); the design is in
  [docs/NIKKI_BROWSER_AGENT_PLAN.md](docs/NIKKI_BROWSER_AGENT_PLAN.md).

## Avatars

Right-click Nikki and pick **Appearance > Avatar**. The 3D models come
first, then the 2D skins. She switches live, and the choice is saved.

| Avatar | Kind | In this repo? | Notes |
|---|---|---|---|
| **Robot** (public default) | 3D, cute robot | yes (CC0, bundled in installers) | walking, running, dance, sit and stand, wave, yes/no, thumbs up, jump |
| **Michelle** | 3D, realistic young woman | local dev only (excluded from public installers) | idle, walk, run, samba, wave, cheer, nod, head shake, seated pose, surprise |
| CloneX | 3D, mocap humanoid | no, local only | used automatically if installed (see THIRD_PARTY_NOTICES.md) |
| Anime Nikki | 3D, chibi anime girl | no, local only | used automatically if installed |
| Nikki (classic), Milo, Coco, Pip | 2D sprite skins | yes | hand-drawn Nikki, plus three generated skins (`python -m nikki.avatar.make_avatar`) |

In 3D:

- **Smooth motion.** Every action crossfades into the next (QtQuick3D
  BlendTrees), and each action plays as it should: sitting down happens
  once and she stays seated, and a wave waves once.
- **Body language on top of any clip.** A look joint at her head gives eye
  contact, listening nods, look-aways while thinking, and a slight lift
  with each syllable she speaks. Her mood sets her posture, her pace, and
  the tint of her glow.
- **Grounded.** A soft contact shadow sits under her feet. Her speech
  bubble points at her head.
- **Hand-made touches.** Michelle's everyday clips are retargeted from
  Mixamo's X Bot (`scripts/retarget_michelle_clips.py`). Her samba is
  re-centred so she dances in place.

To preview every model and action in a test window, run `scripts/preview_3d.bat`
(`python scripts/preview_3d.py`).

## What she does: every action

The pet's behavior picks one of these at a time. Each 3D model plays its own
clip for it. Generated from the code, so this table is always current.

<!-- BEGIN:actions -->
| Action | When she does it | Michelle | Robot | CloneX* | Anime Nikki* |
|---|---|---|---|---|---|
| `idle` | standing around; her resting pose for most moods | `idle` | `Idle` | `idle` | `Idle` |
| `walk` | wandering to a new spot, following your cursor | `sim_walk` | `Walking` | `walk` | `Walk` |
| `run` | chasing your cursor (play) | `sim_run` | `Running` | `run` | `Run` |
| `dance` | music is playing, "Hold a pose > Dance", the DANCE activity | `sim_dance` | `Dance` | `dance` once | `Cheer` once |
| `sit_down` | settling in after a walk, resting, keeping you company (once -- then she stays seated) | `sit` | `Sitting` | `sit` | `SitDown` once |
| `sitting` | seated: resting, on top of your window, while music/video plays | `sit` | `Sitting` | `sit` | `SitIdle` |
| `stand_up` | getting up after a sit (once) | `idle` | `Standing` once | `stand` | `StandUp` once |
| `wave` | hello / goodbye, waving at her with your hand | `wave` once | `Wave` once | `wave` once | `Wave` once |
| `cheer` | you won a game, you finished something, a line said excitedly | `cheer` once | `Jump` once | `cheer` once | `Cheer` once |
| `bow` | a little flourish after an idle remark | `bow` once | `Yes` once | `turn` once | `Expression_happy` once |
| `thank_you` | you praised or thanked her | `thank_you` once | `Yes` once | `wave` once | `Expression_happy` once |
| `tease` | playful teasing, catching your cursor | `tilt_head` once | `No` once | `shy` once | `Expression_shy` once |
| `sad` | being ignored (a sulk), a sad line | `pose` | `No` once | `turn` once | `Expression_sad` once |
| `apology` | making up after she was grumpy with you | `apology` once | `No` once | `turn` once | `Expression_sad` once |
| `stretch` | waking up, a stretch/yawn moment | `stretch` once | `Jump` once | `cheer` once | `Cheer` once |
| `sleepy` | napping (you're away / OS idle, "good night") | `sit_sleep` | `Sitting` | `sit` | `SitIdle` |
| `shocked` | a startled reaction | `surprise` once | `Jump` once | `surprise` once | `Expression_surprised` once |
| `grumpy` | after being teased (grumpy mood) | `sulk` | `Idle` | `turn` once | `Expression_angry` once |
| `turn` | a glance over her shoulder, turning around | turns her body | turns her body | turns her body | turns her body |
| `dead` | Quick Draw -- you got her! | `pose` | `Death` | `idle` | `SitIdle` |
| `talk` | the start of a line that has no gesture of its own | `talk` once | (glow only) | `happy` once | `Expression_happy` once |

\* not in the public repo (see THIRD_PARTY_NOTICES.md) -- used when installed locally.
"once" = plays once, then she goes back to her resting pose.
<!-- END:actions -->

## How she decides: the Behavior Director

Every action passes through one engine ([nikki/avatar/director.py](nikki/avatar/director.py)).
It works out her **mode**, meaning what she's doing as a whole right now,
and each mode decides how she carries herself:

- **Reactions always play.** A reaction to something you did (praise, a game
  ending, the gesture a spoken line carries) plays every time.
- **Optional flourishes have to fit.** Fidgets, the flourish after an idle
  remark and mood gestures play only when they suit the mode. They're spaced
  apart, never repeat back-to-back, and wait for a new mode to settle.
- **Human manners.** After you talk to her she stays with you for a moment
  before wandering off. Arriving somewhere, she first looks over at you.
  Seated, she answers with a nod instead of getting up.

<!-- BEGIN:modes -->
| Mode (highest priority first) | Nikki is... | Looks at | Fidgets | May wander | Idle remarks |
|---|---|---|---|---|---|
| `conversing` | talking with you | you (eye contact) | -- | no | no |
| `handled` | in your hands | you (eye contact) | -- | no | no |
| `performing` | in the middle of a moment | you (eye contact) | -- | no | no |
| `asleep` | napping | down | -- | no | no |
| `attentive` | paying attention to you | you (eye contact) | every 25-50s: look_at_user, glance, wave | no | no |
| `focus` | keeping quiet while you focus | where she's going | every 60-120s: glance | no | no |
| `playing` | playing | your cursor | every 20-45s: hop, look_at_user, look_around, wave | yes | yes |
| `exploring` | exploring | where she's going | -- | yes | yes |
| `resting` | resting | your cursor when it's near | every 30-60s: glance, stretch, look_at_user | yes | yes |
| `present` | hanging out | your cursor when it's near | every 45-90s: glance, look_around, look_at_user, hop, stretch, wave | yes | yes |
<!-- END:modes -->

Full design: [docs/CHARACTER.md](docs/CHARACTER.md), "Behavior Director".

## Her voice

Each avatar speaks in its own voice. Three engines can speak, all through
the same pipeline (mouth sync, interruptions, mood delivery):

- **Kokoro (source installs, optional).** A small neural voice (Kokoro-82M) that runs on
  the CPU through ONNX Runtime: no GPU, about 0.5 GB of RAM, a 4-second line
  in 1-2 seconds. Its files (~340 MB) download once, on first use, and are
  checked against pinned checksums. Each avatar gets a preset voice or a
  blend of two, nudged in pitch (below). `NIKKI_KOKORO_MODEL=int8` uses the
  smaller, slower model file. (Public MIT Windows installers omit GPL-3.0 `phonemizer`/`espeakng-loader` and use Windows' built-in voice by default; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).)
- **OmniVoice (opt-in, `NIKKI_TTS_BACKEND=omnivoice`).** Each voice is
  designed once on your machine from a short description, checked to be real
  speech, and saved, so it never drifts (delete the saved file for a fresh
  one). It needs torch and an NVIDIA GPU in practice: ~7 GB of packages,
  ~6 GB of weights, 2-3 GB of RAM plus ~2 GB of VRAM, and about a minute per
  line on a CPU. Install it with `pip install -e .[hq-voice]`.
- **Windows' built-in voice (`NIKKI_TTS_BACKEND=light`).** A few MB, used
  automatically on a machine under ~6 GB of RAM, or when the others can't
  load (e.g. no network for Kokoro's first download).

<!-- BEGIN:voices -->
| Voice | Worn by | Kokoro voice (default) | OmniVoice design (opt-in) | OmniVoice saved to |
|---|---|---|---|---|
| `nikki` | Anime Nikki (3D), every 2D skin | `af_heart:70,af_sky:30`, pitch x1.04 | "female, high pitch" | `data/nikki_voice_prompt.pt` |
| `michelle` | Michelle (3D) | `af_bella` | "female, young adult, moderate pitch" | `data/voice_prompt_michelle.pt` |
| `clonex` | CloneX (3D) | `bf_emma`, pitch x0.97 | "female, young adult, low pitch" | `data/voice_prompt_clonex.pt` |
| `robot` | Robot (3D) | `af_sky`, pitch x1.08 + metallic robot effect | "female, child, high pitch" + metallic robot effect | `data/voice_prompt_robot.pt` |
<!-- END:voices -->

Her mood changes how she delivers a line (pace, volume, pitch), never which
voice she uses. Stage directions like `*stretches*` are acted out, not read
aloud.

### Talking with her

- **Her mouth follows her real voice.** Each line's loudness, taken from the
  audio she actually plays, opens the 2D mouth and drives the 3D head lift
  and glow, so pauses and stressed words show. It runs behind playback by the
  speaker's buffering, so it moves with what you hear.
- **Talk or type, and switch whenever.** Typing in the chat bar stops her
  speech and closes an open mic at once. Typed and spoken turns share one
  conversation, so a tap after typing carries straight on.
- **Cut her off, then say "go on".** What she was in the middle of saying is
  kept for three minutes. "Go on", "sorry, go ahead" or "you were saying?"
  picks the point back up instead of starting over.
- **No dead air.** If the AI hasn't started answering after 2.5 s, she says a
  short "Hmm, let me think." It never enters the conversation history.
  `NIKKI_THINKING_SOUNDS=false` turns it off.
- **She can look at your screen.** "Look at my screen", "what is this
  error?", "help me with this code": she takes one picture of the window
  you're working in and answers about it. Only that window, never her own,
  never saved, and only when you ask. The picture goes to your cloud AI
  model; set `NIKKI_VISION_MODEL` if your chat model can't see images.
  Unprompted looks are off unless `NIKKI_PROACTIVE_VISION=true`.
- **Talk over her.** Start talking while she speaks and she stops within
  about 0.2 s and listens, like a tap. She knows how loud her own voice is
  at every moment and learns how much of it reaches your mic, so she doesn't
  stop herself, even without a headset. What you said while talking over
  her isn't lost: the listen starts from just before you began (default
  microphone only). `NIKKI_VOICE_INTERRUPT=false` turns it off.
- **She smiles back.** While hand or head control has the camera on, a
  smile held for a moment makes her brighten and look at you (a little hop
  once you're friends), at most every two minutes. Nothing is stored.
- **Always on top.** If another program's always-on-top window covers her,
  she goes back on top within two seconds, without taking your keyboard
  focus, and never over a fullscreen game or video.
- **She hears how you sound.** "I'm stressed", "I am so bored", "ugh, it's
  not working" shape her mood and, for 15 minutes, her replies. A feeling
  never swallows a command: "I'm bored, let's play rock paper scissors"
  starts the game.

How it all fits together: [docs/CONVERSATION_VOICE_AUDIT.md](docs/CONVERSATION_VOICE_AUDIT.md).

## Everything you can say and click

The same lists the in-app **Help** window shows (right-click > Help).

<!-- BEGIN:commands -->
### Voice commands

Tap her (or press **Ctrl+Alt+N**) and say any of these.

<details><summary><b>Screen & Vision</b> (4)</summary>

- "look at my screen / what's on my screen"
- "what is this error / explain this error"
- "help me with this code / fix this code"
- "can you see my screen"

</details>

<details><summary><b>Interview Buddy</b> (7)</summary>

- "start interview <topic>  (e.g. 'start a 30 minute senior system design interview')"
- "mock interview / practice interview"
- "what interview topics can I practice"
- "practice my weak topic"
- "revise my last interview"
- "interview stats / my interview progress"
- "stop the interview"

</details>

<details><summary><b>Games</b> (8)</summary>

- "play trivia"
- "word guess / hangman"
- "guess the number"
- "rock paper scissors"
- "hide and seek *"
- "memory cards / simon says *"
- "reaction time *"
- "quick draw / target practice *"

</details>

<details><summary><b>Inside Apps (Notepad, Explorer, VS Code)</b> (5)</summary>

- "what can I click in notepad"
- "click save in notepad"
- "type hello into notepad"
- "replace the text in notepad with hello"
- "inside apps report"

</details>

<details><summary><b>Accessibility Mode</b> (6)</summary>

- "accessibility mode on / off"
- "large target mode on / off"
- "calibration wizard / accessibility wizard"
- "browse to <site> / search <query>"
- "read this page / scroll down / scroll up"
- "click link <name> / open first result / go back"

</details>

<details><summary><b>Gesture Control</b> (7)</summary>

- "start gesture control / stop gesture control"
- "recenter (when the head-steered cursor drifts)"
- "precision mode / precision mode off"
- "make the cursor faster / make the cursor slower"
- "calibrate my eyes"
- "what am I looking at / switch to this window  (with eye tracking on)"
- "move the cursor here / click here  (with eye tracking on)"

</details>

<details><summary><b>Hand Play</b> (2)</summary>

- "start hand play / stop hand play"
- "drag mode / rotate mode / scale mode / animate mode"

</details>

<details><summary><b>Music & Media</b> (5)</summary>

- "play <song>"
- "stop music / pause"
- "next track / previous track"
- "open youtube <search>"
- "open the book <title>"

</details>

<details><summary><b>Info & Web</b> (14)</summary>

- "who is <name>"
- "weather in <place> / what's the weather"
- "time in <place>"
- "news today"
- "gold opportunity / gold price / should I buy gold"
- "translate <word>"
- "define <word>"
- "calculate <sum>"
- "currency <CODE> to <CODE> (e.g. USD to INR)"
- "what's my IP"
- "search <query>"
- "ask nikki <anything>"
- "what time is it at home"
- "where do I live / what am I working on"

</details>

<details><summary><b>Several Steps at Once (with “AI decides every request” on)</b> (4)</summary>

- "open notepad, then snap it to the right"
- "set a timer for 20 minutes and play some focus music"
- "add milk to my to-do list and remind me to buy it at 7 pm"
- "turn the volume down and play some jazz"

</details>

<details><summary><b>Web Tasks (in your open browser)</b> (10)</summary>

- "research <topic> / compare <this> and <that>"
- "go to <site> and <do something> / start a task: <goal>"
- "open the second link / read the other results"
- "what links did you find"
- "go back  (during or just after a web task)"
- "click <thing> / scroll down / search for <words> instead  (while a task runs)"
- "after that research <topic> / instead, research <topic>"
- "pause the task / resume the task / take control"
- "stop the task / what are you doing"
- "stop everything  (or Ctrl+Alt+Shift+X)"

</details>

<details><summary><b>Windows & Browser Tabs</b> (10)</summary>

- "what can we do here"
- "switch to <app> / close <app>"
- "minimize <app> / maximize <app> / restore <app>"
- "snap <app> to the left / right"
- "save the file in <app>"
- "list browser tabs / switch to the <name> tab"
- "open a new tab / close this tab / reopen tab"
- "next tab / previous tab"
- "refresh the page / browser zoom in / zoom out"
- "search this page for <words>"

</details>

<details><summary><b>PC Checks & Tools</b> (8)</summary>

- "wifi status / what's my wifi signal"
- "ping <host> (e.g. ping google.com)"
- "flush dns"
- "system health / health check"
- "search files <pattern> in <directory>"
- "set brightness to <level>"
- "organize downloads"
- "backup <folder>"

</details>

<details><summary><b>System</b> (18)</summary>

- "what time is it / what's the date"
- "battery"
- "cpu or system status"
- "disk space / storage"
- "network status / am I online"
- "what's running / top processes"
- "how long has my computer been on / uptime"
- "full system report"
- "lock the screen"
- "screenshot"
- "take a photo / take a selfie"
- "record my screen / stop recording"
- "volume up / volume down / mute the volume"
- "check for updates / download models"
- "learn my face"
- "read my clipboard"
- "copy <text>"
- "open my email"

</details>

<details><summary><b>Apps & Files</b> (4)</summary>

- "open <app or website>"
- "open downloads / documents / desktop"
- "start my routine"
- "create a new project called <name>"

</details>

<details><summary><b>Developer</b> (6)</summary>

- "git status"
- "run tests"
- "diagnose error"
- "in terminal run <command>"
- "stop terminal"
- "kill <process name> / kill process <PID>"

</details>

<details><summary><b>Reminders & Routine</b> (8)</summary>

- "set a timer for <time>"
- "remind me in <time> to <thing>"
- "remind me every <interval> to <thing>"
- "remind me when I open <app> to <thing>"
- "snooze"
- "my reminders"
- "cancel my reminder about <thing>"
- "I drank water"

</details>

<details><summary><b>Daily Help</b> (8)</summary>

- "brief me (morning briefing)"
- "note this down <text>"
- "add <task> to my to-do list"
- "mark <task> done"
- "show my notes / show my to-do list / open day view"
- "recap my day (evening recap)"
- "took a break"
- "join my meeting / collect the meeting notes"

</details>

<details><summary><b>Plans & Goals</b> (11)</summary>

- "help me plan today"
- "what should I do next"
- "move <task> to tomorrow"
- "my goal is to <goal> / what are my goals / drop my goal of <goal>"
- "I work from 9 to 6 / I take a break every 50 minutes"
- "daily report / weekly review / monthly review"
- "show my dashboard"
- "show suggested tasks / clear the suggested tasks"
- "track project <name> / how is the <name> project going"
- "am I spending too much time on this"
- "stop suggesting that / stop all suggestions / resume suggestions"

</details>

<details><summary><b>Learning</b> (6)</summary>

- "I want to learn <topic>"
- "give me an exercise / I finished the exercise"
- "I covered <subtopic> in <topic>"
- "how is my learning going"
- "what are my learning gaps"
- "pause learning <topic>"

</details>

<details><summary><b>Mood & Privacy</b> (5)</summary>

- "mute / go to sleep"
- "unmute / wake up"
- "focus mode for <time>"
- "guard mode on / off"
- "guard log"

</details>

<details><summary><b>Memory</b> (14)</summary>

- "remember that I like <thing>"
- "what do you remember about me"
- "what do you remember about <topic>"
- "that's wrong, it's <fact>"
- "continue from yesterday"
- "what did I do today / what am I doing right now"
- "forget everything about <topic>"
- "forget what you know about me"
- "what have we done recently"
- "forget this"
- "forget today's memories"
- "clear relationship history"
- "clear habit history"
- "clear all Nikki memory"

</details>

<details><summary><b>Moving Nikki</b> (5)</summary>

- "follow me / stop following me"
- "sit on the window / get down"
- "sit on the chair / stand up"
- "play ball / use your phone"
- "morning routine / evening routine / simulate daily routine"

</details>

<details><summary><b>Just Talking</b> (12)</summary>

- "what can you do"
- "how are you"
- "how is your day"
- "tell me a joke / tell me a fun fact"
- "how is our relationship"
- "what is your name"
- "why did you say that"
- "good morning / afternoon / evening"
- "repeat that"
- "that's all / stop listening"
- "bye"
- "quit / exit"

</details>

### Right-click menu

<details><summary><b>Talking to Nikki</b></summary>

- Open Nikki Hub -- status, chat, devices, AI brain, settings and this help, in one window
- Type to Nikki… -- double-click Nikki or click here to type messages
- Look at my screen -- inspect active window (code, errors, questions)
- In this window… -- quick actions for the app in front of you, like Notepad, a browser or VS Code
- Mute -- stop Nikki listening/speaking
- Stop all tasks -- stops every running task and waiting approval (Ctrl+Alt+Shift+X does the same)
- Ctrl+Alt+N, from any app -- talk without tapping her, or cut her off mid-sentence (change it with NIKKI_TALK_HOTKEY)
- Keep listening after I answer -- after she replies, the mic stays open a few seconds for your next sentence, so one tap carries a back-and-forth; stay quiet or say "that's all" to end it. When she asks you something herself (a reminder, a break), she listens for your answer too
- Help -- this page: everything Nikki can do, searchable
- Today > Day view and notes… -- today's calendar meetings, to-dos, notes, and what Nikki noticed
- Today > How the week went… / Conversation history… -- your week at a glance, and what you both said
- Settings switches -- keep listening, follow cursor, sit on windows and the Hub's switches stay as you set them after a restart
- Settings > Setup and API keys… -- your name, home city, calendar (.ics), AI key, vision model, and privacy switches
- Settings > Feature status… -- see which optional features are configured on

</details>

<details><summary><b>Inside Apps</b></summary>

- Inside Apps submenu -- see what you can click in Notepad, File Explorer or VS Code, have Notepad read aloud, or hear how it's gone, with one click
- Click or type something… -- opens the typing bar for "click save in notepad" or "type hello into notepad"; she always asks before clicking or typing, even when you say it
- Off by default -- turn it on with the "Work inside ..." switch in Setup…, then restart Nikki
- Never: passwords, browsers, sign-in or admin prompts, a window's own Close button, typing over existing text (say "replace"), or Delete-type buttons you didn't name exactly

</details>

<details><summary><b>Accessibility Mode</b></summary>

- Settings > Accessibility Mode -- switch it on, use large targets, or open the Calibration Wizard…
- Calibration Wizard… -- guided 4-step head-cursor recenter, sensitivity presets, large-target test, and eye calibration

</details>

<details><summary><b>Camera & Gestures</b></summary>

- Start/Stop gesture control -- turn your head to steer the cursor, pinch to click/drag, two fingers to scroll
- Start/Stop hand play -- your hand is the mouse (pinch = click); pinch on Nikki to drag, turn, resize, or pose her
- Hand play mode -- pick drag / rotate / scale / animate (or hold a peace sign to switch)
- Hand play shapes (hold still) -- open palm: she waves, fist: cheers, thumbs up: happy, point: a random trick
- Re-enroll face -- redo face-auth enrollment
- Follow cursor -- Nikki walks toward the mouse
- Sit on windows -- Nikki perches on your active window's title bar

</details>

<details><summary><b>Games</b></summary>

- Activities > Games -- start any game with one click instead of saying it
- (same games as the Games voice section above, Close-Friend ones marked *)

</details>

<details><summary><b>Interview Buddy</b></summary>

- Activities > Interview Buddy -- pick a quick/standard interview, a topic, experience level, or type without speaking
- Interview page… -- the live session and your last one, in Nikki Hub

</details>

<details><summary><b>Gold Buying Opportunity</b></summary>

- Gold page… -- rates, trend, buy score and cost calculator in Nikki Hub
- Check gold price and score
- Live rates (24K / 22K / 18K)
- Check target price alert
- Run the hourly gold check

</details>

<details><summary><b>Appearance</b></summary>

- Hide from the desktop -- hide Nikki; show her again from here or from the Hub
- Avatar -- switch Nikki's skin
- Outfit -- hat, bowtie or none
- Size -- small, normal or large
- Walking speed -- slow, normal or fast

</details>

<details><summary><b>Behavior</b></summary>

- Quiet Nikki / Balanced Nikki / Playful Nikki / Very Social Nikki -- how chatty and proactive Nikki is, without changing her personality

</details>

<details><summary><b>Moves</b></summary>

- Sit in my chair / Check my phone / Dance / Sleep / Bow -- she holds the pose for 5 to 10 minutes
- Daily routine -- watch her morning, lunch, afternoon, evening or night, or the whole-day tour
- Physics moves -- jump, samba, stumble and recover, soft or hard landing, balance, turn
- Stand up -- back to normal early

</details>
<!-- END:commands -->

## The desktop pet ([nikki/ui/bubble.py](nikki/ui/bubble.py))

Nikki is a small always-on-top roaming character instead of a console window
-- **the microphone only opens when you start talking to her**: a tap, the
talk hotkey, or the few seconds after she answers you (see Usage). There is
no always-listening loop, so there's no continuous mic-indicator flicker. The
pet itself shows an interaction in progress -- no generic recording or
loading bubble: while listening it leans in with a soft breathing glow
tinted by its mood and live sound waves driven off your actual mic volume;
while thinking it glows warm with a little thought cloud and drifting
sparkles, gently swaying as it works. A matching icon sits in the system
tray.

The rest of the time it's a character, not a static icon:
- **Wanders on its own** between the bottom corners (staying near the bottom
  edges and out of the center of the screen), with the occasional vertical
  patrol straight up one side of the screen or a brief shadow of your cursor
  along the bottom edge -- pick it up any time by dragging it, which cancels
  the current walk; it settles wherever you drop it and waits its normal
  pause before wandering off again.
- **Has a face** -- blinking eyes whose pupils glance toward your actual
  cursor while it's standing still.
- **Has a mood** (happy / curious / sleepy / playful) that drifts every few
  minutes, coloring how fast/far it wanders and what it says.
- **Occasionally says something on its own** (roughly every 8-20 minutes,
  only while idle) -- e.g. "Just enjoying the desktop!", "Might take a
  little nap soon." This is output-only: it never opens the microphone on
  its own. Unprompted speech and the tap-to-talk mic-open are deliberately
  independent, so the "mic only opens when you tap it" guarantee still
  holds.

Still deliberately not implemented (and why):
- **No persistent pathing around windows** -- window-avoidance only nudges
  *target selection*; the pet won't pathfind around a window mid-walk.
  Real pathfinding against a changing window layout is a big, easily-buggy
  feature with little payoff for a pet that mostly hugs screen edges.
- **No hiding behind windows** -- would need z-order juggling per screen
  change; it reads as glitchy more than charming, and is easy to get wrong.
- **No mini-game menu/state machine** -- seven spoken games exist now, but a
  full EMO-style game list (rounds, difficulty, rewards) is a separate
  sizeable feature.
- **Presence scan is detection-only and off by default** -- ambient camera
  use is opt-in by design, and it never runs recognition or stores frames.
- **Notification reactions are opt-in and best-effort** -- see "New in v4" in
  docs/CHANGELOG.md; it's real, but gated behind consent and an optional dependency on
  purpose, not silently active.
- **No LLM brain by default** -- responses are a local rule engine unless
  you turn on the on-device brain (`NIKKI_LLM_BACKEND=local`) or set
  `NIKKI_LLM_API_KEY`, and even then only the unmatched-input fallback and
  the explicit "ask nikki" intent ever reach a model; matched commands stay
  local and predictable.

Right-click the pet (or its tray icon) for Show/Hide, gesture-control
toggle, face re-enrollment, a "Hold a pose (5-10 min)" submenu (Sit /
Dance / Sleep / Bow -- picks that pose and holds it well past the normal
few-second one-shots, instead of the mood/wander cycle picking for it),
and Quit -- so gesture control, face auth, and posing aren't
voice-command-only. A forced pose is meant to be overridable, not a lock:
picking the pet up (drag) cancels it immediately and it goes back to
wandering normally, same as "Back to normal" in that submenu. Tap it, say
your request, wait for it to settle back to idle.

This replaces the original always-listening console loop entirely -- there
is no other entry point anymore.

## Privacy

- **Microphone.** It opens only after a tap, the talk hotkey, or for a few
  seconds after she answers you.
- **Camera.** Every camera feature is opt-in: gesture control, hand play, the
  face gate, the presence scan and the vision games. The presence scan only
  detects whether a face is there. It never recognizes anyone and never
  stores a frame. "Learn my face" feeds each photo into the face model and
  discards it; only the model's learned histograms stay in `data/face_auth/`.
  Inside Nikki the camera has one user at a time, so the presence scan waits
  while a face check or "learn my face" runs.
- **Other apps' volume.** While the mic is open she lowers the volume of apps
  that are playing sound and restores it afterwards (the original levels are
  written to `data/ducked.json` meanwhile, so a crash is undone at the next
  start). She never records or analyzes that audio; she only reads whether an
  app is making sound, as the music sense already does.
- **Daily activity summary.** Opt-in (`NIKKI_ACTIVITY_INSIGHTS`, needs app
  awareness). She keeps, per day, minutes per app and per project (a project
  is a folder name under `NIKKI_PROJECTS_DIR`), how often your focus switched
  and your build results. Window titles are read only to match a project name
  and are never stored or sent; file names and contents are never read.
  "Forget today" and "clear all Nikki memory" delete it.
- **Project tracking.** Only after you say "track project X" (a folder under
  `NIKKI_PROJECTS_DIR`). For that folder she runs read-only git queries: branch,
  how many files changed, the last commit time and subject, and how many
  commits since the docs changed. She never reads diffs, file names or file
  contents. "Stop tracking X" or "clear all Nikki memory" ends it.
- **Suggestions.** She may offer help (a break, a re-plan, meeting prep, a
  stuck-build task, a focus session). For each she keeps only the kind, the
  time, one line of why, and whether you took it, declined it or ignored it,
  in `data/suggestions.jsonl`. Decline a kind twice and she waits a day, three
  times and she waits three. "Stop suggesting that", "stop all suggestions"
  (or `NIKKI_SUGGESTIONS=false`) turn them off; "why did you suggest that"
  tells you why; "clear all Nikki memory" deletes the record.
- **Learning.** Topics exist only when you say "I'm learning X". She keeps the
  topic, which subtopics you marked covered and when, in `data/learning.json`,
  and your own roadmap steps in `data/roadmaps.json`. Interview scores are
  shown as gaps and never become topics by themselves. "Clear all Nikki memory"
  deletes it.
- **Reflection.** "Daily report", "how was my week", "monthly review" and the
  Reflection Dashboard (menu, or "show my dashboard") sum up finished tasks,
  things you told her you completed, goal progress and learning, with time spent
  as context. Telling her "I finished X" with no matching to-do stores X in
  that day's summary even when activity insights are off; "forget today" removes it.
- **Your data stays local.** What she remembers (facts, conversations,
  journal, affection, appearance, her voice) and your optional profile
  (`data/profile.json`) live in `data/` on your machine, and are
  git-ignored. The profile is sent to the AI model you configured as part
  of her reply context, like the rest of her memory -- and nowhere else.
- **The AI brain is optional.** Turn on the on-device model
  (`NIKKI_LLM_BACKEND=local`) or a cloud API key (`NIKKI_LLM_API_KEY`).
  Without either, she runs on a local rule engine. Matched commands never
  go to a model.
- **Inside-app automation** (`NIKKI_UI_AUTOMATION`) is off by default and
  asks before anything risky.

## Project layout: every module

```text
main.py                  launcher (venv handoff, crash supervisor, invokes nikki/main.py)
nikki/
  agent/         desktop & browser task runner, Rust driver, policy, approvals, visual grounding
  ai/            what she thinks, feels and remembers (LLM backends, emotions, memory)
  api/           local loopback HTTP/WebSocket control API (127.0.0.1)
  automation/    voice commands, apps, shortcuts, inside-app automation
  avatar/        how she looks and moves (3D, sprites, the Behavior Director)
  companion/     everyday features (reminders, games, briefings, interview practice)
  core/          event bus, config, state, app_log, crash_reporter, updater, packs
  interaction/   voice in and out (Kokoro/OmniVoice/STT), face gate, hotkey, user controls
  mind/          activity, beliefs, day plan, insights, recall, tasks, suggestions
  perception/    camera, gestures, hand play, OCR, presence, desktop/window sensing
  ui/            the pet window, Nikki Hub, onboarding, splash, overlays, and dialogs
  assets/        sprites, skins, 3D models
native/          Rust desktop automation engine (nikki-ctl, nikki-desktop, nikki-uia)
packaging/       PyInstaller specs, Inno Setup installers, MSIX manifest
scripts/         tools (build, 3D asset pipeline, previews, diagnostics, README updater)
tests/           pytest suite
docs/            design notes, plans, audits, changelog
```

<!-- BEGIN:modules -->
<details><summary><b>nikki/agent/</b> (41 modules)</summary>

| Module | What it does |
|---|---|
| [`adapters.py`](nikki/agent/adapters.py) | What the task runner drives |
| [`agent_common.py`](nikki/agent/agent_common.py) |  |
| [`approvals.py`](nikki/agent/approvals.py) | Approvals for consequential agent actions. |
| [`apps.py`](nikki/agent/apps.py) | App & UI Automation tools for the agent runner (A5) |
| [`browser_undo.py`](nikki/agent/browser_undo.py) |  |
| [`computer_use_agent.py`](nikki/agent/computer_use_agent.py) | Nikki Computer-Use Agent — Fast, local-model-first autonomous desktop assistant. |
| [`control.py`](nikki/agent/control.py) | The one place voice intents and the planner start, pause, resume, stop and ask about agent tasks. |
| [`danger.py`](nikki/agent/danger.py) | Which page elements are consequential to click. |
| [`desktop_orchestrator.py`](nikki/agent/desktop_orchestrator.py) | UFO²-inspired in-process Host/App Orchestrator for Nikki. |
| [`dialog_guard.py`](nikki/agent/dialog_guard.py) | Universal UIA modal/dialog detector (zero app-specific strings). |
| [`early_execution.py`](nikki/agent/early_execution.py) | Advanced autonomous execution primitives (Phase G) |
| [`everyday.py`](nikki/agent/everyday.py) |  |
| [`files.py`](nikki/agent/files.py) | Safe file operations for Nikki's agent |
| [`gateway.py`](nikki/agent/gateway.py) | The one per-action pipeline for agent actions |
| [`goals.py`](nikki/agent/goals.py) |  |
| [`intents.py`](nikki/agent/intents.py) | Voice and typed commands for agent tasks |
| [`live_session.py`](nikki/agent/live_session.py) | Unified Live Computer Session FSM and concise active-operation narration. |
| [`milestones.py`](nikki/agent/milestones.py) | What Nikki says while a web task runs |
| [`model_router.py`](nikki/agent/model_router.py) | Agent S2-inspired hierarchical planning & privacy-first model-tier router (Phase E). |
| [`mouse_motion.py`](nikki/agent/mouse_motion.py) | Smooth, speed-configurable cursor motion with physical mouse override detection. |
| [`net_guard.py`](nikki/agent/net_guard.py) | Where the agent browser may go |
| [`nuace.py`](nikki/agent/nuace.py) | Adaptive task state and evidence. |
| [`nuace_vision.py`](nikki/agent/nuace_vision.py) | Opt-in local image interpretation. |
| [`open_browser.py`](nikki/agent/open_browser.py) |  |
| [`overlay_tools.py`](nikki/agent/overlay_tools.py) | On-screen coaching and text overlay tools for the task agent. |
| [`policy.py`](nikki/agent/policy.py) | Decides what each agent action is and whether it may run, needs the user's OK, or is never allowed. |
| [`policy_file.py`](nikki/agent/policy_file.py) | data/automation_policy.json |
| [`results.py`](nikki/agent/results.py) | Action receipts for the existing agent event log and runner. |
| [`schemas.py`](nikki/agent/schemas.py) | Shapes shared by the task runner, policy, approvals, adapters and verifier. |
| [`search.py`](nikki/agent/search.py) | Where the agent's web searches come from |
| [`session_tracker.py`](nikki/agent/session_tracker.py) | Continuous application, window, and task session tracker for Nikki. |
| [`shell.py`](nikki/agent/shell.py) | Safe, confined shell command classifier and runner for Nikki's agent. |
| [`store.py`](nikki/agent/store.py) | Agent tasks, their action events and approvals, kept in data/nikki.db. |
| [`task_runner.py`](nikki/agent/task_runner.py) | Runs one agent task at a time on its own thread. |
| [`tool_registry.py`](nikki/agent/tool_registry.py) |  |
| [`user_browser.py`](nikki/agent/user_browser.py) | Nikki in the browser window the user has open, read and worked through `RustControlDriver` (`nikki-ctl`) with real mouse and keyboard input, in a tab Nikki opens. |
| [`verifier.py`](nikki/agent/verifier.py) | Checks whether each agent action did what it was meant to, from what the browser or the file system shows afterwards, never from what the model says. |
| [`visual_grounding.py`](nikki/agent/visual_grounding.py) | Hybrid visual grounding & dynamic UI target recovery (Phase D). |
| [`window_guard.py`](nikki/agent/window_guard.py) | Read-only sensitive-window pre-flight guard for desktop agent actions. |
| [`workflow_procedures.py`](nikki/agent/workflow_procedures.py) | OpenAdapt-inspired executable workflow procedures & replay validation (Phase E). |
| [`workflow_store.py`](nikki/agent/workflow_store.py) | Saved multi-step agent workflows persisted in data/nikki.db. |

</details>

<details><summary><b>nikki/ai/</b> (50 modules)</summary>

| Module | What it does |
|---|---|
| [`affection.py`](nikki/ai/affection.py) | Persistent relationship memory |
| [`agenda.py`](nikki/ai/agenda.py) | Agenda |
| [`brain_download.py`](nikki/ai/brain_download.py) | Downloads Nikki's on-device AI brain |
| [`capabilities.py`](nikki/ai/capabilities.py) | What Nikki can do, for the language models, read from the intent registry and the verified phrases in nikki/core/intent_examples.py so a new ability is known to the models as soon as it is registered. |
| [`character.py`](nikki/ai/character.py) | Character Identity. |
| [`character_brain.py`](nikki/ai/character_brain.py) | Character Brain |
| [`cli_brain.py`](nikki/ai/cli_brain.py) | Conversation replies through an AI app the user is already signed in to |
| [`context.py`](nikki/ai/context.py) | Unified desktop context. |
| [`conversation.py`](nikki/ai/conversation.py) | Multi-turn conversation context for Nikki. |
| [`daily_life.py`](nikki/ai/daily_life.py) | Daily-life goal scheduler. |
| [`dialogue_classifier_shadow.py`](nikki/ai/dialogue_classifier_shadow.py) | Read-only shadow-mode logger for Nikki's CPU dialogue-act classifier. |
| [`dialogue_quality.py`](nikki/ai/dialogue_quality.py) | Communication Quality & Anti-Repetition Intelligence. |
| [`emotion_engine.py`](nikki/ai/emotion_engine.py) | The emotion engine |
| [`emotion_rules.py`](nikki/ai/emotion_rules.py) | Declarative event -> emotional-response rules |
| [`emotional_events.py`](nikki/ai/emotional_events.py) | Emotional event engine. |
| [`episodic_memory.py`](nikki/ai/episodic_memory.py) | Episodic memory |
| [`goals.py`](nikki/ai/goals.py) | Autonomous goal registry |
| [`history.py`](nikki/ai/history.py) | What was said, and a running word-frequency count. |
| [`intelligence.py`](nikki/ai/intelligence.py) | Unified Communication Intelligence Layer for Nikki. |
| [`llm.py`](nikki/ai/llm.py) | Optional contextual AI fallback. |
| [`local_brain.py`](nikki/ai/local_brain.py) | Starts, watches and stops the on-device brain (local_llm_server.py) when NIKKI_LLM_BACKEND=local, and tells llm.py whether it's there to talk to. |
| [`local_llm_server.py`](nikki/ai/local_llm_server.py) | Nikki's on-device brain |
| [`memory.py`](nikki/ai/memory.py) | Memory engine |
| [`memory_reconcile.py`](nikki/ai/memory_reconcile.py) |  |
| [`memory_record.py`](nikki/ai/memory_record.py) | Shared memory-record safeguards |
| [`mood_bias.py`](nikki/ai/mood_bias.py) | Needs -> listening-glow tint. |
| [`mood_weighting.py`](nikki/ai/mood_weighting.py) | Context-driven mood engine. |
| [`moods.py`](nikki/ai/moods.py) | The pet's mood vocabulary -- 12 moods (the original four plus eight new ones), each fully described by the data below and mapped onto sprite clips |
| [`needs.py`](nikki/ai/needs.py) | Multi-need pet state. |
| [`ollama_client.py`](nikki/ai/ollama_client.py) | Talks to an Ollama the user runs themselves |
| [`personality.py`](nikki/ai/personality.py) | Birth-chart personality. |
| [`planner.py`](nikki/ai/planner.py) | Nikki AI Planner and Autonomous Tool Execution (Milestone 6). |
| [`preferences.py`](nikki/ai/preferences.py) |  |
| [`provider_auth.py`](nikki/ai/provider_auth.py) | Unified AI provider catalog and auth-status integration for Nikki. |
| [`references.py`](nikki/ai/references.py) |  |
| [`reflection.py`](nikki/ai/reflection.py) | Learning from conversation |
| [`relationship_memory.py`](nikki/ai/relationship_memory.py) | Relationship milestones |
| [`reply_guard.py`](nikki/ai/reply_guard.py) |  |
| [`request_router.py`](nikki/ai/request_router.py) |  |
| [`router.py`](nikki/ai/router.py) |  |
| [`routine.py`](nikki/ai/routine.py) | Daily routine scheduler. |
| [`semantic_memory.py`](nikki/ai/semantic_memory.py) | Semantic memory |
| [`session_journal.py`](nikki/ai/session_journal.py) | Session journal |
| [`smalltalk.py`](nikki/ai/smalltalk.py) | Small talk Nikki can answer without her AI brain. |
| [`social_awareness.py`](nikki/ai/social_awareness.py) | Social awareness / interaction policy |
| [`social_cues.py`](nikki/ai/social_cues.py) | What an utterance means socially -- greeting, thanks, praise, teasing, a request for help, finishing something, saying good night -- independent of which command (if any) it also runs. |
| [`talk_report.py`](nikki/ai/talk_report.py) | How chatty Nikki has been |
| [`threads.py`](nikki/ai/threads.py) | Open threads |
| [`topic.py`](nikki/ai/topic.py) |  |
| [`ui_report.py`](nikki/ai/ui_report.py) | How Nikki's work inside app windows has gone |

</details>

<details><summary><b>nikki/api/</b> (2 modules)</summary>

| Module | What it does |
|---|---|
| [`app.py`](nikki/api/app.py) | FastAPI application and background loopback server for Nikki (B1). |
| [`auth.py`](nikki/api/auth.py) | Per-install bearer token auth for the B1 loopback API. |

</details>

<details><summary><b>nikki/automation/</b> (22 modules)</summary>

| Module | What it does |
|---|---|
| [`active_context.py`](nikki/automation/active_context.py) | Contextual open-window / open-tab search and suggested actions (daily tools). |
| [`ai_routing_eval.py`](nikki/automation/ai_routing_eval.py) |  |
| [`app_launcher.py`](nikki/automation/app_launcher.py) | Open any installed app by spoken name. |
| [`calc.py`](nikki/automation/calc.py) | Safe spoken-arithmetic calculator |
| [`command_intents.py`](nikki/automation/command_intents.py) | Declarative intent definitions and registrations for Nikki commands. |
| [`commands.py`](nikki/automation/commands.py) | Intent dispatch |
| [`conversation_benchmark.py`](nikki/automation/conversation_benchmark.py) |  |
| [`file_goal.py`](nikki/automation/file_goal.py) | Parses natural-language file organization requests (A5) into a FileGoal. |
| [`learning_intents.py`](nikki/automation/learning_intents.py) | Voice commands for learning and career (P8 of docs/NIKKI_INTELLIGENCE_PLAN.md). |
| [`native_dispatch.py`](nikki/automation/native_dispatch.py) |  |
| [`own_browser_actions.py`](nikki/automation/own_browser_actions.py) |  |
| [`planning_intents.py`](nikki/automation/planning_intents.py) | Voice commands for planning (P6 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`quiet.py`](nikki/automation/quiet.py) | "Be quiet" in the ways people actually say it. |
| [`route_preview.py`](nikki/automation/route_preview.py) | Where would this sentence go? |
| [`routing_eval.py`](nikki/automation/routing_eval.py) | Score the router against labelled phrases (tests/fixtures/routing_cases.jsonl). |
| [`silent_mode.py`](nikki/automation/silent_mode.py) |  |
| [`ui_automation.py`](nikki/automation/ui_automation.py) | Seeing and using the controls inside a desktop app's window through Windows UI Automation. |
| [`ui_intents.py`](nikki/automation/ui_intents.py) | Voice intents for working inside app windows |
| [`ui_policy.py`](nikki/automation/ui_policy.py) | What UI automation may touch, and what may leave the machine. |
| [`web_actions.py`](nikki/automation/web_actions.py) | Hands-free web actions in the browser the user has open. |
| [`web_goal.py`](nikki/automation/web_goal.py) | What a web request is asking for, read the way a person would read it. |
| [`window_controller.py`](nikki/automation/window_controller.py) | Targeted Window & Desktop Browser Controller for Nikki. |

</details>

<details><summary><b>nikki/avatar/</b> (16 modules)</summary>

| Module | What it does |
|---|---|
| [`animation_registry.py`](nikki/avatar/animation_registry.py) | Animation registry / audit. |
| [`appearance.py`](nikki/avatar/appearance.py) | User-customizable appearance (avatar/skin, outfit accessory, size, walking speed). |
| [`avatar_3d.py`](nikki/avatar/avatar_3d.py) | Real-time 3D avatar view for Nikki using QtQuick3D and QQuickWidget. |
| [`body_log.py`](nikki/avatar/body_log.py) | Body log (E0 of docs/NIKKI_EMBODIMENT_PLAN.md) |
| [`director.py`](nikki/avatar/director.py) | Behavior Director |
| [`expressions.py`](nikki/avatar/expressions.py) | Mood -> facial expression weights for a 3D model with morph targets. |
| [`make_avatar.py`](nikki/avatar/make_avatar.py) | Procedural avatar generator -- draws brand-new pet characters as full sprite sheets matching the format sprites.py loads (individual 96x104 PNG frames, one per cell, plus a manifest.json with the same fields as the built-in sheet). |
| [`make_classic_rows.py`](nikki/avatar/make_classic_rows.py) |  |
| [`motion.py`](nikki/avatar/motion.py) | How she moves |
| [`performance.py`](nikki/avatar/performance.py) | Nikki Performance Controller |
| [`posture.py`](nikki/avatar/posture.py) | Her feeling in her whole body (E1 of docs/NIKKI_EMBODIMENT_PLAN.md). |
| [`reactions.py`](nikki/avatar/reactions.py) | Generalized reaction registry. |
| [`signature_behaviors.py`](nikki/avatar/signature_behaviors.py) | Signature Character Behaviors |
| [`sprites.py`](nikki/avatar/sprites.py) | Sprite-based character animation, loaded from nikki/assets/sprites/ -- individual PNG frames sliced out of the 8x8 grid in preview.png (see the slicing done during development; empty grid cells were dropped, 51 of 64 cells had content). |
| [`talk_gestures.py`](nikki/avatar/talk_gestures.py) | A talking body (E2 of docs/NIKKI_EMBODIMENT_PLAN.md) |
| [`ui_animation.py`](nikki/avatar/ui_animation.py) | Bubble mixin |

</details>

<details><summary><b>nikki/companion/</b> (18 modules)</summary>

| Module | What it does |
|---|---|
| [`activities.py`](nikki/companion/activities.py) | Idle activities library. |
| [`battery.py`](nikki/companion/battery.py) | Battery commentary |
| [`calendar_ics.py`](nikki/companion/calendar_ics.py) | Read-only iCalendar (.ics / webcal) connection. |
| [`daily.py`](nikki/companion/daily.py) | Daily-help features |
| [`dev_watch.py`](nikki/companion/dev_watch.py) | Dev-workflow delight |
| [`games.py`](nikki/companion/games.py) | Simple voice mini-games. |
| [`gold_opportunity.py`](nikki/companion/gold_opportunity.py) | Gold Buying Opportunity Analysis Module. |
| [`info.py`](nikki/companion/info.py) | Lookups that don't need a browser at all |
| [`interview.py`](nikki/companion/interview.py) | Interview Buddy |
| [`jokes.py`](nikki/companion/jokes.py) | The original joke list had unbalanced quotes/brackets that made it a syntax error waiting to happen (it was never actually wired up to a command). |
| [`meetings.py`](nikki/companion/meetings.py) | Scheduled-meeting tracking and auto-join. |
| [`music_sense.py`](nikki/companion/music_sense.py) | Detects when music/audio is actually playing on the system, via pycaw's audio-session enumeration (Windows only), so the pet can perk up and dance when a song comes on. |
| [`notes.py`](nikki/companion/notes.py) | To-do and notes capture store. |
| [`notifications.py`](nikki/companion/notifications.py) | OS-notification reactions |
| [`reminders.py`](nikki/companion/reminders.py) | Voice reminders/timers |
| [`session_watch.py`](nikki/companion/session_watch.py) | OS session awareness |
| [`special_days.py`](nikki/companion/special_days.py) | Birthday and holiday awareness |
| [`weather_watch.py`](nikki/companion/weather_watch.py) | Weather-driven visuals & ambient reactions -- "opens a tiny umbrella when it's raining" / "wears sunglasses on sunny days" -- built on the same wttr.in fetch nikki/companion/info.py's morning-briefing weather lookup already uses, just polled in the background and classified into a condition Nikki can react to visually, instead of weather only ever being a spoken lookup on request. |

</details>

<details><summary><b>nikki/core/</b> (48 modules)</summary>

| Module | What it does |
|---|---|
| [`app_log.py`](nikki/core/app_log.py) | Always-on, size-capped application log (data/nikki.log). |
| [`audit.py`](nikki/core/audit.py) |  |
| [`bus.py`](nikki/core/bus.py) | App-wide event bus. |
| [`child_env.py`](nikki/core/child_env.py) | The environment Nikki hands to child processes |
| [`command_stance.py`](nikki/core/command_stance.py) |  |
| [`config.py`](nikki/core/config.py) | Cross-platform paths and settings. |
| [`crash_reporter.py`](nikki/core/crash_reporter.py) | Opt-in crash reporting with automatic scrubbing. |
| [`day_replay.py`](nikki/core/day_replay.py) | Check a real day of Nikki's behaviour, and replay it through today's code. |
| [`db.py`](nikki/core/db.py) |  |
| [`db_recovery.py`](nikki/core/db_recovery.py) |  |
| [`debug_log.py`](nikki/core/debug_log.py) | Phase 0 (Character 2.0 plan) instrumentation |
| [`default_browser.py`](nikki/core/default_browser.py) |  |
| [`deps_check.py`](nikki/core/deps_check.py) | Checks every dependency Nikki downloads, and fetches what is missing. |
| [`diagnostics.py`](nikki/core/diagnostics.py) | Secure, size-bounded diagnostic bundle export (P7-R3-03). |
| [`env_file.py`](nikki/core/env_file.py) | Reading and updating the user's .env without disturbing it |
| [`fetch.py`](nikki/core/fetch.py) | One way to download a file |
| [`guard.py`](nikki/core/guard.py) | EMO-style guard/watch mode. |
| [`health_notifications.py`](nikki/core/health_notifications.py) | Background component failure, degraded-state, and recovery notifications (P7-R3-05). |
| [`http_pool.py`](nikki/core/http_pool.py) | Bounded, thread-safe requests.Session pool keyed by host/origin. |
| [`install_check.py`](nikki/core/install_check.py) | `Nikki --self-check` |
| [`intent_examples.py`](nikki/core/intent_examples.py) | For every intent Nikki has, a way a person would actually ask for it, checked by tests/test_every_intent.py to route to that intent. |
| [`intents.py`](nikki/core/intents.py) | One intent language |
| [`keystore.py`](nikki/core/keystore.py) | Keeps secrets (LLM API key, passphrase, audit HMAC keys, API tokens) out of plaintext .env. |
| [`language.py`](nikki/core/language.py) | Which languages Nikki listens for, and which language a line is in. |
| [`latency.py`](nikki/core/latency.py) | How long each stage of a spoken turn takes, for the debug HUD. |
| [`lifecycle.py`](nikki/core/lifecycle.py) | Process-local health snapshots. |
| [`memory_fts.py`](nikki/core/memory_fts.py) | Optional derived indexes. |
| [`model_downloader.py`](nikki/core/model_downloader.py) | GUI-friendly Model Downloader for zero-terminal first-run setup. |
| [`orchestrator.py`](nikki/core/orchestrator.py) | The Companion Orchestrator |
| [`packs.py`](nikki/core/packs.py) | Optional add-ons that are downloaded the first time a feature needs them, so the installer stays small and a low-RAM PC never carries what it never uses. |
| [`permissions.py`](nikki/core/permissions.py) | Windows OS permissions and user privacy access controls for Nikki. |
| [`power.py`](nikki/core/power.py) | Full CPU speed for the camera loops, despite Windows power throttling. |
| [`profile.py`](nikki/core/profile.py) | Who the user is |
| [`redact.py`](nikki/core/redact.py) | Recognise secret environment variables and scrub their current values from text. |
| [`resource_monitor.py`](nikki/core/resource_monitor.py) | Lightweight live CPU and RAM monitoring (P7-R3-04). |
| [`resources.py`](nikki/core/resources.py) | How much machine there is, as one answer everything heavy can ask. |
| [`save.py`](nikki/core/save.py) | Unified save helpers. |
| [`settings.py`](nikki/core/settings.py) | The registry of every NIKKI_* setting |
| [`setup_downloads.py`](nikki/core/setup_downloads.py) | What Nikki can download during setup, and the one background queue that fetches it. |
| [`single_instance.py`](nikki/core/single_instance.py) | Single-instance guard. |
| [`speech_arbiter.py`](nikki/core/speech_arbiter.py) | Unified Speak-or-Not Arbiter |
| [`state.py`](nikki/core/state.py) | Unified pet state. |
| [`state_machine.py`](nikki/core/state_machine.py) | Formal state/priority system for the Bubble's status field. |
| [`supervisor.py`](nikki/core/supervisor.py) |  |
| [`updater.py`](nikki/core/updater.py) | Auto-update checker, verified installer downloader, and update safety net. |
| [`version.py`](nikki/core/version.py) | Application version metadata and semantic version comparison. |
| [`warmup_scheduler.py`](nikki/core/warmup_scheduler.py) | Small, thread-safe, cancellable staged warm-up scheduler. |
| [`windows_privacy.py`](nikki/core/windows_privacy.py) | Windows' own privacy switches for the microphone and camera. |

</details>

<details><summary><b>nikki/interaction/</b> (19 modules)</summary>

| Module | What it does |
|---|---|
| [`audio_duck.py`](nikki/interaction/audio_duck.py) | Turn other apps' sound down while Nikki listens. |
| [`audio_lock.py`](nikki/interaction/audio_lock.py) |  |
| [`face_auth.py`](nikki/interaction/face_auth.py) | Face-based access gate -- and now, face-based identification. |
| [`flac_audio.py`](nikki/interaction/flac_audio.py) | FLAC without the external `flac` program. |
| [`follow_up.py`](nikki/interaction/follow_up.py) | Keep the conversation going |
| [`kill_hotkey.py`](nikki/interaction/kill_hotkey.py) | Instant kill-switch |
| [`kokoro_voice.py`](nikki/interaction/kokoro_voice.py) | Nikki's default voice -- Kokoro-82M, a small neural TTS model (Apache-2.0) run through ONNX Runtime on the CPU, with no torch and no GPU. |
| [`light_voice.py`](nikki/interaction/light_voice.py) | A light voice |
| [`speech_choices.py`](nikki/interaction/speech_choices.py) | Local, side-effect-free interpretation of alternative transcripts. |
| [`speech_model.py`](nikki/interaction/speech_model.py) | The offline speech-recognition model's files |
| [`streaming_stt.py`](nikki/interaction/streaming_stt.py) | Streaming clause-level speech listener (early-start + live mid-task interrupts). |
| [`stt.py`](nikki/interaction/stt.py) | Speech-to-text. |
| [`stt_filter.py`](nikki/interaction/stt_filter.py) | Drop what Whisper invents from background sound. |
| [`system_control.py`](nikki/interaction/system_control.py) | OS-level utility commands |
| [`talk_hotkey.py`](nikki/interaction/talk_hotkey.py) | Talk from anywhere |
| [`tts.py`](nikki/interaction/tts.py) | Text-to-speech. |
| [`user_controls.py`](nikki/interaction/user_controls.py) | User Experience Controls |
| [`voice_delivery.py`](nikki/interaction/voice_delivery.py) | Voice delivery |
| [`voice_interrupt.py`](nikki/interaction/voice_interrupt.py) | Voice-triggered interrupt (on by default; NIKKI_VOICE_INTERRUPT=false turns it off) |

</details>

<details><summary><b>nikki/mind/</b> (20 modules)</summary>

| Module | What it does |
|---|---|
| [`activity.py`](nikki/mind/activity.py) | Activity segments (P2.1 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`beliefs.py`](nikki/mind/beliefs.py) | Beliefs (P3.1 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`day_plan.py`](nikki/mind/day_plan.py) | The day plan (P6.4 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`day_recap.py`](nikki/mind/day_recap.py) |  |
| [`decide.py`](nikki/mind/decide.py) | Recommendations (P6.8 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`digests.py`](nikki/mind/digests.py) | Daily digests (P2.5 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`embed.py`](nikki/mind/embed.py) | Fuzzy recall vectors (P4.5 of docs/NIKKI_INTELLIGENCE_PLAN.md). |
| [`embed_model.py`](nikki/mind/embed_model.py) | A real sentence-embedding model for memory recall (replaces the hashed matcher in embed.py when it is installed). |
| [`forgetting.py`](nikki/mind/forgetting.py) |  |
| [`insights.py`](nikki/mind/insights.py) | Roll-ups over days (P6.7, P9 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`learning.py`](nikki/mind/learning.py) | Learning & career (P8 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`projects.py`](nikki/mind/projects.py) | Project intelligence (P5 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`recall.py`](nikki/mind/recall.py) | Contextual recall (P4 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`situation.py`](nikki/mind/situation.py) | The situation model (P3.2 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`suggestions.py`](nikki/mind/suggestions.py) | Suggestions (P7 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`tasks.py`](nikki/mind/tasks.py) | Tasks (P6.1 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`triggers.py`](nikki/mind/triggers.py) | When Nikki may offer help (P7.2 of docs/NIKKI_INTELLIGENCE_PLAN.md). |
| [`user_goals.py`](nikki/mind/user_goals.py) | The user's own goals (P6.2 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`work_prefs.py`](nikki/mind/work_prefs.py) | Working preferences (P6.3 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`work_state.py`](nikki/mind/work_state.py) | Work-state continuity (R7) |

</details>

<details><summary><b>nikki/perception/</b> (33 modules)</summary>

| Module | What it does |
|---|---|
| [`accessibility.py`](nikki/perception/accessibility.py) | Accessibility Mode settings, large-target scaling, and cursor/web helpers. |
| [`aircursor_settings.py`](nikki/perception/aircursor_settings.py) | Settings and interaction parameters for Camera-based AirCursor hands-free control. |
| [`audio_level.py`](nikki/perception/audio_level.py) | Live microphone amplitude meter, used only to drive the bubble's waveform animation while listening -- it has nothing to do with speech recognition itself. |
| [`camera.py`](nikki/perception/camera.py) | One place to open the configured camera (NIKKI_CAMERA_INDEX, NIKKI_CAMERA_BACKEND) -- face_auth.py, presence.py, gestures.py, and vision_games.py all open a camera and should all respect the same settings instead of each hardcoding cv2.VideoCapture(0). |
| [`camera_probe.py`](nikki/perception/camera_probe.py) | Dev utility |
| [`capture.py`](nikki/perception/capture.py) | Unified fast screen/window capture with WGC / DXcam -> mss -> PIL.ImageGrab fallback. |
| [`cursor_dwell.py`](nikki/perception/cursor_dwell.py) | Dwell click controller for head-steered OS mouse cursor. |
| [`cursor_play.py`](nikki/perception/cursor_play.py) | Telling playing-with-her apart from the cursor just passing by. |
| [`desktop_scene.py`](nikki/perception/desktop_scene.py) | Unified, coordinate-backed observation of the active Windows desktop. |
| [`dpi.py`](nikki/perception/dpi.py) | Windows reports window rectangles in physical pixels; Qt places widgets in logical ones. |
| [`face_expression.py`](nikki/perception/face_expression.py) | Your facial expression, from the FaceMesh landmarks the camera loop already computes every frame (gestures.py) -- no extra camera, model or cost. |
| [`fusion.py`](nikki/perception/fusion.py) | Multimodal fusion |
| [`gesture_confidence.py`](nikki/perception/gesture_confidence.py) | Unified 0-1 gesture confidence score, blending three signals that today are each handled ad hoc, per gesture type, in gestures.py |
| [`gesture_event.py`](nikki/perception/gesture_event.py) | Normalized, cross-source gesture snapshot, published on the EventBus as "gesture_event" -- the common shape every input source (hand, head, eye) that wants to drive a discrete action funnels through, so a consumer (a future gesture-fusion/intent engine, logging, avatar reactions) can react to "a click happened" without caring whether it came from a hand pinch, a future head nod, or a future gaze+pinch combo. |
| [`gesture_state.py`](nikki/perception/gesture_state.py) | Generic gesture lifecycle state machine |
| [`gesture_tuning.py`](nikki/perception/gesture_tuning.py) | Per-user gesture sensitivity |
| [`gestures.py`](nikki/perception/gestures.py) | Head-steered mouse control, with hand gestures for clicks, via MediaPipe FaceMesh + Hand landmarks + pyautogui. |
| [`hand_frame.py`](nikki/perception/hand_frame.py) | Normalized hand-tracking snapshot, published on the EventBus as "hand_frame" -- the boundary between MediaPipe's raw API and everything else in Nikki that wants to react to a hand. |
| [`hand_play.py`](nikki/perception/hand_play.py) | Hand play |
| [`head_motion_history.py`](nikki/perception/head_motion_history.py) | Gesture-agnostic temporal head-motion tracking |
| [`head_pose.py`](nikki/perception/head_pose.py) | Head pose (yaw/pitch/roll, in degrees) extracted from the SAME MediaPipe FaceMesh landmarks gestures.py's _run already computes every frame for head-steered cursor control -- this module does not open its own FaceMesh session or camera; callers pass in the landmark list _run already has. |
| [`icon_targets.py`](nikki/perception/icon_targets.py) | Desktop-icon peek/hide wander targets. |
| [`mouth_gesture.py`](nikki/perception/mouth_gesture.py) | Mouth opening gesture detector for hands-free computer control. |
| [`ocr.py`](nikki/perception/ocr.py) | Local offline Windows screen OCR via WinRT OcrEngine (in-process or PowerShell fallback). |
| [`os_pointer.py`](nikki/perception/os_pointer.py) |  |
| [`presence.py`](nikki/perception/presence.py) | Ambient room-presence detection |
| [`proactive_vision.py`](nikki/perception/proactive_vision.py) | Seeing your screen. |
| [`screen_inspector.py`](nikki/perception/screen_inspector.py) | Structural screen inspection using Windows APIs and UI Automation. |
| [`vision_games.py`](nikki/perception/vision_games.py) | Camera-based gesture reading for Rock Paper Scissors and Quick Draw -- reuses the same MediaPipe Hands + cv2 pattern as nikki/perception/gestures.py (hand- gesture mouse control), just classifying a static hand SHAPE per frame instead of tracking fingertip position for cursor movement. |
| [`win32_windows.py`](nikki/perception/win32_windows.py) | Shared win32gui window enumeration -- window_avoid.py and window_watch.py each used to hand-roll their own EnumWindows callback with identical filtering (visible, non-minimized, not our own process, not the desktop/ taskbar shell); this is that one implementation, reused by both instead of duplicated. |
| [`window_avoid.py`](nikki/perception/window_avoid.py) | Window-avoidance for wander targeting, via win32gui (Windows only). |
| [`window_watch.py`](nikki/perception/window_watch.py) | Window-move detection. |
| [`yolo_controls.py`](nikki/perception/yolo_controls.py) | Optional local YOLO detection for visually rendered desktop controls. |

</details>

<details><summary><b>nikki/ui/</b> (51 modules)</summary>

| Module | What it does |
|---|---|
| [`bubble.py`](nikki/ui/bubble.py) | Floating desktop pet and voice entry point. |
| [`theme.py`](nikki/ui/theme.py) | Design tokens |
| [`ui_accessibility_wizard.py`](nikki/ui/ui_accessibility_wizard.py) | Accessibility Mode Calibration Wizard. |
| [`ui_agenda.py`](nikki/ui/ui_agenda.py) | Bubble mixin |
| [`ui_agent_approval.py`](nikki/ui/ui_agent_approval.py) | The approval card for a consequential agent step. |
| [`ui_agent_mcp_settings.py`](nikki/ui/ui_agent_mcp_settings.py) | Advanced Agent and MCP configuration for the Nikki Hub. |
| [`ui_agent_tasks.py`](nikki/ui/ui_agent_tasks.py) | Hub › Tasks |
| [`ui_app_window.py`](nikki/ui/ui_app_window.py) | Nikki App Layer |
| [`ui_avatar_3d.py`](nikki/ui/ui_avatar_3d.py) | Bubble mixin |
| [`ui_buadive_providers.py`](nikki/ui/ui_buadive_providers.py) | Thin UI compatibility wrapper re-exporting `nikki.ai.provider_auth`. |
| [`ui_chat_bar.py`](nikki/ui/ui_chat_bar.py) | Quick floating chat input bar for Nikki -- lets users communicate by typing seamlessly alongside or instead of voice, with optional keep-open mode and a one-click voice toggle to switch between typing and speaking mid-session. |
| [`ui_coaching_overlay.py`](nikki/ui/ui_coaching_overlay.py) | Click-through transparent desktop Coaching & Text Overlay (Skydive UX). |
| [`ui_confirmation_dialog.py`](nikki/ui/ui_confirmation_dialog.py) | Interactive UI Confirmation Dialog for High-Risk MCP Operations in Nikki. |
| [`ui_dashboard.py`](nikki/ui/ui_dashboard.py) | Reflection (P9.2 of docs/NIKKI_INTELLIGENCE_PLAN.md) |
| [`ui_day_view.py`](nikki/ui/ui_day_view.py) | The data behind the Today page of Nikki Hub (ui_hub_pages.TodayPage) |
| [`ui_debug_hud.py`](nikki/ui/ui_debug_hud.py) | DebugHUD widget (Character 2.0 Phase 14) |
| [`ui_director.py`](nikki/ui/ui_director.py) | Bubble mixin |
| [`ui_drag.py`](nikki/ui/ui_drag.py) | Bubble mixin |
| [`ui_emotion.py`](nikki/ui/ui_emotion.py) | Bubble mixin |
| [`ui_gaze_calibration.py`](nikki/ui/ui_gaze_calibration.py) | Gaze calibration overlay |
| [`ui_hand_play.py`](nikki/ui/ui_hand_play.py) | Bubble mixin |
| [`ui_hub_brain.py`](nikki/ui/ui_hub_brain.py) | The Hub's AI Brain page styled after BUA Dive's Settings UI |
| [`ui_hub_chat.py`](nikki/ui/ui_hub_chat.py) | The Hub's Chat page |
| [`ui_hub_devices.py`](nikki/ui/ui_hub_devices.py) | The Hub's Devices page |
| [`ui_hub_help.py`](nikki/ui/ui_hub_help.py) |  |
| [`ui_hub_menu.py`](nikki/ui/ui_hub_menu.py) |  |
| [`ui_hub_pages.py`](nikki/ui/ui_hub_pages.py) | Hub pages that used to be windows of their own |
| [`ui_hub_routing.py`](nikki/ui/ui_hub_routing.py) |  |
| [`ui_hub_runtime.py`](nikki/ui/ui_hub_runtime.py) |  |
| [`ui_hub_shell.py`](nikki/ui/ui_hub_shell.py) |  |
| [`ui_interview_dashboard.py`](nikki/ui/ui_interview_dashboard.py) | The Interview page of Nikki Hub |
| [`ui_logo.py`](nikki/ui/ui_logo.py) |  |
| [`ui_material.py`](nikki/ui/ui_material.py) |  |
| [`ui_menu.py`](nikki/ui/ui_menu.py) | Bubble mixin |
| [`ui_menu_icons.py`](nikki/ui/ui_menu_icons.py) |  |
| [`ui_model_downloader.py`](nikki/ui/ui_model_downloader.py) | GUI Model Downloader dialog — zero-terminal voice & speech setup. |
| [`ui_onboarding.py`](nikki/ui/ui_onboarding.py) | First-run setup |
| [`ui_packs.py`](nikki/ui/ui_packs.py) | Asks before downloading an optional add-on (nikki/core/packs.py), fetches it off the UI thread with toasts for progress, then runs what the user asked for. |
| [`ui_perch.py`](nikki/ui/ui_perch.py) | Bubble mixin |
| [`ui_permissions_dialog.py`](nikki/ui/ui_permissions_dialog.py) | Windows OS Permission & Consent Dialog for Nikki. |
| [`ui_polish.py`](nikki/ui/ui_polish.py) | Two Qt pitfalls fixed in one place for every Nikki window. |
| [`ui_reactions.py`](nikki/ui/ui_reactions.py) | Bubble mixin |
| [`ui_rows.py`](nikki/ui/ui_rows.py) |  |
| [`ui_setup.py`](nikki/ui/ui_setup.py) | First-run setup |
| [`ui_shared.py`](nikki/ui/ui_shared.py) | Cross-cutting constants + helpers shared by the Bubble's mixin modules (kept here rather than duplicated so each mixin file that needs one of these imports the same single source of truth). |
| [`ui_speech.py`](nikki/ui/ui_speech.py) | SpeechBubble widget + the Bubble speech/idle-remark behavior (quips, fidgets, the floating text balloon) -- split out of ui.py verbatim. |
| [`ui_splash.py`](nikki/ui/ui_splash.py) | The card that shows while Nikki starts, so a launch never looks like nothing happened |
| [`ui_step_aside.py`](nikki/ui/ui_step_aside.py) | Bubble mixin |
| [`ui_task_chip.py`](nikki/ui/ui_task_chip.py) | Floating Skydive Live Control HUD (upgraded TaskChip). |
| [`ui_toast.py`](nikki/ui/ui_toast.py) | Short notes at the bottom of the screen, like an Android snackbar |
| [`ui_wander.py`](nikki/ui/ui_wander.py) | Bubble mixin |

</details>
<!-- END:modules -->

**Scripts** (`scripts/`):

| Script | What it's for |
|---|---|
| `preview_3d.py` / `scripts/preview_3d.bat` | test window for every installed 3D model and action |
| `retarget_michelle_clips.py` | rebuilds Michelle's clips from X Bot, her in-place samba, and `Michelle.qml` |
| `blend_3d_models.py` | rebuilds the crossfading `*Blend.qml` models (clip endings, head look, tempo) |
| `update_readme_reference.py` | regenerates this README's reference tables from the code |
| `nikki_girl_preview.py` / `scripts/start_girl_preview.bat` | 2D turnaround preview (needs the local-only art) |
| `mic_check.py`, `menu_check.py`, `gesture_diagnostics.py`, `watch_gesture_events.py` | hardware and gesture diagnostics |
| `talk_report.py`, `ui_report.py`, `ui_model_session.py` | reports on chattiness and inside-app automation |

## Development

```bash
python -m pytest -q                              # the whole suite (no camera, mic, network or GPU needed)
python scripts/update_readme_reference.py        # after changing commands, actions, modes, voices or modules
python scripts/retarget_michelle_clips.py        # after changing Michelle's clips (also rebuilds MichelleBlend.qml)
python scripts/blend_3d_models.py                # after changing any model's QML or clip endings
python scripts/make_michelle_sit.py              # rebuild Michelle's seated clips (sit, sit_sleep)
python scripts/render_avatar.py michelle sit --out <dir> --compact   # one off-screen PNG per run, to check a pose
python scripts/replay_day.py [YYYY-MM-DD] [--strict]   # check a day's journal for behaviour problems and replay it
```

Tests run without the voice model, the network or your real input devices.
The test setup stubs them, so they're fast and deterministic.

### Error Logging & Diagnostics

Caught broad exceptions and uncaught `sys`, `threading`, `asyncio`, and Qt
errors are redacted and written to `data/nikki.log` and printed to `stderr`
as `[Nikki ERROR] <module>:<line>: <Type>: <message>`. Set
`NIKKI_ERROR_PRINTS=false` in `.env` (or your environment) to quiet console
output while keeping `data/nikki.log`.

## Known limitations

- `who_is`/`time_in` scrape Google's search-result snippet HTML by CSS class
  name, same as the original. Google changes these classes without notice,
  so these two can silently start returning nothing. They're small,
  isolated functions in [nikki/companion/info.py](nikki/companion/info.py) if you want to swap
  in a proper API later.
- Speech recognition uses `SpeechRecognition`'s free Google Web Speech API by
  default, which needs network access and has informal rate limits. Google
  also gives alternative readings and a confidence: when it is unsure, Nikki
  prefers the reading that fits the conversation topic or a name she knows,
  and asks you to repeat instead of acting on a shaky transcript. Someone who
  also listens for Hindi or Telugu is heard as Indian English (`en-IN`);
  `NIKKI_STT_GOOGLE_LOCALE` overrides it. `NIKKI_STT_BACKEND=whisper` runs
  `faster-whisper` on your PC instead (`base.en` on the CPU, `tiny.en` on a
  low-memory PC, a one-time 75-150 MB download; `NIKKI_STT_DEVICE=cuda` uses
  an NVIDIA GPU) so nothing you say leaves the machine.

## License and credits

Nikki's code and documentation are released under the [MIT License](LICENSE),
copyright (c) 2026 giribabu22. The bundled 3D models come from the three.js
examples (the robot by Tomas Laulhe, CC0; Michelle and X Bot from Mixamo) and
keep their own terms. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md),
which also lists what's downloaded at runtime (Kokoro or OmniVoice voice weights, Python
packages).

Nikki began as a rewrite of an older console assistant (`assistant_Nikki.py`).
[docs/CHANGELOG.md](docs/CHANGELOG.md) tells the story from there.
