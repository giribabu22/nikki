# NIKKI — Phase 7: Release Signing, CI & Deployment Runbook (P7-R2)

- **Date:** 2026-12-28
- **App Version:** `4.2.2`
- **Prerequisite:** [P7-R1_PRODUCTION_READINESS_AUDIT.md](P7-R1_PRODUCTION_READINESS_AUDIT.md) (all local code-side fixes applied and verified; `557/557` targeted tests pass; `ruff` clean; packaging validator clean).

This runbook covers the **4 remaining external / owner-decision items** required before public production release.

---

## 1. `SEC-01` — Update Signing (Ed25519) & Windows Authenticode

### 1.1 Generate the production Ed25519 key pair (free, offline)

Use the helper script added at [scripts/sign_update.py](../../scripts/sign_update.py):

```powershell
.venv\Scripts\python.exe scripts/sign_update.py keygen --out-dir C:\secure\nikki-signing-keys
```

- Store `ed25519_private.pem` offline or in GitHub Actions secret `NIKKI_UPDATE_SIGNING_KEY`. **Never commit it to Git.**
- Embed or distribute the printed base64 public key as `NIKKI_UPDATE_PUBLIC_KEY`.
- Once `NIKKI_UPDATE_PUBLIC_KEY` is set, [nikki/core/updater.py](../../nikki/core/updater.py) rejects any downloaded installer whose signature is missing or invalid.

### 1.2 Sign a release installer for the update feed JSON

```powershell
.venv\Scripts\python.exe scripts/sign_update.py sign `
  --version 4.2.2 `
  --file dist/Nikki_Slim_Setup.exe `
  --key C:\secure\nikki-signing-keys\ed25519_private.pem `
  --url https://github.com/<owner>/<repo>/releases/download/v4.2.2/Nikki_Slim_Setup.exe `
  --notes "Phase 7 production hardening release"
