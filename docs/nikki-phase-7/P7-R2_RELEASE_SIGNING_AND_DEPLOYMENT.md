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
  - [x] Signed manifest created & verified: `dist/update_manifest_v4.2.2.json` (`# Verified locally: True`).
  - [ ] External step: provision Windows Authenticode cert (EV/OV or SignPath Foundation) and sign `dist/Nikki_Slim_Setup_v4.2.2.exe`.
- [ ] Run and pass `p6-clean-install.yml` (`DEP-01`).
- [x] Record owner decision for `SEC-03` (2026-12-28): **Approved — keep `ESSENTIAL_PERMISSIONS` defaulting to `True`**; all non-essential permissions (`browser_agent`, `comms_send`, `camera_access`, `screen_inspection`, `network_lookup`) remain strictly opt-in (`False`).
- [x] Record owner decision for `SEC-11` / `H-1b` (2026-12-28): **Approved — accepted for private repo / defer Git history rewrite of `5a8b2539` until public release.**
- [ ] Commit reviewed Phase 6 + Phase 7 working-tree changes cleanly.
- [x] Build fresh `v4.2.2` slim installer: `.venv\Scripts\python.exe scripts/build_package.py --format pyinstaller --slim && --format check --slim && --format inno --slim`.
  - Bundle: `dist/Nikki_Slim/` (`396 MB`, budget `450 MB`, `upx=False`, zero `phonemizer`/`espeak` files bundled).
  - Installer: `dist/Nikki_Slim_Setup_v4.2.2.exe` (`108.5 MB`, budget `130 MB`).
  - SHA-256: `3CF63A5A123B00616BACF30358302900139ED885DB7C55B357407A9B88857B03`.
  - Frozen `--self-check`: `ok: true` (`app_version: "4.2.2"`, isolated temp `NIKKI_WRITABLE_ROOT`).
- [ ] Sign the installer (Authenticode + `scripts/sign_update.py sign`).
- [ ] Smoke-test the signed `v4.2.2` installer on a clean Windows 11 (and Windows 10 if supported) machine.
