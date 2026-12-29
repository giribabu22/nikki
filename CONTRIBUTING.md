# Contributing to Nikki

Thanks for your interest in contributing to Nikki! Whether you are fixing a bug, improving accessibility, adding tests, or refining documentation, your help is welcome.

Please note that this project follows our [Code of Conduct](CODE_OF_CONDUCT.md). By participating, you agree to uphold it.

---

## 1. Development Environment Setup

Nikki targets **Python 3.11+** and is primarily developed and tested on **Windows 10/11** (optional Windows-specific integrations quietly disable themselves on Linux and macOS).

```bash
git clone https://github.com/giribabu22/nikki.git
cd nikki

python -m venv .venv
.venv\Scripts\activate          # Windows (PowerShell/CMD)
# source .venv/bin/activate     # Linux / macOS

python -m pip install --upgrade pip
pip install -r requirements.txt
pip install pytest ruff
```

Copy the example environment file (every setting is optional):

```bash
copy .env.example .env          # Windows
# cp .env.example .env          # Linux / macOS
```

Run Nikki locally:

```bash
python main.py
```

### Optional Extras

Heavy features are opt-in extras defined in [pyproject.toml](pyproject.toml):

- `pip install -e .[hq-voice]` — OmniVoice (`torch`, `torchaudio`, `omnivoice`)
- `pip install -e .[gestures]` — Hand-gesture control (`mediapipe`)
- `pip install -e .[local-brain]` — On-device LLM (`litert-lm-api`)
- `pip install -e .[full]` — All optional extras

> **Note:** On Windows, desktop and browser control needs the Rust engine: run `cargo build --release -p nikki-ctl` in `native/`. On macOS and Linux those features are off.

---

## 2. Running Tests

The test suite is configured in [pyproject.toml](pyproject.toml) (`testpaths = ["tests"]`, `addopts = "-q"`) and matches [CI](.github/workflows/ci.yml):

```bash
python -m pytest
```

On headless environments (such as CI or Linux without a display server), set `QT_QPA_PLATFORM=offscreen`:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest
```

Tests run without the voice model, network access, camera, microphone, or GPU — the test harness stubs those dependencies so runs are fast and deterministic.

---

## 3. Code Style & Linting

Nikki uses **Ruff** for linting, configured in [pyproject.toml](pyproject.toml):

- **Line length:** 120 characters
- **Target Python version:** 3.11
- **Enabled lint rules:** `E9`, `F821`, `F811` (syntax errors, undefined names, redefinitions)
- **Excluded paths:** `.venv`, `.browser_profile`, `data`, `nikki/assets`

Run the linter before committing:

```bash
ruff check .
```

### Additional Project Checks

Depending on what you changed, run the relevant helper script:

- **Commands, actions, modes, voices, or modules changed:**
  ```bash
  python scripts/update_readme_reference.py
  ```
- **Packaging specs or bundle inputs changed:**
  ```bash
  python scripts/build_package.py --format check
  ```
- **3D avatar clips or QML changed:**
  ```bash
  python scripts/retarget_michelle_clips.py
  python scripts/blend_3d_models.py
  python scripts/make_michelle_sit.py
  python scripts/render_avatar.py robot idle --out data/test_render --compact
  ```
- **Behavior replay / journal check:**
  ```bash
  python scripts/replay_day.py
  ```

---

## 4. Licensing & Asset Rules

- Nikki's code and documentation are **MIT licensed** ([LICENSE](LICENSE)).
- Bundled 3D models and runtime packages have their own terms documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Do **not** bundle GPL-3.0 packages (`phonemizer`, `espeakng-loader`) or restricted 3D assets (`michelle`, `clonex`, `mira`) into distributable PyInstaller specs — `scripts/build_package.py --format check` enforces this.
- Never commit `.env`, `data/`, `.browser_profile*/`, or personal profile/crash files.

---

## 5. Pull Request Checklist

Before opening a pull request:

1. Fork the repository and create a descriptive branch (e.g., `fix/voice-ducking` or `feat/accessibility-contrast`).
2. Keep changes focused and add/update tests in `tests/` for new behavior or bug fixes.
3. Run `ruff check .` and `python -m pytest` locally and confirm both pass.
4. If you changed commands, actions, modes, voices, or modules, run `python scripts/update_readme_reference.py`.
5. If you changed packaging files, run `python scripts/build_package.py --format check`.
6. Fill out the [Pull Request Template](.github/PULL_REQUEST_TEMPLATE.md).