```

### 1.3 Windows Authenticode signing (eliminates SmartScreen warnings)

Options:
- **Free (open-source repos):** SignPath Foundation (`signpath.io`).
- **Commercial:** EV or OV code-signing certificate (DigiCert, Sectigo, SSL.com, or Azure Trusted Signing).

In `packaging/installer_slim.iss`, add under `[Setup]` once the certificate is provisioned:

```ini
SignTool=nikkisign $f
SignedUninstaller=yes
```

And invoke Inno Setup with `/Snikkisign="signtool.exe sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /a $f"`.

---

## 2. `DEP-01` — Clean Windows VM Install / Upgrade / Rollback (CI)

Because this Windows 11 Home host lacks Hyper-V/Sandbox, run the existing untracked workflow [p6-clean-install.yml](../../.github/workflows/p6-clean-install.yml) on GitHub Actions `windows-latest`:

```powershell
# After reviewing and committing your Phase 6 + Phase 7 changes:
git checkout -b ci/p6-install-test
git push -u origin ci/p6-install-test
```

Monitor the workflow run in GitHub Actions and download the `p6-clean-install-evidence` artifact. Confirm clean install, upgrade from `v4.1.1`, rollback, and uninstall all pass.

---

## 3. `SEC-03` — Essential Permissions Policy Decision

Current state after P7-R1 fixes:
- **All non-essential permissions default to `False` (opt-in):** `browser_agent`, `comms_send`, `camera_access`, `screen_inspection`, `network_lookup`.
- **Essential permissions still default to `True`:** `win_control`, `browser_tabs`, `personal_info`, `files_read`, `files_write`, `mic_access`.

**Owner decision:**
- **Keep current (recommended for frictionless desktop companion UX):** Users are already prompted on onboarding, and all risky/committing actions still go through `gateway.py` approval.
- **Strict opt-in for all:** Default `ESSENTIAL_PERMISSIONS` to `False` too, and update `tests/test_permissions.py`, `tests/test_network_lookup_permission.py`, `tests/test_gateway.py`, `tests/test_phase5_r5_r6_corrections.py`, `tests/test_planner_shortlist.py`, `tests/test_tool_registry.py`, and `tests/test_web_goal.py`.

---

## 4. `SEC-11` (`H-1b`) — Restricted 3D Assets in Git History (`5a8b2539`)

First verify repository visibility (once signed into `gh`):

```powershell
gh repo view --json nameWithOwner,visibility
```

- **If `PRIVATE`:** Accepting the history risk is reasonable since `.codex-tmp/` is already staged for removal from tracking going forward.
- **If `PUBLIC`:** Rewrite history to purge `.codex-tmp/` (requires separate owner approval and coordinated force-push):

```powershell
git filter-repo --path .codex-tmp/ --invert-paths
git push --force-with-lease --all
```

---

## 5. Final Release Checklist (Before Tagging `v4.2.2`)

- [ ] Resolve `SEC-01` (partially complete):
  - [x] Production Ed25519 key pair generated outside repo (`%USERPROFILE%\.nikki-signing-keys\ed25519_private.pem`, **keep secret / offline**).
  - [x] Public key (`NIKKI_UPDATE_PUBLIC_KEY`): `7d2y+YRrzHvl38MUm6QvF7GME6zp/Z0mXK4eies3AlY=`
  - [x] Signed manifest created & verified: `dist/update_manifest_v4.2.2.json` (`VALID_SIG: True`, `SHA256_MATCH: True`, invalid/wrong-version/missing-key rejected).
  - [ ] Populate `"url"` in `dist/update_manifest_v4.2.2.json` once uploaded to GitHub Releases.
  - [ ] External step: provision Windows Authenticode cert (EV/OV/Azure Trusted Signing or SignPath Foundation) and sign `dist/Nikki_Slim_Setup_v4.2.2.exe` (`Get-AuthenticodeSignature` currently reports `NotSigned`; no cert in `Cert:\CurrentUser\My`; `signtool.exe` available at `C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\signtool.exe`).
- [ ] Confirm GitHub Actions `DEP-01` run completes green (currently `in_progress` — see Section 6).
- [x] Record owner decision for `SEC-03` (2026-12-28): **Approved — keep `ESSENTIAL_PERMISSIONS` defaulting to `True`**; all non-essential permissions (`browser_agent`, `comms_send`, `camera_access`, `screen_inspection`, `network_lookup`) remain strictly opt-in (`False`).
- [x] Record owner decision for `SEC-11` / `H-1b` (2026-12-28): **Deferred** — *note: live API re-check on 2026-12-28 confirmed `giribabu22/nikki` is **public** (`private=False`, `visibility=public`, `license=NOASSERTION`); commit `5a8b2539` retains `6,940` `.codex-tmp/` files (`5,197` files under `assets/3d/` and `207` under `assets/sprites/`) in Git history (`.codex-tmp/` is no longer tracked on `HEAD`).*
- [x] Build fresh `v4.2.2` slim installer: `.venv\Scripts\python.exe scripts/build_package.py --format pyinstaller --slim && --format check --slim && --format inno --slim`.
  - Bundle: `dist/Nikki_Slim/` (`396 MB`, budget `450 MB`, `upx=False`, zero `phonemizer`/`espeak` files bundled).
  - Installer: `dist/Nikki_Slim_Setup_v4.2.2.exe` (`108.5 MB` / `113,790,382` bytes, budget `130 MB`).
  - SHA-256: `3CF63A5A123B00616BACF30358302900139ED885DB7C55B357407A9B88857B03`.
  - Frozen `--self-check`: `ok: true` (`app_version: "4.2.2"`, isolated temp `NIKKI_WRITABLE_ROOT`).
- [ ] Sign the installer (Authenticode + re-run `scripts/sign_update.py sign` with final GitHub Release URL).
- [ ] Smoke-test the signed `v4.2.2` installer on a clean Windows 11 (and Windows 10 if supported) machine.

---

## 6. P7-R2 Final Closure Evidence (2026-12-28)

### 6.1 GitHub Actions CI (`ci/p6-install-test`)

| Run ID | Commit SHA | Status | Conclusion | Artifact | URL |
|---|---|---|---|---|---|
| `52312312954` | `855ddc6b1133fd02f5cbb1cd5acd9c5fdbd277d2` | `completed` | `failure` (missing `pytest`, fixed in `04b76825`) | — | https://github.com/giribabu22/nikki/actions/runs/52312312954 |
| `52313378543` | `04b768253cfe2a4c653e3d8bffbb9f78b8c6ad87` | `completed` | **`failure`** (`Install matrix` step) | `p6-clean-install-evidence` (`373,127` B) | https://github.com/giribabu22/nikki/actions/runs/52313378543 |

Step status for run `52313378543` (`install-matrix` on `windows-latest`, completed `2026-12-28T14:37:19Z`):
- `Set up job` — `completed/success`
- `actions/checkout@v4` — `completed/success`
- `actions/setup-python@v5` — `completed/success`
- `Install Python dependencies` — `completed/success`
- `Validate packaging` — `completed/success`
- `Phase 6 regression tests` — `completed/success`
- `Build the Slim installer from this commit` — `completed/success`
- `Download the previous published installer` — `completed/success`
- **`Install matrix` — `completed/failure`**
- `Upload evidence` — `completed/success` (`p6-clean-install-evidence`, `373,127` bytes, `expired=False`)

*Log/artifact access note:* Unauthenticated requests to GitHub job logs/artifacts return `403 Forbidden`, and `gh` CLI is not signed in on this host. Owner must sign in (`gh auth login`) or download `p6-clean-install-evidence` (`results.tsv`) from the Actions run URL to inspect the exact failing check(s). **Not merged to `main`.**

### 6.2 Authenticode Signing Status & SignPath Foundation Eligibility

- `signtool.exe`: **Present** (`C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\signtool.exe`).
- `Cert:\CurrentUser\My -CodeSigningCert`: **Empty** (no code-signing certificate installed).
- `Get-AuthenticodeSignature dist\Nikki_Slim_Setup_v4.2.2.exe`: **`NotSigned`**.
- **SignPath Foundation eligibility review (`giribabu22/nikki`):**
  - ✅ Public GitHub repository (`private=False`, `visibility=public`), active maintenance, published releases (`v4.0.4`–`v4.2.2`).
  - ✅ Uses standard GitHub-hosted runners (`windows-latest`) in `build.yml`.
  - ⚠️ GitHub API reports `license=NOASSERTION` — needs clean SPDX license detection (MIT) before applying.
  - ⚠️ Governance requirements: MFA enforced, multi-person PR code review / branch protection, published Code Signing Policy, and clean open-source history (resolve `5a8b2539` restricted 3D assets first).
- No certificate purchased; no application submitted.

### 6.3 Ed25519 Manifest & Integrity Verification

- Verified existing GitHub Release asset URL for `v4.2.2`:
  `https://github.com/giribabu22/nikki/releases/download/v4.2.2/Nikki_Slim_Setup_v4.2.2.exe`
