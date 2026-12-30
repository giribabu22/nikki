# Phase 1 Dependency Audit — BUADive Workspace vs. Minimal Nikki Engine

Date: 2026-12-29  
Reference repo (untouched): `external/BUADive` (v4.0.0, Rust edition 2024, `license = "MIT"` in `Cargo.toml`)  
Minimal sidecar: `native/nikki-ctl` (v0.1.0, Windows `x86_64-pc-windows-msvc`, `rustc 1.99.0` / `cargo 1.99.0`)

---

## 1. Original vs. Minimal Footprint (Verified)

| Metric | Full BUADive Workspace | `native/nikki-ctl` (Phase 1) | Reduction |
| --- | ---: | ---: | ---: |
| Workspace members built | 7 (`buadive-core`, `buadive-uia`, `buadive-cursor`, `buadive-providers`, `buadive-voice`, `buadive-agent`, `buadive-app`) | 1 (`nikki-ctl`) linking 3 BUADive crates (`buadive-core`, `buadive-uia`, `buadive-cursor`) | 4 BUADive crates excluded |
| `Cargo.lock` entries (all platforms) | 423 | 165 | -258 (-61.0%) |
| Resolved active Windows crates (`cargo tree --offline`) | Not built (pulls `rune` git repo, `reqwest`, `ort`, `cpal`, etc.) | **81 unique crates** | Avoids all UI/voice/provider/LLM trees |
| Release binary size | Not built | **995,840 bytes (0.95 MiB)** | — |
| External git dependencies | `rune`, `rune-kit`, `rune-theme-opencode` (`anomalyco/rune`) | **0** | 100% removed |
| Cloud / HTTP / TLS clients | `reqwest` (`rustls-tls`) | **0** | 100% removed |
| Audio / ONNX / STT runtime | `cpal`, `ort`, `libloading`, `coreaudio-rs` | **0** | 100% removed |

---

## 2. BUADive Workspace Member Audit

| Crate | Purpose | Required for Nikki Phase 1? | Action | Reason |
| --- | --- | --- | --- | --- |
| `buadive-core` | Shared types, config, steer hub, trace structs | **Yes (transitive)** | Reused via path dep | Required by both `buadive-uia` and `buadive-cursor`. Zero UI/voice/LLM deps. |
| `buadive-uia` | Native Windows UIA + macOS AX engine, Chromium `WM_GETOBJECT` wake-up, tab discovery, `KillOnCloseJob`, `UiaEventWatcher` | **Yes** | Reused via path dep | Core native observation, window/control/focus discovery, and supervision primitives. |
| `buadive-cursor` | Native input (`emergency_release_all_inputs`), `cv_watch`, screenshots, clipboard, app catalog, overlay | **Yes (minimal use)** | Reused via path dep | Provides `emergency_release_all_inputs()` and `held_inputs_count()` in Phase 1; also holds `cv_watch` & native input for future approved phases. |
| `buadive-providers` | ACP/CLI/BYOK LLM clients (`reqwest`, `rustls-tls`) | **No** | Excluded | Nikki already has its own local LLM (Ollama / LiteRT-LM) and provider routing. |
| `buadive-voice` | WASAPI capture, Silero VAD, ONNX Runtime STT (`cpal`, `ort`, `libloading`, `coreaudio-rs`) | **No** | Excluded | Nikki already has Whisper / Kokoro / OmniVoice voice stack. |
| `buadive-agent` | OpenBUA-style LLM harness, planner, chess bot (`cozy-chess`), depends on `buadive-providers` and `buadive-voice` | **No** | Excluded | Would duplicate Nikki's `TaskRunner`, `gateway.py`, `policy.py`, and `ApprovalBroker`. |
| `buadive-app` | Rune GUI companion, Dynamic Notch, tray, updater, CLI (`rune*`, `clap`, `ring`, `semver`, `sha2`, `zip`, `winresource`) | **No** | Excluded | Nikki already has its own PySide6 desktop UI and packaging. |

---

## 3. Dependency Category Map

### 3.1 Required Dependencies in `native/nikki-ctl` (Depth 1 & 2, Verified via `cargo tree --offline`)

```text
nikki-ctl v0.1.0
├── anyhow v1.0.105
├── buadive-core v4.0.0
│   ├── anyhow, chrono, parking_lot, serde, serde_json, thiserror, tokio, tracing, uuid
├── buadive-cursor v4.0.0
│   ├── anyhow, arboard, base64, buadive-core, fontdue, image, parking_lot,
│   │   serde, serde_json, tiny-skia, tokio, tracing, windows v0.58.0
├── buadive-uia v4.0.0
│   ├── anyhow, buadive-core, chrono, parking_lot, serde, serde_json,
│   │   tokio, tracing, windows v0.58.0, windows-core v0.58.0
├── serde v1.0.230
├── serde_json v1.0.157
├── tokio v1.55.1 (features: rt-multi-thread, sync, time, macros)
└── windows v0.58.0 (features: Win32_Foundation, Win32_UI_WindowsAndMessaging)
```

