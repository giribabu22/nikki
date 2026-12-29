# Third-party notices

Nikki's source code and documentation are MIT-licensed (see `LICENSE`).
The assets below come from elsewhere and keep their own terms.



## Bundled 3D models (`nikki/assets/3d`)

| Asset | Where it's from | Terms |
|---|---|---|
| `RobotExpressive.glb`, `robot/` | three.js examples (`examples/models/gltf/RobotExpressive`), by Tomás Laulhé (Quaternius), modifications by Don McCurdy | CC0 1.0 (public domain) |

Public Windows builds (`packaging/nikki.spec`) bundle only the CC0 `Robot` model (`robot/`).

## Excluded from public installers / not distributed

These assets remain excluded from public Windows binary installers (`packaging/nikki.spec`) because their third-party redistribution terms differ from MIT or aren't cleared for standalone redistribution:

- Mixamo models and retargeted clips (`Michelle.glb`, `michelle/`, `Xbot.glb`, `xbot/` -- Mixamo content, Adobe terms)
- the CloneX model and animation set (`nikki/assets/3d/clonex/`)
- the anime "Mira"/Nikki model (`nikki/assets/3d/mira/`, `mira.glb`, `kakeruze.glb`)
- `nikki/assets/sprites/nikki-model.glb` and the turnaround art used by `scripts/nikki_girl_preview.py` (`nikki/assets/art/`)

If you have local copies in a source checkout with the right to use them, `avatar_3d.installed_models()` discovers them automatically.

## Kokoro voice

- `nikki/assets/voice/kokoro_vocab.json` is the Kokoro-82M v1.0 phoneme
  vocabulary (hexgrad/Kokoro-82M, Apache-2.0), as shipped by kokoro-onnx
  (thewh1teagle, MIT). `nikki/interaction/kokoro_voice.py` follows
  kokoro-onnx's inference steps (MIT) and librosa's silence-trim rule (ISC).

## Downloaded at runtime (not bundled)

- **Kokoro-82M** voice model and voice styles (`kokoro-v1.0.onnx`,
  `voices-v1.0.bin`, from the kokoro-onnx release `model-files-v1.0`),
  fetched on first use and checked against pinned SHA-256 sums.
  Apache-2.0.
- **OmniVoice** text-to-speech weights (`k2-fsa/OmniVoice` on Hugging Face),
  fetched on first run only when `NIKKI_TTS_BACKEND=omnivoice`. They're
  under their own license.
- Python packages from `requirements.txt`, each under its own license.

### GPL components of the Kokoro voice

Kokoro's text-to-phoneme step uses **phonemizer** (GPL-3.0) driving the
**espeak-ng** library from **espeakng-loader** (espeak-ng is GPL-3.0). They're
listed in `requirements.txt` for local source installs, while the public
Windows build (`packaging/nikki.spec`) explicitly excludes `phonemizer` and
`espeakng_loader` so the distributed installer remains under MIT terms.
Without them installed, Nikki automatically falls back to Windows' built-in voice.

## Native computer-control sidecar (`native/nikki-ctl`, optional)

- `native/Cargo.toml` is a clean-room, MIT-licensed Nikki-owned Rust workspace
  consisting of five workspace crates (`nikki-ctl`, `nikki-uia`,
  `nikki-desktop`, `nikki-browser`, and `nikki-vision`). It links **zero**
  BUADive crates and **zero** `arboard`/`tiny-skia`/`fontdue`/`rune`
  dependencies.
- **Transitive Windows Cargo dependencies (54 reachable packages via
  `native/Cargo.lock`, all permissive):**
  - 42 `MIT` / `MIT OR Apache-2.0` / `Apache-2.0 OR MIT` (including the 5
    Nikki workspace crates)
  - 8 `MIT`/`Apache-2.0`/`Zlib`/`0BSD`/`Unlicense` disjunctive crates
    (`adler2@2.0.1`, `bytemuck@1.25.2`, `byteorder-lite@0.1.0`,
    `memchr@2.8.4`, `miniz_oxide@0.8.9`, `miniz_oxide@0.9.1`,
    `zune-core@0.5.6`, `zune-jpeg@0.5.19`)
  - `zlib-rs@0.6.10` (`Zlib`, via `image` PNG support)
  - `moxcms@0.8.2`, `pxfm@0.2.5` (`BSD-3-Clause OR Apache-2.0`, via `image`)
  - `unicode-ident@1.0.27` (`(MIT OR Apache-2.0) AND Unicode-3.0`, build-time
    proc-macro dependency)
- **Optional bundling:** On Windows, `packaging/nikki.spec` includes
  `nikki.agent.drivers.rust_ctl` in `hiddenimports` and appends the release
  `nikki-ctl.exe` binary to `binaries` **only** when `NIKKI_BUNDLE_CTL=1` is
  explicitly set and the binary exists at build time. PyInstaller builds
  succeed without it, and Nikki continues operating with its Python
  `WindowsDriver` when absent (default `NIKKI_COMPUTER_BACKEND=python`).
  Before setting `NIKKI_BUNDLE_CTL=1` for public releases, retain the required
  permissive crate notices (e.g. `Zlib` for `zlib-rs`, chosen `BSD-3-Clause` or
  `Apache-2.0` text for `moxcms`/`pxfm`, and `MIT`/`Apache-2.0` notices) and
  complete binary signing.