- `dist/update_manifest_v4.2.2.json`:
  - `version`: `"4.2.2"` (matches `nikki/core/version.py`, `packaging/installer_slim.iss`, `pyproject.toml`)
  - `url`: `""` *(intentionally left blank until the final Authenticode-signed installer is uploaded; signing changes the `.exe` SHA-256 and requires re-signing the manifest with `scripts/sign_update.py sign`)*
  - `sha256` match against local `dist/Nikki_Slim_Setup_v4.2.2.exe` (`113,790,382` bytes): **`True`**
  - `VALID_SIG`: **`True`**
  - `INVALID_SIG_REJECTED`: **`True`**
  - `WRONG_VERSION_REJECTED`: **`True`**
  - `MISSING_KEY_REJECTED`: **`True`**
  - Private keys tracked in Git: **`NONE_TRACKED`**

### 6.4 Public Repository Security Audit (`5a8b2539`)

- Repository visibility confirmed **`public`** (`private=False`, `visibility=public`, `license=NOASSERTION`).
- Commit `5a8b2539` (`dddd`) contains **`7,461` files** total:
  - **`6,392` files** under `.codex-tmp/p5r2-eager-control/nikki/`.
  - **`4,957` restricted 3D asset files** (`4,956` in `.codex-tmp/p5r2-eager-control/nikki/assets/3d/`, `1` in `.codex-tmp/p5r2-eager-control/nikki/assets/sprites/`).
  - **`0` sensitive credential/key filenames** (no `.env`, `secrets.json`, `.pem`, `.key`, or `id_rsa`).
