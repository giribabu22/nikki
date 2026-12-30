# License and Dependency Audit — Nikki Native Automation

**Date:** 2026-12-29  
**Repository root:** `c:\Users\durga\Desktop\my-world\nikki`  
**Owner:** `license-auditor` (read-only inspection; no source, Cargo, packaging, or notice files modified)  
**Project license:** MIT (`LICENSE`, lines 1–26, `Copyright (c) 2026 giribabu22`)  
**Current `HEAD`:** `c72a5ca1`

---

## 1. Executive Summary

| Component / Scope | Current License / Status | Risk Level | Summary |
|---|---|---|---|
| Nikki source code & docs (`LICENSE`) | `MIT` | Low | Clean MIT license; `LICENSE:23-25` carves out third-party 3D models/animations (`THIRD_PARTY_NOTICES.md`). |
| `external/BUADive/` (commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`) | Workspace `Cargo.toml` declares `license = "MIT"`, **no standalone `LICENSE` file** | **High** | Cloned repo contains no root `LICENSE`/`COPYING`/`NOTICE`; only `assets/fonts/Inter-LICENSE.txt` (SIL OFL 1.1, unused by `nikki-ctl`). |
| `buadive-core`, `buadive-uia`, `buadive-cursor` (linked by `native/nikki-ctl`) | **`license = ""` (empty)** in each crate's `Cargo.toml` | **High** | None of the 6 `buadive-*` crates declare `license.workspace = true` or `license = "MIT"`; `cargo metadata` reports empty license metadata. |
| `native/crates/buadive-*` (untracked copy, 6 crates, 151 files) | **No workspace `Cargo.toml`, no `LICENSE`, 34 extra files** | **Critical** | Diverged from `external/BUADive/crates/` (117 files excl. `buadive-app`); adds 34 files (Linux ports, Python/JS helpers) and extra Linux deps in `buadive-cursor/Cargo.toml` with unverified provenance and zero SPDX/copyright headers. |
| `native/nikki-ctl/Cargo.lock` (165 total / 96 Windows-reachable crates) | All 161 crates.io deps are **permissive**; **0 GPL/AGPL/MPL/custom/unknown**; **0 git deps** | Low–Medium | One non-Windows-only disjunctive LGPL mention (`r-efi@7.2.0`: `MIT OR Apache-2.0 OR LGPL-2.1-or-later`). Windows graph includes `BSL-1.0` (2), `BSD-3-Clause` (2), `BSD-2-Clause` (1), `Zlib` (2), `Unicode-3.0` (1 proc-macro). Binary distribution still requires third-party notices for MIT/BSD/Zlib/Unicode crates. |
| `packaging/nikki.spec` bundling gate | Opt-in via `NIKKI_BUNDLE_CTL=1` (uncommitted working-tree edit) | Low (while off) | Safe as long as `NIKKI_BUNDLE_CTL=1` is NOT set for public releases until clean-room replacement completes and Cargo notices are generated. |
| Clean-room target (`nikki-uia`, `nikki-desktop`, `nikki-vision`) | Permissive only (`MIT` / `Apache-2.0` / `BSD` / `Zlib`) | Low | Drops `buadive-*`, `arboard`, `clipboard-win`, `error-code`, `tiny-skia*`, `arrayref`, `fontdue`, `foldhash`, `x11rb`, `gethostname`, and optionally `uuid`/`chrono`/`r-efi`. |

### Verification Methodology & Tooling Transparency

- **Tools available & used (read-only):**
  - `cargo 1.99.0` (`cargo metadata --manifest-path native/nikki-ctl/Cargo.toml --format-version 1 --offline`, both unfiltered and `--filter-platform x86_64-pc-windows-msvc`).
  - Direct inspection of `C:\Users\durga\.cargo\registry\src\index.crates.io-1949cf8c6b5b557f` (all **161/161** crates.io packages in `native/nikki-ctl/Cargo.lock` are present locally; `MISSING_CACHE = 0`).
  - `git status`, `git diff`, `git ls-files`, `git ls-tree`, `git log`, and PowerShell file inspection.
- **Tools NOT installed:** `cargo-license`, `cargo-deny`, `cargo-about`, `cargo-audit` are **not installed** in this environment. No network requests were performed.
- **Verified vs. unverified boundary:**
  - **Verified:** All 165 entries in `native/nikki-ctl/Cargo.lock` (161 crates.io manifests + license files checked in local Cargo cache; 4 local path packages), `external/BUADive/Cargo.toml`, `external/BUADive/Cargo.lock` git source check, all 6 `native/crates/*/Cargo.toml`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `packaging/nikki.spec`, `.gitignore`, and git tracking/staging state.
  - **Unverified:**
    - Upstream GitHub licensing/commit history of `AliSharjeell/BUADive` beyond the local clone at `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d` (no network check performed).
    - Provenance and license of the **34 extra files** in `native/crates/` that are absent from `external/BUADive/crates/`.
    - Licenses of **15 extra dependencies** declared by excluded `native/crates/` / `external/BUADive/` crates that are **not cached locally** (listed explicitly in Section 4.6).
    - Transitive source-level copyright headers inside all 161 cached crates (only `Cargo.toml` SPDX `license` field and top-level `LICENSE`/`COPYING`/`NOTICE`/`UNLICENSE` filenames were checked).
    - Automated vulnerability advisories (`cargo-audit`) and full SPDX expression policy enforcement (`cargo-deny`).

---

## 2. Repository License, Notices, and Packaging State

### 2.1 `LICENSE` (root)
- Lines 1–21: Standard MIT License, `Copyright (c) 2026 giribabu22`.
- Lines 23–25: Explicitly states that third-party 3D models and animation data under `nikki/assets/3d` keep their own terms, referring to `THIRD_PARTY_NOTICES.md`.

### 2.2 `THIRD_PARTY_NOTICES.md` (currently unstaged `M`)
- Existing sections document:
  - Bundled CC0 1.0 `Robot` 3D model (`nikki/assets/3d/robot/`).
  - Excluded non-MIT 3D assets (Mixamo `Michelle`/`Xbot`, CloneX, `mira`/`kakeruze`, `nikki-model.glb`, `nikki/assets/art/`).
  - Kokoro voice (`kokoro_vocab.json`, Apache-2.0 / MIT / ISC) and runtime-downloaded weights (Kokoro-82M Apache-2.0, OmniVoice own license).
  - GPL-3.0 components (`phonemizer`, `espeakng-loader`) excluded from `packaging/nikki.spec`.
- **Lines 54–72 (`Native computer-control sidecar (native/nikki-ctl, optional)`):**
  - Attributes `buadive-core`, `buadive-uia`, and `buadive-cursor` to `https://github.com/AliSharjeell/BUADive`, v4.0.0, by Ali Sharjeel, commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`.
  - Correctly notes that `external/BUADive/Cargo.toml` declares `license = "MIT"` while the cloned repo root lacks a standalone `LICENSE` file.
  - **Unstaged working-tree diff** updates lines 65–72 to document the `NIKKI_BUNDLE_CTL=1` opt-in guard and adds `"and transitive Cargo dependency notices"` to the public-release warning.

### 2.3 `packaging/nikki.spec` (currently unstaged `M`)
- Lines 107–114 (inside `if sys.platform == "win32":`):
  - Adds `"nikki.agent.drivers.rust_ctl"` to `hiddenimports` unconditionally on Windows.
  - **Unstaged working-tree diff** gates bundling `native/nikki-ctl/target/release/nikki-ctl.exe` on **both** `os.environ.get("NIKKI_BUNDLE_CTL", "").strip() == "1"` **and** `_nikki_ctl_exe.is_file()`.
  - Lines 110–111 carry a comment citing the missing upstream BUADive MIT `LICENSE` text and unverified transitive Cargo notices.

### 2.4 `.gitignore` (currently unstaged `M`)
- Line 2: `external/` (so `external/BUADive/` has **0** tracked files in git).
- Line 65 (**unstaged addition**): `native/nikki-ctl/target/` (added to prevent re-committing build artifacts; see Section 6.7).

### 2.5 Other Repository References to `buadive` / `nikki-ctl` / `NIKKI_BUNDLE_CTL`

| File | Lines | Reference / Role |
|---|---|---|
| `nikki/agent/drivers/rust_ctl.py` | 1, 8, 52, 115–128, 562, 616–713 | Supervised stdio client resolving `NIKKI_CTL_PATH`, bundled `nikki-ctl.exe`, `target/release/nikki-ctl.exe`, or `target/debug/nikki-ctl.exe`. |
| `nikki/agent/user_browser.py` | 6, 396 | Documents `uia` mode using `RustControlDriver` (`nikki-ctl`). |
| `nikki/automation/ui_intents.py` | 149 | User-facing error string mentioning `nikki-ctl.exe`. |
| `nikki/core/settings.py` | 232–234 | Settings `NIKKI_COMPUTER_BACKEND` (default `python`) and `NIKKI_CTL_PATH`. |
| `nikki/ui/ui_agent_mcp_settings.py` | 112, 120, 239 | Combo box labels `"Native Rust (nikki-ctl)"` / `"Native Rust UIA tabs (nikki-ctl)"` and ping/shutdown probe docstring. |
| `native/nikki-ctl/src/native_actions.rs` | 774 | `"buadive"` inside `BLOCKED_LAUNCH_STEMS` security denylist (NOT an import; intentionally blocks launching a `buadive` binary). |

---

## 3. BUADive Provenance & Legal/Ownership Risk Analysis

### 3.1 `external/BUADive/` Inspection
- **Git origin & commit:** `https://github.com/AliSharjeell/BUADive.git`, commit `3df1764` (`Merge pull request #43 from Roger24h/feat/vietnamese-speech-language`; full SHA recorded in `THIRD_PARTY_NOTICES.md:58` as `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`).
- **Root directory files:** `.github/`, `assets/`, `crates/`, `docs/`, `scripts/`, `.gitignore`, `Cargo.lock`, `Cargo.toml`, `DEMO.md`, `DIVE3.md`, `DIVE4.md`, `DIVE5.md`, `MODELS.md`, `PATCH_NOTES_V2.md`, `PATCH_NOTES_V3.md`, `PATCH_NOTES_V4.md`, `README.md`, `rust-toolchain.toml`.
- **Standalone license/notice files found across the entire `external/BUADive/` tree:**
  - **None** for the BUADive code itself (`LICENSE`, `LICENSE-MIT`, `LICENSE-APACHE`, `COPYING`, `NOTICE`, `AUTHORS` all absent).
  - Only `external/BUADive/assets/fonts/Inter-LICENSE.txt` (4,472 bytes) — **SIL Open Font License 1.1** for the Inter font (not used by `nikki-ctl`).
- **`README.md` license mentions:** Only mentions licenses of downloadable ASR models (GigaAM v4 MIT, Qwen3-ASR 0.6B Apache-2.0) on lines 115 and 119; no license grant or copyright notice for BUADive itself.
- **`Cargo.toml` metadata (`external/BUADive/Cargo.toml:14-17`):**
  ```toml
  [workspace.package]
  version = "4.0.0"
  edition = "2024"
  authors = ["Ali Sharjeel"]
  license = "MIT"
  ```
- **Crate-level manifest gap:** All 7 crates under `external/BUADive/crates/*/Cargo.toml` specify `version.workspace = true` and `edition.workspace = true`, but **none** specify `license.workspace = true` or `license = "..."` (confirmed by `cargo metadata` returning `license=""` for `buadive-core`, `buadive-uia`, and `buadive-cursor`).

### 3.2 `native/crates/` Untracked Copy Inspection
- **Git status:** `?? native/crates/` (**0** tracked files).
- **Missing files:** No workspace `Cargo.toml`, no `Cargo.lock`, no `LICENSE`, no `COPYING`, no `NOTICE`, no `README.md`.
- **Copyright/SPDX headers in source files:** Search across `native/crates/**/*.rs` and `external/BUADive/crates/**/*.rs` for `Copyright`, `SPDX-License`, `MIT License`, or `Ali Sharjeel` returned **0 matches**.
- **Diff vs. `external/BUADive/crates/` (excluding `buadive-app/`):**
  - `external/BUADive/crates/` (6 crates): **117 files**.
  - `native/crates/` (6 crates): **151 files**.
  - **0 files** only in `external/BUADive/crates/`.
  - **34 extra files** exist **only** in `native/crates/` (indicating a later or diverged upstream commit/fork not documented in `THIRD_PARTY_NOTICES.md`):
    - `buadive-agent`: `src/jev_navigation.rs`, `src/linux_blocks.rs`, `src/linux_board.rs`, `src/linux_gameplay.rs`, `src/observer.rs`, `src/reflex_guard.rs`, `src/repeat_game.rs`, `src/thought_spec.rs`, `src/sandbox/linux.rs`, `src/sandbox/sandbox.py` (10)
    - `buadive-core`: `src/linux.rs`, `src/worker.py` (2)
    - `buadive-cursor`: `src/apps/linux.rs`, `src/clipboard/linux.rs`, `src/input/linux.rs`, `src/input/touch.py`, `src/input/wayland.rs`, `src/lens/linux.rs`, `src/panel/linux.rs`, `src/panel/panel.py`, `src/screenshot/desktop.py`, `src/screenshot/linux.rs` (10)
    - `buadive-providers`: `src/freebuff.cjs`, `src/freebuff.rs`, `src/jev.rs`, `src/jev/key.rs`, `src/local_reflex.rs`, `src/onejev.rs`, `tests/freebuff.test.cjs` (7)
    - `buadive-uia`: `src/engine/atspi.py`, `src/engine/linux.rs`, `src/engine/navigation.py`, `src/watcher/linux.rs` (4)
    - `buadive-voice`: `src/audience.rs` (1)
- **`Cargo.toml` diffs between `external/BUADive/crates/` and `native/crates/`:**
  - `buadive-core`, `buadive-uia`, `buadive-agent`, `buadive-providers`, `buadive-voice`: **identical** (all still lack `license` and rely on nonexistent workspace keys in `native/crates/`).
  - `buadive-cursor`: **differs** — `native/crates/buadive-cursor/Cargo.toml:36-42` adds `[target.'cfg(target_os = "linux")'.dependencies]` with `arboard` (`wayland-data-control`), `buadive-uia`, `wayland-client = "0.31"`, `wayland-protocols-wlr = "0.3"`, `wayland-protocols-misc = "0.3"`, and `rustix = "1"` (`fs`).
- **Build status:** Because `native/crates/` lacks a root workspace `Cargo.toml`, none of its 6 crates can build standalone without adding one, and `native/nikki-ctl/Cargo.toml:19-21` still points to `../../external/BUADive/crates/{buadive-core,buadive-cursor,buadive-uia}`.

### 3.3 Legal & Ownership Risk: Vendoring Copied BUADive Crates vs. Clean-Room Nikki-Owned Crates

| Risk Dimension | Vendoring Copied `buadive-*` Crates | Clean-Room Nikki-Owned `nikki-*` Crates |
|---|---|---|
| **License grant validity** | Weak/ambiguous: Cargo.toml `license = "MIT"` expresses intent, but **no signed/full MIT copyright notice text** exists in `external/BUADive/` or `native/crates/` to copy into distributions as MIT requires (`"The above copyright notice and this permission notice shall be included in all copies..."`). | Strong: 100% original code authored under Nikki's `LICENSE` (`Copyright (c) 2026 giribabu22`, MIT). |
| **Multi-contributor & PR provenance** | `external/BUADive` includes external PR contributions (e.g., PR #43) and `native/crates/` adds 34 undocumented files of unknown commit/author origin. Cannot confirm all contributors signed off on terms or whether any extra file carries a different license. | Fully tracked in Nikki's own git history with unambiguous authorship. |
| **Crate-level license metadata** | Empty (`license = ""`) in all 6 `buadive-*` crates; triggers compliance tool failures (`cargo-deny`). | Explicit `license = "MIT"` (or `license.workspace = true` pointing to a Nikki workspace root). |
| **Extra unused dependency surface** | `buadive-cursor` pulls `arboard` (`BSL-1.0` `clipboard-win`/`error-code`), `tiny-skia*` (`BSD-3-Clause`), `arrayref` (`BSD-2-Clause`), `fontdue`/`foldhash` (`Zlib`), plus macOS/Linux UI stacks; `native/crates/` copies even pull `cozy-chess`, `ort`, `cpal`, `reqwest`, Wayland crates. | Only minimal `MIT`/`Apache-2.0`/`BSD`/`Zlib` crates directly needed for Windows UIA, input/window control, and frame capture. |
| **Binary redistribution readiness** | Blocked from public release (`NIKKI_BUNDLE_CTL=1` must stay off). | Ready for public Windows installer release once transitive Cargo notices are bundled in `THIRD_PARTY_NOTICES.md`. |
| **Maintenance & security coupling** | Tight coupling to third-party types/bugs (e.g., BUADive's `depth > 6 || visited > 96` tab traversal cap already bypassed in `native/nikki-ctl/src/tabs.rs:3-5`). | Full ownership over APIs, COM threading, timeouts, redaction, and Win32 safety invariants. |

**Recommendation:** Do **not** vendor or commit `native/crates/buadive-*` into Nikki's repository. Keep `external/BUADive/` strictly as a temporary, gitignored behavioral reference until Phase 2–5 clean-room crates replace all `buadive_*` imports, then remove both.

---

## 4. `native/nikki-ctl/Cargo.lock` Dependency & License Audit

### 4.1 High-Level Counts & Git Dependency Check
- **`native/nikki-ctl/Cargo.lock` total packages:** **165**
  - Local path packages: **4** (`nikki-ctl@0.1.0`, `buadive-core@4.0.0`, `buadive-uia@4.0.0`, `buadive-cursor@4.0.0`)
  - Crates.io registry packages: **161** (all 161 verified in local Cargo cache)
  - Git dependencies: **0**
- **Contrast with `external/BUADive/Cargo.lock`:** `external/BUADive/Cargo.toml:40-42` and `external/BUADive/Cargo.lock` declare git dependencies on `rune`, `rune-kit`, and `rune-theme-opencode` (`git+https://github.com/anomalyco/rune?rev=fe9b5cfd5409a32d66958d3ecad4645197ae2c75`). These are **NOT** present in `native/nikki-ctl/Cargo.lock` (used only by `buadive-app`, which Nikki does not link).
- **Filtered `x86_64-pc-windows-msvc` reachable packages:** **96** (4 local + 92 crates.io).
- **Non-Windows-only packages in `Cargo.lock`:** **69** (macOS `objc2*`/`block2`/`dispatch2`, Linux `x11rb`/`gethostname`, UEFI `r-efi`, WASM `wasm-bindgen*`, Android `android_system_properties`, etc.).

### 4.2 Copyleft / Custom / Unknown License Screening

| Screened Category | Found in `native/nikki-ctl/Cargo.lock`? | Details |
|---|---|---|
| GPL (`GPL-2.0`, `GPL-3.0`, etc.) | **No (0)** | None in full 165-package graph. |
| AGPL / SSPL | **No (0)** | None. |
| MPL / CDDL / EPL / CPOL / Custom | **No (0)** | None. |
| Unknown / `NO_LICENSE_FIELD` (crates.io) | **No (0)** | All 161 crates.io crates declare standard SPDX expressions. |
| Empty license metadata (local path) | **Yes (3 — BLOCKER)** | `buadive-core@4.0.0`, `buadive-uia@4.0.0`, `buadive-cursor@4.0.0` (see Section 3). |
| LGPL | **1 disjunctive, non-Windows only** | `r-efi@7.2.0` (`MIT OR Apache-2.0 OR LGPL-2.1-or-later`), via `nikki-ctl -> buadive-core -> uuid -> getrandom -> r-efi`. **Not reachable on `x86_64-pc-windows-msvc`** (UEFI target only), and MIT or Apache-2.0 may be elected instead of LGPL. |
| Git dependencies (`rune`, etc.) | **No (0)** | Present only in `external/BUADive/Cargo.lock`, not `native/nikki-ctl/Cargo.lock`. |

### 4.3 Full License Distribution — Windows Target (`x86_64-pc-windows-msvc`, 96 packages)

| Count | SPDX License Expression | Classification |
|---:|---|---|
| 51 | `MIT OR Apache-2.0` | Permissive |
| 15 | `MIT` | Permissive (notice required) |
| 4 | `Apache-2.0 OR MIT` | Permissive |
| 3 | `MIT OR Apache-2.0 OR Zlib` | Permissive |
| 3 | *(empty / `NONE`)* — `buadive-{core,cursor,uia}` | **Unverified / Blocker** |
| 2 | `MIT/Apache-2.0` | Permissive (legacy slash form of `OR`) |
| 2 | `BSD-3-Clause` (`tiny-skia`, `tiny-skia-path`) | Permissive (notice + no-endorsement) |
| 2 | `Zlib` (`foldhash`, `zlib-rs`) | Permissive (notice required) |
| 2 | `BSD-3-Clause OR Apache-2.0` (`moxcms`, `pxfm`) | Permissive |
| 2 | `BSL-1.0` (`clipboard-win`, `error-code`) | Permissive (source notice only; binary exempt) |
| 2 | `BSD-2-Clause OR Apache-2.0 OR MIT` | Permissive |
| 2 | `Unlicense OR MIT` (`byteorder-lite`, `memchr`) | Permissive / Public domain option |
| 2 | `MIT OR Zlib OR Apache-2.0` | Permissive |
| 1 | `(MIT OR Apache-2.0) AND Unicode-3.0` (`unicode-ident`) | Permissive (proc-macro; notice if redistributed) |
| 1 | `Zlib OR Apache-2.0 OR MIT` | Permissive |
| 1 | `BSD-2-Clause` (`arrayref`) | Permissive (notice required) |
| 1 | `0BSD OR MIT OR Apache-2.0` (`adler2`) | Permissive |
| **96** | **Total Windows-reachable packages** | |

*(For completeness, across all 165 packages in `Cargo.lock`, the 69 non-Windows-only crates add `MIT OR Apache-2.0` (+36), `Zlib OR Apache-2.0 OR MIT` (+21, mainly `objc2-*`), `MIT` (+7), `Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT` (+3), `Apache-2.0` (+1: `gethostname@1.1.0`), and `MIT OR Apache-2.0 OR LGPL-2.1-or-later` (+1: `r-efi@7.2.0`). `36 + 21 + 7 + 3 + 1 + 1 = 69`; `96 + 69 = 165` total, verified with `0` missing cache entries.)*

### 4.4 Direct Dependencies of Local Packages (Windows-Resolved)

- **`nikki-ctl@0.1.0`** (`license = "MIT"`):
  - `anyhow@1.0.105` (`MIT OR Apache-2.0`)
  - `base64@0.22.1` (`MIT OR Apache-2.0`)
  - `buadive-core@4.0.0` *(empty)*
  - `buadive-cursor@4.0.0` *(empty)*
  - `buadive-uia@4.0.0` *(empty)*
  - `image@0.25.10` (`MIT OR Apache-2.0`)
  - `serde@1.0.230` (`MIT OR Apache-2.0`)
  - `serde_json@1.0.157` (`MIT OR Apache-2.0`)
  - `tokio@1.55.1` (`MIT`)
  - `windows@0.58.0` (`MIT OR Apache-2.0`)
  - `windows-core@0.58.0` (`MIT OR Apache-2.0`)
- **`buadive-core@4.0.0`** *(empty)*: `anyhow@1.0.105`, `chrono@0.4.46`, `parking_lot@0.12.5`, `serde@1.0.230`, `serde_json@1.0.157`, `thiserror@2.0.27`, `tokio@1.55.1`, `tracing@0.1.45`, `uuid@1.30.0` (all `MIT`, `MIT OR Apache-2.0`, or `Apache-2.0 OR MIT`).
- **`buadive-uia@4.0.0`** *(empty)*: `anyhow@1.0.105`, `buadive-core@4.0.0`, `chrono@0.4.46`, `parking_lot@0.12.5`, `serde@1.0.230`, `serde_json@1.0.157`, `tokio@1.55.1`, `tracing@0.1.45`, `windows@0.58.0`, `windows-core@0.58.0`.
- **`buadive-cursor@4.0.0`** *(empty)*: `anyhow@1.0.105`, `arboard@3.7.0`, `base64@0.22.1`, `buadive-core@4.0.0`, `fontdue@0.9.5` (`MIT OR Apache-2.0 OR Zlib`), `image@0.25.10`, `parking_lot@0.12.5`, `serde@1.0.230`, `serde_json@1.0.157`, `tiny-skia@0.11.4` (`BSD-3-Clause`), `tokio@1.55.1`, `tracing@0.1.45`, `windows@0.58.0`.

*(Note: Windows graph also pulls duplicate `windows-link` versions — `0.101.0` via `tokio` and `0.2.1` via `chrono` — plus `windows-sys@0.61.2` via `arboard`, separate from `windows@0.58.0` / `windows-targets@0.52.6` / `windows_x86_64_msvc@0.52.6`.)*

### 4.5 Notable Non-Plain-MIT/Apache Crates & Notice Obligations

| Crate | Version | Target | License | Dependency Path from `nikki-ctl` | Cache License File | Binary Notice Note |
|---|---|---|---|---|---|---|
| `clipboard-win` | 5.5.1 | WIN | `BSL-1.0` | `buadive-cursor -> arboard -> clipboard-win` | **None in crate tarball** | BSL-1.0 does not require notice in binary/object form. Eliminated when dropping `buadive-cursor`. |
| `error-code` | 3.4.1 | WIN | `BSL-1.0` | `buadive-cursor -> arboard -> clipboard-win -> error-code` | `LICENSE` | Same as above. Eliminated when dropping `buadive-cursor`. |
| `tiny-skia` | 0.11.4 | WIN | `BSD-3-Clause` | `buadive-cursor -> tiny-skia` | `LICENSE` | Retain copyright + disclaimer + no-endorsement clause in binary notices if shipped. Eliminated when dropping `buadive-cursor`. |
| `tiny-skia-path` | 0.11.4 | WIN | `BSD-3-Clause` | `buadive-cursor -> tiny-skia -> tiny-skia-path` | `LICENSE` | Same as above. Eliminated when dropping `buadive-cursor`. |
| `arrayref` | 0.3.9 | WIN | `BSD-2-Clause` | `buadive-cursor -> tiny-skia -> arrayref` | `LICENSE` | Retain copyright + disclaimer if shipped. Eliminated when dropping `buadive-cursor`. |
| `foldhash` | 0.1.5 | WIN | `Zlib` | `buadive-cursor -> fontdue -> hashbrown -> foldhash` | `LICENSE` | Retain Zlib license notice if shipped. Eliminated when dropping `buadive-cursor`. |
| `zlib-rs` | 0.6.10 | WIN | `Zlib` | `image -> png -> flate2 -> zlib-rs` | `LICENSE` | Retain Zlib notice if `image` PNG feature stays. |
| `moxcms` | 0.8.2 | WIN | `BSD-3-Clause OR Apache-2.0` | `image -> moxcms` | `LICENSE-APACHE.md`, `LICENSE.md` | Can elect Apache-2.0 or BSD-3-Clause; retain chosen text. |
| `pxfm` | 0.2.5 | WIN | `BSD-3-Clause OR Apache-2.0` | `image -> moxcms -> pxfm` | `LICENSE-APACHE.md`, `LICENSE.md` | Same as `moxcms`. |
| `unicode-ident` | 1.0.27 | WIN (build) | `(MIT OR Apache-2.0) AND Unicode-3.0` | `buadive-core -> thiserror -> thiserror-impl -> unicode-ident` | `LICENSE-APACHE`, `LICENSE-MIT`, `LICENSE-UNICODE` | Build-time proc-macro dependency (not normally linked into runtime binary); retain if distributing source/proc-macros. |
| `byteorder-lite` | 0.1.0 | WIN | `Unlicense OR MIT` | `image -> byteorder-lite` | `LICENSE-MIT`, `UNLICENSE` | Elect `Unlicense` (no notice obligation) or `MIT`. |
| `memchr` | 2.8.4 | WIN | `Unlicense OR MIT` | `serde_json -> memchr` | `COPYING`, `LICENSE-MIT`, `UNLICENSE` | Elect `Unlicense` or `MIT`. |
| `adler2` | 2.0.1 | WIN | `0BSD OR MIT OR Apache-2.0` | `image -> png -> miniz_oxide -> adler2` | `LICENSE-0BSD`, `LICENSE-APACHE`, `LICENSE-MIT` | Elect `0BSD` (no notice required). |
| `gethostname` | 1.1.0 | NON-WIN | `Apache-2.0` | `buadive-cursor -> arboard -> x11rb -> gethostname` | `LICENSE` | Linux/X11 only; eliminated when dropping `buadive-cursor`. |
| `r-efi` | 7.2.0 | NON-WIN | `MIT OR Apache-2.0 OR LGPL-2.1-or-later` | `buadive-core -> uuid -> getrandom -> r-efi` | **None in crate tarball** | UEFI only; NOT compiled on Windows. Eliminated if `uuid` is not used. |

- **Additional cache observation:** **0** crates across all 161 cached packages contain a separate `NOTICE` file. Aside from `clipboard-win` and `r-efi`, the only other cached crates missing a standalone `LICENSE`/`COPYING` file in their tarball are 24 macOS-only crates (`block2@0.6.2`, `dispatch2@0.3.1`, `objc2@0.6.5`, `objc2-encode@4.1.0`, and 20 `objc2-*@0.3.2` crates) — none reachable on Windows.

### 4.6 Excluded / Unverified Extra Dependencies in `native/crates/` and `external/BUADive/`

These dependencies are **NOT** in `native/nikki-ctl/Cargo.lock`, but exist in the unused/copied crates (`buadive-agent`, `buadive-providers`, `buadive-voice`, `buadive-app`, and the Linux section of `native/crates/buadive-cursor/Cargo.toml`):

| Crate | Declared In | Local Cache Verification |
|---|---|---|
| `rustix` (`1`) | `native/crates/buadive-cursor/Cargo.toml:42` | **Verified cached:** `rustix-1.1.7` (`Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT`) |
| `reqwest` (`0.12`) | `buadive-providers`, `buadive-app` | **Verified cached:** `reqwest-0.12.28` (`MIT OR Apache-2.0`) |
| `wayland-client` (`0.31`) | `native/crates/buadive-cursor/Cargo.toml:39` | **Unverified** (not in local Cargo cache) |
| `wayland-protocols-wlr` (`0.3`) | `native/crates/buadive-cursor/Cargo.toml:40` | **Unverified** (not in local Cargo cache) |
| `wayland-protocols-misc` (`0.3`) | `native/crates/buadive-cursor/Cargo.toml:41` | **Unverified** (not in local Cargo cache) |
| `cozy-chess` (`0.3.4`) | `buadive-agent/Cargo.toml:14` | **Unverified** (not in local Cargo cache) |
| `ort` (`2.0.0-rc.15`) | `buadive-voice/Cargo.toml:11` | **Unverified** (not in local Cargo cache) |
| `cpal` (`0.15`) | `buadive-voice/Cargo.toml:9` | **Unverified** (not in local Cargo cache) |
| `libloading` (`0.8`) | `buadive-voice/Cargo.toml:10` | **Unverified** (not in local Cargo cache) |
| `coreaudio-rs` (`0.11`) | `buadive-voice/Cargo.toml:19` | **Unverified** (not in local Cargo cache) |
| `ring` (`0.17`), `zip` (`6`), `winresource` (`0.1`), `keyframe` (`1.1`), `clap` (`4.5`), `tracing-subscriber` (`0.3`), `rune` / `rune-kit` / `rune-theme-opencode` (git) | `external/BUADive/crates/buadive-app/Cargo.toml` | **Unverified** (not in local Cargo cache; never link in Nikki) |

---

## 5. Minimal Clean-Room Dependencies for Nikki-Owned Crates

All recommended dependencies below are verified in the local Cargo cache under `MIT`, `Apache-2.0`, `BSD`, or `Zlib` (via `image` PNG/JPEG codecs). Use a single Nikki-owned workspace `Cargo.toml` (e.g., `native/Cargo.toml` with `[workspace.package] license = "MIT"` and `license.workspace = true` on every member crate).

### 5.1 Windows Minimal Crate Dependency Matrix

| Crate | Purpose | Direct Dependencies (All Permissive) | Notes |
|---|---|---|---|
| `nikki-uia` | Windows UI Automation engine, COM STA worker, element snapshots, invoke/value/focus actions, Chromium accessibility wake, browser tab discovery | `thiserror = "2.0"` (`MIT OR Apache-2.0`), `serde = { version = "1.0", features = ["derive"] }` (`MIT OR Apache-2.0`), `tokio = { version = "1.43", features = ["sync", "time"] }` (`MIT`), `windows-core = "0.58"` (`MIT OR Apache-2.0`), `#[target.'cfg(windows)'] windows = "0.58"` (`MIT OR Apache-2.0`: `Win32_Foundation`, `Win32_System_Com`, `Win32_System_Ole`, `Win32_System_Threading`, `Win32_System_Variant`, `Win32_UI_Accessibility`, `Win32_UI_WindowsAndMessaging`) | Canonical Phase 2 dep set (`NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md` §8). No `chrono`, `uuid`, `parking_lot`, or `tracing` required; `tokio` provides `sync`/`time` for bounded worker/invoke timeouts (optional sync-channel alternative if dropping async later). |
| `nikki-desktop` | Win32 window management, foreground focus, `SendInput` mouse/keyboard, unified `InputTracker` & emergency release, safe RAII clipboard, restricted `AppCatalog` | `thiserror = "2.0"`, `serde = { version = "1.0", features = ["derive"] }`, `windows = "0.58"` (add `Win32_UI_Input_KeyboardAndMouse`, `Win32_UI_HiDpi`, `Win32_System_DataExchange`, `Win32_System_Memory`, `Win32_System_Threading`, `Win32_System_ProcessStatus`, `Win32_UI_Shell`) | Implement clipboard directly via Win32 (`OpenClipboard`/`GetClipboardData`/`SetClipboardData`) to avoid `arboard` (`clipboard-win` + `error-code` `BSL-1.0` + `windows-sys@0.61.2`). |
| `nikki-vision` | Pure-Rust CV/frame types: `CV_W = 96`, `CV_H = 54`, `LumaFrame`, `FrameDelta`, `CvTransitionReport`, `CropFrameMeta` (no Win32 or codec deps) | `thiserror = "2.0"`, `serde = { version = "1.0", features = ["derive"] }` | **Zero** `windows`, `image`, or `base64` dependencies in `nikki-vision` — matches `NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md` §7.2. Window capture (`PrintWindow`/GDI `BitBlt`) and PNG/JPEG/base64 encoding stay in `nikki-ctl/src/window_capture.rs`. Drops `tiny-skia*`, `arrayref`, `fontdue`, and `foldhash` completely. |
| `nikki-ctl` (binary) | Supervised stdio JSON-lines IPC v1 host, policy/timeout enforcement, redaction, `window_capture.rs` (`PrintWindow` + PNG/JPEG/base64), routing to `nikki-{uia,desktop,vision}` | `anyhow = "1.0"` (`MIT OR Apache-2.0`), `base64 = "0.22"` (`MIT OR Apache-2.0`), `image = { version = "0.25", default-features = false, features = ["png", "jpeg"] }` (`MIT OR Apache-2.0`; transitive `moxcms`/`pxfm` `BSD-3-Clause OR Apache-2.0`, `zlib-rs` `Zlib`, `adler2` `0BSD`, `byteorder-lite` `Unlicense`), `serde = { version = "1.0", features = ["derive"] }`, `serde_json = "1.0"` (`MIT OR Apache-2.0`), `tokio = { version = "1.43", features = ["rt-multi-thread", "sync", "time", "macros"] }` (`MIT`), `windows = "0.58"` (`Win32_Graphics_Gdi`, `Win32_Storage_Xps`, `Win32_UI_WindowsAndMessaging`, etc.), `windows-core = "0.58"`, `nikki-uia`, `nikki-desktop`, `nikki-vision` | Keeps `windows = "0.58"` / `windows-core = "0.58"` pinned identically across the workspace (only bump to `0.62` in a dedicated PR). `window_capture.rs` keeps `image`, `base64`, and `PrintWindow` GDI features here rather than in `nikki-vision`. Optional future savings: swap `image` for `png` (`MIT OR Apache-2.0`) if JPEG is removed. |

### 5.2 Transitive Dependencies Eliminated by Dropping `buadive-*`
- **From dropping `buadive-cursor`:** `arboard`, `clipboard-win` (`BSL-1.0`), `error-code` (`BSL-1.0`), `tiny-skia` (`BSD-3-Clause`), `tiny-skia-path` (`BSD-3-Clause`), `arrayref` (`BSD-2-Clause`), `fontdue`, `foldhash` (`Zlib`), `windows-sys@0.61.2`, and non-Windows `x11rb` + `gethostname` (`Apache-2.0`).
- **From dropping `buadive-core`:** `uuid` (and non-Windows `r-efi@7.2.0` with disjunctive `LGPL-2.1-or-later`), `chrono` (and duplicate `windows-link@0.2.1`), `parking_lot`, and `tracing` (unless Nikki intentionally keeps structured tracing).

### 5.3 Optional Cross-Platform Notes (Future macOS / Linux Phases)
- **macOS (`cfg(target_os = "macos")`):** `objc2` (`MIT`), `objc2-core-foundation` / `objc2-app-kit` / `objc2-application-services` / `objc2-core-graphics` (`Zlib OR Apache-2.0 OR MIT`) are already permissive and standard in Rust macOS bindings. Note that ScreenCaptureKit/Accessibility require user TCC permissions (not a license blocker, but document in `Info.plist`/entitlements).
- **Linux (`cfg(target_os = "linux")`):** Prefer pure-Rust permissive crates (e.g., `zbus` for AT-SPI D-Bus, audited before adding) rather than copying `native/crates/buadive-cursor`'s unverified Wayland stack (`wayland-client`, `wayland-protocols-wlr`, `wayland-protocols-misc` must be individually license-checked before use). Keep Linux deps strictly behind `#[cfg(target_os = "linux")]` so Windows builds stay minimal.

---

## 6. Phase 7 BUADive Removal Checklist

Complete every item below during Phase 7 before enabling public release bundling of `nikki-ctl.exe`:

- [ ] **6.1 `native/nikki-ctl/Cargo.toml`:** Remove the three `buadive-*` path dependencies (`lines 19–21`), wire `nikki-uia`, `nikki-desktop`, and `nikki-vision` (or internal modules), add explicit `license.workspace = true` / `license = "MIT"` on every workspace crate, and keep `windows` / `windows-core` pinned to one version.
- [ ] **6.2 `native/nikki-ctl/Cargo.lock`:** Regenerate via `cargo build --release` (or `cargo generate-lockfile` / `cargo update`) and verify **zero** `buadive-core`, `buadive-uia`, `buadive-cursor`, `arboard`, `clipboard-win`, `error-code`, `tiny-skia*`, `arrayref`, `fontdue`, `foldhash`, `gethostname`, or `r-efi` entries remain (unless explicitly justified).
- [ ] **6.3 `native/nikki-ctl/src/`:** Confirm zero `use buadive_*` imports across `main.rs`, `native_actions.rs`, `protocol.rs`, `tabs.rs`, and `window_capture.rs` (plus any new crate sources). Review `native_actions.rs:774` (`"buadive"` in `BLOCKED_LAUNCH_STEMS`) — decide explicitly whether to retain it as a defense-in-depth blocked executable stem.
- [ ] **6.4 `packaging/nikki.spec` (lines 110–114):** Update the stale comment referencing BUADive MIT text. Confirm product decision on whether `NIKKI_BUNDLE_CTL=1` remains opt-in or switches to default-enabled once clean-room `nikki-ctl.exe` is validated, signed, and covered by generated Cargo notices.
- [ ] **6.5 `THIRD_PARTY_NOTICES.md` (lines 54–72):** Remove the BUADive attribution and missing-`LICENSE` warning. Replace with a clean-room `native/nikki-ctl` section listing verified runtime transitive Rust crate licenses (especially `MIT`, `BSD-3-Clause`/`Apache-2.0` if `moxcms`/`pxfm` remain, and `Zlib` if `zlib-rs` remains — ideally generated with `cargo-about` or `cargo-license`).
- [ ] **6.6 `external/BUADive/` local clone removal:** Delete `external/BUADive/` from developer/CI machines after Phase 2–5 exit criteria pass. Confirm `external/` remains in `.gitignore:2` and `git ls-files external/BUADive` returns `0`.
- [ ] **6.7 `native/crates/buadive-*` cleanup:** Remove all 6 untracked directories (`buadive-agent`, `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` — 151 files). Before deleting, confirm with the user that none of the **34 extra files** (Section 3.2) are wanted elsewhere; do **not** commit them to Nikki.
- [ ] **6.8 Tracked `native/nikki-ctl/target/` artifacts:**
  - `HEAD` (`c72a5ca1`) currently tracks **2,804 files** under `native/nikki-ctl/target/` totaling **1,433,273,963 bytes (1,366.88 MiB)**, including `release/nikki-ctl.exe` and `release/nikki_ctl.pdb`.
  - All **2,804 deletions are already staged** (`D  native/nikki-ctl/target/...`).
  - `.gitignore:65` (`native/nikki-ctl/target/`) is currently an **unstaged modification** (`M .gitignore`) — **must be staged and committed alongside the deletions** so future builds never re-track `target/`.
  - Note: Local on-disk `native/nikki-ctl/target/release/nikki-ctl.exe` still exists (**1,897,472 bytes**, modified `2026-12-29T05:12:14Z`) — rebuild clean-room after removal so stale BUADive-linked binaries cannot be accidentally bundled via `NIKKI_BUNDLE_CTL=1`.
  - Optional: Evaluate `git filter-repo` history cleanup separately only with explicit user approval (destructive rewrite of shared history).
- [ ] **6.9 Staged files & dirty working-tree note (CRITICAL before committing):**
  - Current index contains **2,833 staged entries**: **2,804** `native/nikki-ctl/target/` deletions + **29 non-target staged entries**:
    - `A` `docs/nikki-buadive/{NIKKI_BUADIVE_INTEGRATION_PLAN,NIKKI_BUADIVE_TARGET_ARCHITECTURE,SIX_CRATE_FILE_MAPPING,SIX_CRATE_SOURCE_AUDIT}.md`
    - `M` `native/nikki-ctl/{Cargo.lock,Cargo.toml}`
    - `MM` `native/nikki-ctl/src/{main.rs,protocol.rs}` and `AM` `native/nikki-ctl/src/{native_actions.rs,window_capture.rs}`
    - `M`/`MM` Python files (`adapters.py`, `apps.py`, `drivers/__init__.py`, `drivers/rust_ctl.py`, `drivers/windows.py`, `gateway.py`, `task_runner.py`, `user_browser.py`, `window_guard.py`, `ui_policy.py`, `browser_mcp_server.py`, `proactive_vision.py`, `win32_windows.py`)
    - `M`/`AM` tests (`conftest.py`, `test_agent_actions.py`, `test_agent_apps.py`, `test_agent_window_guard.py`, `test_native_action_bridge.py`, `test_rust_ctl_driver.py`)
  - **Do NOT run `git add -A` or `git commit -a` blindly** — doing so would risk staging the untracked `native/crates/` (151 unverified BUADive files) and mixing unrelated work-in-progress changes. Stage explicit paths only.
- [ ] **6.10 Final Automated Verification Gates:**
  - `cargo metadata --manifest-path native/nikki-ctl/Cargo.toml --format-version 1 --filter-platform x86_64-pc-windows-msvc` shows **0** `buadive-*` packages and **non-empty** `license` on every workspace crate.
  - Repo-wide grep for `buadive` (excluding historical docs under `docs/nikki-buadive/` and `docs/nikki-native-automation/` and optional `BLOCKED_LAUNCH_STEMS` denylist entry) returns **0** hits.
  - `git ls-files native/nikki-ctl/target external/BUADive native/crates/buadive-*` returns **0** files.
  - Install and run `cargo-deny check licenses` (or `cargo-license`) to verify clean policy compliance and regenerate third-party notices for any public installer build.

---

## 7. Open Questions Requiring User Confirmation

1. **Handling of `native/crates/buadive-*` (151 untracked files, incl. 34 extra files):** Confirm safe to delete once Phase 2–5 replace `buadive_*`, or clarify which upstream commit/source those 34 files came from if any are intended to be retained outside Nikki.
2. **Staged `native/nikki-ctl/target/` deletions + `.gitignore`:** Confirm whether to commit the 2,804 staged deletions + `.gitignore:65` immediately as a cleanup commit (and whether history rewriting is unwanted).
3. **`packaging/nikki.spec` `NIKKI_BUNDLE_CTL=1` policy after Phase 7:** Confirm whether clean-room `nikki-ctl.exe` should remain opt-in or become default-bundled in Windows public installers once notices and signing are complete.
4. **`native_actions.rs:774` `"buadive"` denylist entry:** Confirm keeping `"buadive"` in `BLOCKED_LAUNCH_STEMS` purely as a launch-block safeguard after removing BUADive code/dependencies.