### 3.2 Category Breakdown of Excluded Dependencies

| Category | Excluded Crates | Reason Excluded |
| --- | --- | --- |
| **Desktop UI** | `rune`, `rune-kit`, `rune-theme-opencode`, `keyframe`, `winresource` | BUADive GUI/notch only; Nikki uses PySide6. |
| **Voice / Audio / ML** | `cpal`, `ort`, `libloading`, `coreaudio-rs` | BUADive STT/VAD only; Nikki has its own voice pipeline. |
| **AI / Provider / HTTP** | `reqwest` (`rustls-tls`), `buadive-providers` | No cloud/LLM clients inside native control sidecar. |
| **App / Updater / CLI** | `clap`, `ring`, `semver`, `sha2`, `zip` | BUADive installer updater & CLI parser not needed by JSON-lines sidecar. |
| **Agent / Extras** | `cozy-chess`, `buadive-agent`, `tracing-subscriber` | Unrelated arena/bot/stdout logging. |

### 3.3 Indirect Dependencies Present Because `buadive-cursor` Is Linked

Linking `buadive-cursor` brings in these crates even though Phase 1 only calls `emergency_release_all_inputs()` and `held_inputs_count()`:
- `arboard` / `clipboard-win` (clipboard support)
- `fontdue` / `ttf-parser` (text rendering for cursor overlay/annotations)
- `image` / `png` / `zune-jpeg` / `moxcms` / `flate2` / `tiff` (screenshots/encoding)
- `tiny-skia` / `tiny-skia-path` / `strict-num` (vector overlay drawing)
- `base64` (image encoding)

**Optimization note (not done in Phase 1 to avoid rewriting BUADive):**
- Because `external/BUADive` is kept untouched, `buadive-cursor` cannot be feature-gated without modifying/vendoring it.
- Even with those crates linked, LTO + symbol stripping in `release` keeps `nikki-ctl.exe` at **0.95 MiB** and idle RSS at **10.2–10.8 MiB**.
- If an even smaller binary is needed in a later phase, extracting only `input::emergency_release_all_inputs` + `cv_watch` into a vendored module drops `fontdue`, `tiny-skia`, `arboard`, and `image` completely.

### 3.4 Platform-Specific Dependencies

- **Windows (`cfg(windows)`):** `windows v0.58.0` (COM, UIA, `SendInput`, WinEvent hooks, `HiDpi`, `Gdi`, `Shell`, `ProcessStatus`, `Threading`, `WindowsAndMessaging`), `windows-core v0.58.0`.
- **macOS (`cfg(target_os = "macos")`):** listed in `Cargo.lock` (`objc2*`, `block2`, `dispatch2`) because `buadive-uia` and `buadive-cursor` contain macOS AX backends, but **not compiled on Windows**.
- **Linux:** `x11rb` / `rustix` appear in `Cargo.lock` via `arboard` target-gated deps, **not compiled on Windows**.

---

## 4. Unused / Unnecessary Feature Note

- `buadive-uia` uses `tokio` workspace features (`full`) when built inside BUADive's workspace; `nikki-ctl` declares only `["rt-multi-thread", "sync", "time", "macros"]`, avoiding unused `tokio` modules in `nikki-ctl`'s own code. However, because `buadive-uia` / `buadive-cursor` / `buadive-core` inherit `*.workspace = true` from `external/BUADive/Cargo.toml`, Cargo resolves those crates against `external/BUADive/Cargo.toml`.
- Confirmed by `git -C external/BUADive status -s` returning empty: **zero files in `external/BUADive` were modified or deleted.**

---

## 5. Licensing Audit

- `external/BUADive/Cargo.toml` declares `license = "MIT"` and `authors = ["Ali Sharjeel"]`.
- **Finding:** There is no standalone `LICENSE` file in the root of `external/BUADive`.
- Attribution and this note are recorded in [THIRD_PARTY_NOTICES.md](file:///c:/Users/durga/Desktop/my-world/nikki/THIRD_PARTY_NOTICES.md). Obtain/verify the full upstream MIT license text before distributing public binaries built with BUADive crates.
- All direct Rust deps (`anyhow`, `serde`, `serde_json`, `tokio`, `windows`, `parking_lot`, `chrono`, `thiserror`, `uuid`, `tracing`) are standard MIT/Apache-2.0 Rust ecosystem crates.