- **Recommendation:** Because the repo is **public** (not private), rewriting history to purge `.codex-tmp/` (`git filter-repo --path .codex-tmp/ --invert-paths` + coordinated `--force-with-lease`) **IS recommended** before public release or SignPath Foundation submission.
- **Consequences of history rewrite:** Changes commit SHAs for `5a8b2539` and all descendants; requires all collaborators to re-clone/reset and invalidates old PR/commit references. **No rewrite or force-push executed.**

### 6.5 Final P7-R2 Validation Checks

- `pytest tests/test_p6r5_install_update_safety.py tests/test_p6r5_update_recovery.py tests/test_settings.py tests/test_p6_key_migration.py`: **`55 passed, 0 failed` (`10 s`, exit `0`)**
- `scripts/build_package.py --format check --slim`: **`PASS` (`396 MB` / `450 MB` budget, exit `0`)**
- `ALL_MANIFEST_CHECKS_PASS`: SHA-256 match, valid signature, invalid signature rejected, wrong version rejected, missing key rejected.

### 6.6 Final P7-R2 Verdict

**Verdict: BLOCKED — NOT READY FOR PUBLIC RELEASE.**
- **Local build, tests, packaging, and Ed25519 checks:** **PASS**
- **Open blockers:**
  1. **CI (`DEP-01`):** Run `52313378543` **`failed` in `Install matrix`** — two deterministic code/script causes were found and fixed locally (Section 7); a fresh CI run is still required after owner authorizes commit/push.
  2. **Authenticode (`SEC-01`):** No certificate installed (`NotSigned`); SignPath Foundation is eligible once SPDX license, governance, and `5a8b2539` are addressed.
  3. **Final manifest URL:** Populate `https://github.com/giribabu22/nikki/releases/download/v4.2.2/Nikki_Slim_Setup_v4.2.2.exe` and re-sign **after** Authenticode signing and upload.
  4. **Public repo history (`SEC-11` / `H-1b`):** `giribabu22/nikki` is **public** and commit `5a8b2539` contains **`4,957` restricted 3D asset files** (`0` credential files); owner decision required on history rewrite vs. making repo private.

---

## 7. Install Matrix Failure Investigation & Corrections (2026-12-28)

### 7.1 Original Failure & Access Limitation
- GitHub Actions run `52313378543` (`ci/p6-install-test`, `head_sha: 04b76825`) failed in the **`Install matrix`** step (`scripts/ci/p6_install_matrix.ps1`).
- Unauthenticated API access to job logs and `p6-clean-install-evidence` (`results.tsv`) returns `403 Forbidden`, and `gh` CLI is not signed in.
- Reproducing the install matrix checks locally exposed **two deterministic bugs** guaranteed to fail on every CI run (note: other runtime-only failures in `results.tsv`, if any, cannot be ruled out until CI is re-run or `results.tsv` is inspected).

### 7.2 Root Causes & Fixes Applied

| # | Check in `p6_install_matrix.ps1` | Root Cause (Verified Locally) | File Modified | Correction |
|---|---|---|---|---|
| 1 | `migration-logged-by-name-only` (line `225`) | `app_log.setup()` defaults to `logging.WARNING` (`nikki/core/app_log.py:41`), and `NIKKI_DEBUG=true` only enables `nikki.debug` (`propagate=False`). `keystore.migrate_env_key()` logged `"Moved %s from %s into the encrypted store"` at `INFO`, so it was silently dropped (`0` bytes written to `nikki.log`). | `nikki/core/keystore.py:246` | Changed `log.info(...)` to `log.warning(...)` so the key-name-only migration notice is written to `data/nikki.log` (value still never logged). |
| 2 | `no-retry_anchor-errors` (line `213`) | `db.repair_missing_columns()` logs a successful F-09 repair at `WARNING`: `Repaired reminders schema v4: added missing column(s) reminders.retry_anchor`. The check `$log -notmatch "retry_anchor"` matched that intentional success message and false-failed. | `scripts/ci/p6_install_matrix.ps1:213` | Narrowed regex to match actual errors only: `(?i)(KeyError[^\r\n]*retry_anchor\|no such column[^\r\n]*retry_anchor\|ERROR[^\r\n]*retry_anchor)`. |

### 7.3 Regression Test Added
- `tests/test_p6_key_migration.py::test_migration_message_is_recorded_in_default_app_log` — sets up `app_log.setup(log_file)` at default `WARNING` level, runs `keystore.migrate_env_key()`, asserts `"Moved NIKKI_LLM_API_KEY"` is written to `nikki.log`, and asserts the secret value is absent.

