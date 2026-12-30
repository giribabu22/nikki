# Nikki Launch & Release Checklist

Use this checklist when preparing a public release, configuring GitHub repository metadata, and sharing Nikki across developer and accessibility communities.

---

## 1. GitHub Repository Topics (Ready to Copy)

Add these topics under **Settings → General → Topics** (or the gear icon on the repo home page):

```text
desktop-companion ai-assistant voice-assistant python pyside6 qt3d kokoro-tts faster-whisper local-llm accessibility windows 3d-avatar privacy-first
```

Recommended GitHub **About** description:

> Private 3D AI desktop companion for Windows — local CPU voice (Kokoro + faster-whisper), tap-to-talk, hands-free Accessibility Mode, and Interview Buddy.

---

## 2. Release Checklist (`scripts/build_package.py` + `.github/workflows/build.yml`)

### Pre-Release Verification (Local)

1. Ensure `main` is clean and CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) is green:
   ```bash
   ruff check .
   python -m pytest
   ```
2. Validate packaging specs, MSIX manifest XML, GPL exclusions (`phonemizer`, `espeakng_loader`), restricted 3D asset filters (`michelle`, `clonex`, `mira`), and required bundle files:
   ```bash
   python scripts/build_package.py --format check
   ```
   *(Verified locally: `Packaging spec, MSIX manifest, Inno script, and bundle inputs validated.`)*
3. Verify `version` in [`pyproject.toml`](../pyproject.toml) and [`docs/CHANGELOG.md`](CHANGELOG.md) match the target release tag (e.g. `v4.0.0`).
4. Verify README reference tables are up to date:
   ```bash
   python scripts/update_readme_reference.py --check
   ```

### Triggering the Release Build

[`.github/workflows/build.yml`](../.github/workflows/build.yml) runs on `v*` tag pushes and `workflow_dispatch`:

- **`build-ubuntu`** (`ubuntu-latest`): builds `.tar.gz` and `.deb` (`--slim` by default on tags)
- **`build-macos`** (`macos-latest`): builds `.dmg` and `.zip` (`--slim` by default on tags)
- **`build-windows`** (`windows-latest`): builds portable `.zip` (`--slim` by default on tags)
- **`release`** (runs on `refs/tags/v*` after all three build jobs succeed): downloads all artifacts and creates a GitHub Release via `softprops/action-gh-release@v2` with auto-generated release notes.

Steps to cut a release:

1. Optional dry-run before tagging: run **Actions → Build Release Packages → Run workflow** (`slim: true`).
2. Tag and push:
   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```
3. Watch all 4 jobs (`build-ubuntu`, `build-macos`, `build-windows`, `release`) in GitHub Actions.
4. Download and smoke-test the Windows portable `.zip` (extract, launch `nikki.exe`, verify first-run setup + Kokoro voice download).
5. Edit the GitHub Release notes to highlight key changes, SHA-256 checksums (if publishing auto-update manifest), and link to `README.md`.

*(Optional local Windows installer/MSIX builds: `python scripts/build_package.py --format inno --slim` or `--format msix`.)*

---

## 3. Tailored Launch Copy

### Hacker News — Show HN

**Title:**
> Show HN: Nikki – A local-first 3D desktop companion in Python (CPU voice, no GPU)

**Body:**
> Hi HN, I built Nikki, an open-source (MIT) 3D/2D desktop companion for Windows written in Python 3.11 and PySide6/Qt3D.
>
> Instead of an always-listening loop or a cloud-only wrapper, Nikki is tap-to-talk (click or Ctrl+Alt+N) and runs speech-to-text (`faster-whisper`) and text-to-speech (`Kokoro` via `onnxruntime`) locally on the CPU—no GPU required.
>
> A few architectural details that might be interesting:
> - **Unified Behavior Director:** One state/behavior engine coordinates idle wandering, mood, gaze, and conversation so actions blend instead of firing random timers.
> - **Privacy by default:** All memory, journals, and profiles stay locally in `data/`. Neural memory recall runs on `onnxruntime`. An LLM brain is optional (supports on-device LiteRT-LM or an API key).
> - **Accessibility Mode:** Includes a Calibration Wizard, head-cursor steering, 5-point eye-gaze calibration, Large-Target Mode (enlarged UI + injected CSS hit padding), and hands-free voice web browsing.
> - **Opt-in Browser Agent & Interview Buddy:** Works in the browser you have open, through a Rust engine, with explicit confirmation gates before submitting, buying, or changing settings.
>
> Repo: https://github.com/giribabu22/nikki
> Happy to answer questions about Qt3D character blending, CPU TTS latency, or packaging with PyInstaller.

---

### Reddit — r/LocalLLaMA

**Title:**
> Nikki v4: Open-source 3D desktop companion with local CPU voice (Kokoro + faster-whisper), onnxruntime memory, and optional on-device LLM

**Body:**
> I've been building **Nikki**, an MIT-licensed 3D desktop companion for Windows that runs its core voice and memory stack locally without needing a GPU:
>
> - **STT:** `faster-whisper` on CPU (`base.en` / `tiny.en`, with optional `NIKKI_STT_DEVICE=cuda`)
> - **TTS:** Kokoro on CPU via `onnxruntime` (~340 MB one-time download; optional `hq-voice` extra for OmniVoice)
> - **Memory:** Local neural memory recall on `onnxruntime` + local JSON storage in `data/`
> - **Brain:** Completely optional—works offline for companion tasks/mini-games, or connect an on-device model via `NIKKI_LLM_BACKEND=local` (`litert-lm` extra) or your own API key
> - **Tap-to-talk:** No always-listening mic loop (click or `Ctrl+Alt+N`), plus automatic audio ducking of other apps while listening
>
> GitHub: https://github.com/giribabu22/nikki
>
> Would love feedback from folks running local voice pipelines on CPU vs. GPU!

---

### Reddit — r/Python

**Title:**
> I built Nikki: a 3D desktop companion in Python 3.11 + PySide6 with CPU voice, Rust-driven browser tasks, and deterministic pytest stubs

**Body:**
> Sharing **Nikki**, an MIT-licensed desktop companion built in Python 3.11:
>
> - **UI & 3D:** `PySide6` + Qt3D with blended 3D avatar animations (or 2D sprite fallback)
> - **Voice:** `faster-whisper` + `Kokoro` (`onnxruntime`), `sounddevice`, and `pycaw` audio ducking on Windows
> - **Testing:** Full `pytest` suite (`QT_QPA_PLATFORM=offscreen`) with stubbed mic, camera, network, and voice models so CI runs fast on `windows-latest`
> - **Packaging:** `scripts/build_package.py` + GitHub Actions matrix for Windows `.zip`, Ubuntu `.deb`/`.tar.gz`, and macOS `.dmg`/`.zip` (with automated spec checks to keep GPL-3.0 runtime deps out of distributed bundles)
>
> Repo: https://github.com/giribabu22/nikki
> Curious what people think of the PySide6 + Qt3D setup and packaging workflow.

---

### Reddit — r/accessibility

**Title:**
> Nikki (free, open-source): Hands-free Accessibility Mode for Windows with head-cursor steering, large-target mode, and voice web browsing

**Body:**
> Hi everyone, I'm the developer of **Nikki**, a free, MIT-licensed desktop companion for Windows that includes a dedicated **Accessibility Mode** designed for hands-free control and browsing:
>
> - **Calibration Wizard:** Guides you through enabling Accessibility Mode, recentering head-cursor steering, choosing a steadiness preset (`Steady` / `Balanced` / `Fast`), verifying a large-target hit, and optional 5-point eye-gaze calibration.
> - **Large-Target Mode:** Enlarges calibration targets, speech-bubble text, and injects CSS hit-padding and focus rings onto clickable web links and buttons.
> - **Hands-Free Voice Browsing:** Navigate without touching a mouse (*"browse to wikipedia.org"*, *"search ..."*, *"scroll down"*, *"read this page"*, *"click link ..."*, *"open first result"*, *"go back"*).
> - **Privacy-first:** Speech recognition and voice run locally on your CPU, and everything stays on your machine.
>
> Repo & setup instructions: https://github.com/giribabu22/nikki
> If you try Accessibility Mode, I'd genuinely appreciate any feedback on target sizing, steadiness presets, or voice navigation commands.

---

### X / Twitter

**Post:**
> Meet **Nikki** — an open-source 3D desktop companion for Windows.
>
> - Tap-to-talk (`Ctrl+Alt+N`), never always-listening
> - Local CPU voice (`Kokoro` + `faster-whisper`, no GPU needed)
> - Hands-free Accessibility Mode (head-cursor + Large-Target Mode + voice browsing)
> - Voice-driven Interview Buddy & opt-in browser tasks
> - MIT licensed, local-first privacy
>
> GitHub: https://github.com/giribabu22/nikki
> #Python #OpenSource #LocalAI #Accessibility

*(Attach `docs/media/social_preview.png` or `docs/media/nikki_demo.gif` from the repo when posting.)*

---

## 4. Creator & Social Media Growth (YouTube & Instagram)

Use these ready-to-film scripts, hooks, and outreach templates to help YouTubers and Instagram creators feature Nikki.

### YouTube & YouTube Shorts (45–60s Demo Script)

**Title Ideas:**
- *"This Open-Source 3D AI Lives on My Taskbar (100% Local CPU Voice)"*
- *"I Replaced Cloud Voice Assistants with a Private 3D Desktop Companion (Python)"*
- *"Free Open-Source Desktop AI That Runs With No GPU — Nikki v4"*

**Thumbnail Ideas:**
- Split-screen: 3D avatar standing on the Windows taskbar + bold 3-word text (`"NO GPU NEEDED"` or `"100% LOCAL AI"`), clean dark background.
- Close-up of the avatar waving next to a voice waveform + `"TAP TO TALK"` badge.

**45–60s Shorts / Reels Script:**
1. **0:00–0:05 (Hook):** *"I put an open-source 3D AI companion on my Windows taskbar — and it runs voice + speech completely on my CPU."*
2. **0:05–0:20 (Moment 1 — Tap-to-Talk & Real Actions):** Press `Ctrl+Alt+N` (or tap Nikki): *"Hey Nikki, play lo-fi beats on YouTube"* → *"Take a selfie"* / *"Record my screen"*. Show other apps' audio ducking automatically and her 3D body language reacting.
3. **0:20–0:35 (Moment 2 — Hand Gestures / Accessibility):** Show Rock-Paper-Scissors with the webcam or hands-free Accessibility Mode (*"browse to wikipedia.org"*, *"scroll down"*).
4. **0:35–0:48 (Moment 3 — Interview Buddy / Local Privacy):** Show a quick Interview Buddy prompt or open `data/` to show everything stays local on-device.
5. **0:48–0:60 (Payoff & CTA):** *"Zero always-listening mic, zero GPU required, MIT licensed. Link to the GitHub repo is in the description / bio."*

---

### Instagram Reels & Carousel (Hooks, Captions & Hashtags)

**3 Punchy Reels Hooks (15–30s):**
- **Hook A (Privacy/Local AI):** *"Stop paying for cloud voice assistants — this free Python 3D companion runs locally on your CPU."* (Show tap-to-talk + Kokoro voice + `data/` folder).
- **Hook B (Productivity/Fun):** *"My desktop companion can take a selfie, record my screen, and quiz me for system design interviews."* (Quick 3-cut demo).
- **Hook C (Accessibility):** *"Control your browser completely hands-free with head-cursor steering + voice commands."* (Show Calibration Wizard + Large-Target Mode).

**6-Slide Instagram Carousel Outline:**
1. **Slide 1 (Cover):** *Meet Nikki — Open-Source 3D Desktop Companion for Windows* (`docs/media/social_preview.png`).
2. **Slide 2:** *Tap-to-Talk, Never Always-Listening* (`Ctrl+Alt+N`, automatic audio ducking).
3. **Slide 3:** *100% Local CPU Voice* (`faster-whisper` STT + `Kokoro` TTS via `onnxruntime`, no GPU).
4. **Slide 4:** *Real OS & Browser Actions* (YouTube/Edge, webcam photo, screen recording, reminders, app control).
5. **Slide 5:** *Accessibility Mode & Interview Buddy* (head-cursor steering, Large-Target Mode, voice mock interviews).
6. **Slide 6 (CTA):** *MIT Licensed & Free on GitHub* (`github.com/giribabu22/nikki` — save & share).

**Sample Caption:**
> Meet **Nikki** — an open-source (MIT) 3D desktop companion for Windows built in Python.
>
> - Tap-to-talk (`Ctrl+Alt+N`), no always-listening mic
> - Local CPU voice (`Kokoro` + `faster-whisper`) — no GPU needed
> - Takes webcam photos, records your screen, plays music, and runs voice mock interviews
> - Built-in hands-free Accessibility Mode
>
> Search `giribabu22/nikki` on GitHub or grab the link in bio.

**Hashtags:**
```text
#OpenSource #Python #LocalAI #DesktopCompanion #AIAssistant #TechReels #CodingProjects #PrivacyFirst #Accessibility #Windows11 #DevTools #PySide6
```

---

### Creator Outreach Pitch (DM / Email Template)

Use this short pitch when reaching out to AI, Python, and tech-tool YouTubers or Instagram Reels creators:

> **Subject:** Open-source 3D desktop AI companion in Python (runs voice on CPU, great for a quick demo)
>
> Hi [Name],
>
> Love your videos on [local AI / Python projects / dev tools]. I built an MIT-licensed 3D desktop companion for Windows called **Nikki** (`github.com/giribabu22/nikki`) that might be a fun fit for a Short/Reel or tool roundup.
>
> Why it films well in 30 seconds:
> - **Visual 3D character on the taskbar** (blended animations, eye contact, mood posture — plus a 2D fallback)
> - **100% local CPU voice** (`faster-whisper` + `Kokoro` on `onnxruntime`, zero GPU needed)
> - **Tap-to-talk (`Ctrl+Alt+N`)** with automatic audio ducking, webcam selfie/screen recording commands, webcam Rock-Paper-Scissors, and a hands-free Accessibility Mode
> - **Zero-setup Windows release** on GitHub Releases (or 4-line Python quick start)
>
> Happy to share a 30-second clip or help you get it running if you'd like to feature it!
>
> Best,
> [Your Name]