### 7.4 Before-and-After Verification
- **Before:**
  - `BUG1_LOG_CONTAINS_MOVED: False | log_bytes: 0`
  - `BUG2_LOG_MATCHES_RETRY_ANCHOR: True` (`WARNING nikki.core.db: Repaired reminders schema v4: added missing column(s) reminders.retry_anchor`)
- **After:**
  - `pytest` (8 files: `test_p6_key_migration`, `test_p6_completion`, `test_f09_reminder_schema_drift`, `test_p6r5_install_update_safety`, `test_p6r5_update_recovery`, `test_settings`, `test_core_keystore`, `test_keystore`): **`107 passed, 0 failed` (`39 s`, exit `0`)**
  - `ruff check nikki tests scripts`: **`All checks passed!` (exit `0`)**
  - `scripts/build_package.py --format check --slim`: **`PASS` (`396 MB` / `450 MB`, exit `0`)**
  - `main.py --self-check`: **`PASS` (exit `0`)**
  - PowerShell parser syntax check on `scripts/ci/p6_install_matrix.ps1`: **`PS_SYNTAX_OK`**
  - Regex check (accepts repair `WARNING`, rejects `KeyError` and `ERROR`): **`REGEX_CHECK_OK`**
  - **Note:** Changes are **uncommitted locally**; CI has **not** been re-run yet and is **not** claimed passing.

### 7.5 Release Code Review (Task 5)
Reviewed with no additional verified defects requiring edits: `nikki/core/updater.py`, `nikki/core/settings.py`, `scripts/sign_update.py`, `scripts/build_package.py`, `packaging/installer_slim.iss`. Only `nikki/core/keystore.py` required correction.

---

## 8. P7-R2 Final Validation & Closure Re-Check (2026-12-28)

### 8.1 Live Evidence Re-Verified

1. **CI (`DEP-01` — `ci/p6-install-test`):**
   - Latest remote run remains **`52313378543`** (`head_sha: 04b76825`, completed `2026-12-28T14:37:19Z`, conclusion: **`failure`** in `Install matrix`; all other steps succeeded).
   - Latest release tag run `51534614054` (`Build Release Packages`, tag `v4.2.2`, `head_sha: 0293b1a8`) also ended **`completed/failure`**.
   - Unauthenticated access returned HTTP **`403`** for job logs and HTTP **`401`** for `p6-clean-install-evidence` artifact download; `gh auth status` reports **not logged in**.
   - Local fixes in `nikki/core/keystore.py` and `scripts/ci/p6_install_matrix.ps1` remain **uncommitted**; per the strict "do not commit or push" rule, **CI could not be re-run in this session and is NOT claimed passing**.
2. **Authenticode Signing (`SEC-01`):**
   - `signtool.exe` present at `C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\signtool.exe`.
   - `Cert:\CurrentUser\My -CodeSigningCert`: **empty**.
   - `Cert:\LocalMachine\My -CodeSigningCert`: **empty**.
   - `Get-AuthenticodeSignature dist\Nikki_Slim_Setup_v4.2.2.exe`: **`NotSigned`** (`SignerCertificate` empty).
   - Live GitHub API confirms `license=NOASSERTION` (due to the extra third-party notice footer appended at `LICENSE` lines 23–26 after the standard MIT text).
3. **Final Manifest URL & Integrity (`dist/update_manifest_v4.2.2.json`, gitignored):**
   - `"version"`: `"4.2.2"` (matches `nikki/core/version.py`).
   - `"url"`: **`""` (empty)** — `updater.check_for_update()` returns `None` when `"url"` is empty.
   - **Live release asset mismatch:** The published GitHub Release asset `https://github.com/giribabu22/nikki/releases/download/v4.2.2/Nikki_Slim_Setup_v4.2.2.exe` is **`114,026,490` bytes**, whereas local `dist/Nikki_Slim_Setup_v4.2.2.exe` is **`113,790,382` bytes** (`SHA-256: 3CF63A5A123B00616BACF30358302900139ED885DB7C55B357407A9B88857B03`). Pointing the manifest URL at the existing uploaded asset without re-uploading would fail SHA-256/signature verification.
   - **UTF-8 BOM defect (FIXED 2026-12-28):** Previously started with `\xef\xbb\xbf`; rewritten as BOM-free UTF-8. Verified `BOM: False`, `requests.Response.json()` parses cleanly (`REQUESTS_JSON_OK: True`), `SHA256_MATCH: True`, `VALID_SIG: True`.
   - Ed25519 signature checks (decoding with `utf-8-sig`, pubkey `7d2y+YRrzHvl38MUm6QvF7GME6zp/Z0mXK4eies3AlY=`):
     - `SHA256_MATCH`: **`True`** (against local `dist/Nikki_Slim_Setup_v4.2.2.exe`)
     - `VALID_SIG`: **`True`** (`scripts/sign_update.py verify` → `VALID`; `updater.verify_signature` → `True`)
     - `WRONG_VERSION_REJECTED`: **`True`** (`4.2.3` and `9.9.9` → `INVALID` / `False`)
     - `BAD_SIG_REJECTED`: **`True`** (`INVALID==` and `AAAA` → `INVALID` / `False`)
     - `MISSING_KEY_REJECTED`: **`True`**
   - Private keys / `.env` tracked in Git (`git ls-files "*ed25519*" "*.pem" "*.key" ".env"`): **none**.
4. **Public Repository History (`SEC-11` / `H-1b` — commit `5a8b2539`):**
   - Live GitHub API: `giribabu22/nikki`, `private=False`, **`visibility=public`**, `license=NOASSERTION`.
   - `git ls-files .codex-tmp`: **`0`** files currently tracked on `HEAD`.
   - `git diff-tree --no-commit-id --name-only -r 5a8b2539` (**`7,461`** files total):
     - **`6,940`** files under `.codex-tmp/` (`p5r2-eager-control`, `p6r1-audit-20261223-a`, `p6r1-audit-20261223-b`, `p6r2-memory-a`, `p6r2-security-a`, `p6r2-security-b`), including **`6,392`** under `.codex-tmp/p5r2-eager-control/nikki/`.
     - **`5,197`** files under `.codex-tmp/p5r2-eager-control/nikki/assets/3d/` (`5,032` `.qad`, `132` `.mesh`, `18` `.qml`, `6` `.glb`, `4` `.png`, `3` `.jpg`, `1` `.json`, `1` extensionless; `5,178` non-text files). *(Supersedes the earlier `4,957` count in Section 6.4.)*
     - **`207`** files under `.codex-tmp/p5r2-eager-control/nikki/assets/sprites/`. *(Supersedes the earlier `1` count in Section 6.4.)*
     - **`0`** credential/key filenames matching `.env`, `secrets.json`, `id_rsa`, `*.pem`, or `*.key`.
   - `git-filter-repo` is **not installed** on this host, and rewriting public Git history requires explicit owner approval plus a coordinated force-push. **Not resolved in this session.**
5. **Local Regression Tests & Checks (re-run after `settings.py` fix):**
   - Registered `NIKKI_RESOURCE_MONITOR_INTERVAL_S` (`float`, default `10.0`, group `System`) in `nikki/core/settings.py`.
   - `.venv\Scripts\python.exe -m pytest tests/test_p6_key_migration.py tests/test_p6_completion.py tests/test_f09_reminder_schema_drift.py tests/test_p6r5_install_update_safety.py tests/test_p6r5_update_recovery.py tests/test_settings.py tests/test_core_keystore.py tests/test_keystore.py -q`
     → **exit `0`, `107 passed, 0 failed` (`30 s`)**.
   - `.venv\Scripts\python.exe -m ruff check nikki/core/settings.py` → **exit `0`**, `All checks passed!`.
   - `.venv\Scripts\python.exe scripts/build_package.py --format check --slim` → **exit `0`**, `Slim bundle size: 396 MB (budget 450 MB)`.
   - `.venv\Scripts\python.exe -m ruff check nikki/core/keystore.py tests/test_p6_key_migration.py scripts/sign_update.py scripts/build_package.py` → **exit `0`**, `All checks passed!`.
   - PowerShell syntax & regex check on `scripts/ci/p6_install_matrix.ps1` → `PS_ERRORS=0`, `REJECT_WARN=True`, `CATCH_KEYERROR=True`, `CATCH_ERROR=True`.

### 8.2 P7-R2 Acceptance Criteria Matrix

| Criterion | Status | Evidence / Reason |
|---|---|---|
| Slim bundle build & packaging validation (`< 450 MB`, `upx=False`) | **PASS** | `build_package.py --format check --slim` exit `0` (`396 MB` / `450 MB`); `dist/Nikki_Slim/Nikki.exe` (`22,562,457` B) and `dist/Nikki_Slim_Setup_v4.2.2.exe` (`113,790,382` B) present. |
| Ed25519 signing tool & local signature verification | **PASS** | `scripts/sign_update.py verify` and `updater.verify_signature()` pass valid sig and reject wrong version, bad sig, and missing key; zero private keys tracked in Git. |
| `SEC-03` essential permissions policy decision recorded | **PASS** | Approved 2026-12-28 (keep `ESSENTIAL_PERMISSIONS` defaulting to `True`). |
| Local `Install matrix` fixes & Ruff | **PASS** | `keystore.py:246` (`log.warning`), `p6_install_matrix.ps1:213` (narrowed regex, `PS_ERRORS=0`), Ruff exit `0` on all 4 P7-R2 Python files. |
| P7-R2 regression suite (8 test files, 107 tests) | **PASS** | `107 passed, 0 failed` (exit `0`, `30 s`) after registering `NIKKI_RESOURCE_MONITOR_INTERVAL_S` in `nikki/core/settings.py`; Ruff exit `0`. |
| Required CI checks (`DEP-01` — `ci/p6-install-test`) | **FAIL** *(blocked)* | Latest run `52313378543` (`04b76825`) ended **`failure`** in `Install matrix`; logs `403`, artifact `401`, `gh` not logged in; local fixes uncommitted and not pushed. |
| Windows Authenticode signing (`SEC-01`) | **FAIL** *(blocked)* | `Get-AuthenticodeSignature` reports **`NotSigned`**; no code-signing cert in `CurrentUser\My` or `LocalMachine\My`; `license=NOASSERTION`. |
| Final update manifest URL & format | **FAIL** *(blocked)* | UTF-8 BOM fixed (`BOM: False`, `requests.Response.json()` OK, `VALID_SIG: True`), **but** `"url"` is still `""` and published `v4.2.2` asset (`114,026,490` B) differs from local signed build (`113,790,382` B). |
| Public Git history (`SEC-11` / `H-1b`, commit `5a8b2539`) | **FAIL** *(blocked)* | Repo is **public**; `5a8b2539` retains `6,940` `.codex-tmp/` files (`5,197` under `assets/3d/`, `207` under `assets/sprites/`, `0` credential filenames); `git-filter-repo` not installed; owner decision required. |

### 8.3 Overall P7-R2 Assessment

**FINAL ASSESSMENT: FAIL (BLOCKED — NOT READY FOR PUBLIC RELEASE).**

### 8.4 Exact Next Actions Required From Owner

1. **DEP-01 (Owner action chosen 2026-12-28):** Commit/push the P7-R2 fixes (`nikki/core/keystore.py`, `scripts/ci/p6_install_matrix.ps1`, `tests/test_p6_key_migration.py`) to `ci/p6-install-test` and run `gh auth login` if inspecting failed logs or artifacts (`p6-clean-install-evidence`). No commit/push performed by agent.
2. **SEC-11 / H-1b (Owner action chosen 2026-12-28):** Switch `giribabu22/nikki` to **Private** in GitHub Settings → General → Danger Zone. (Re-verify with `gh repo view --json nameWithOwner,visibility` afterwards.)
3. **SEC-01 & Final Manifest URL (Pending / external):** No change made to `LICENSE` (user skipped). Once an Authenticode certificate is provisioned (or SignPath Foundation is configured), sign `dist/Nikki_Slim_Setup_v4.2.2.exe`, upload it to GitHub Releases so the published asset matches the local build, and regenerate `dist/update_manifest_v4.2.2.json` as BOM-free UTF-8 with the final HTTPS `"url"`.
4. *(Resolved 2026-12-28)* `NIKKI_RESOURCE_MONITOR_INTERVAL_S` registered in `nikki/core/settings.py`; `107/107` pass.
