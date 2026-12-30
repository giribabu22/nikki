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

## Native computer-control sidecar (`native/nikki-ctl`)

- `native/Cargo.toml` is a clean-room, MIT-licensed Nikki-owned Rust workspace
  consisting of five workspace crates (`nikki-ctl`, `nikki-uia`,
  `nikki-desktop`, `nikki-browser`, and `nikki-vision`). It links **zero**
  BUADive crates and **zero** `arboard`/`tiny-skia`/`fontdue`/`rune`
  dependencies.
  - Design-reference note: architectural concepts for Windows UIA/desktop
    control were informed by prior comparison against `AliSharjeell/BUADive`
    (MIT; no upstream crates or source files are bundled here). Some data
    structures and the change-detection frame layout closely follow that
    project, so its licence is reproduced here:

    ```text
    MIT License

    Copyright (c) 2026 Ali Sharjeel

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
    ```
- **Transitive Windows Cargo dependencies (51 unique reachable packages:
  46 external + 5 workspace `nikki-*`, verified via
  `cargo tree --manifest-path native/Cargo.toml --target x86_64-pc-windows-msvc -e normal,build`,
  all permissive):**
  - 40 `MIT` / `MIT OR Apache-2.0` / `Apache-2.0 OR MIT` (9 `MIT`, 29 `MIT OR Apache-2.0`,
    2 `Apache-2.0 OR MIT`; includes the 5 Nikki workspace crates)
  - 8 `MIT`/`Apache-2.0`/`Zlib`/`0BSD`/`Unlicense` disjunctive crates
    (`adler2@2.0.1`, `bytemuck@1.25.2`, `byteorder-lite@0.1.0`,
    `memchr@2.8.4`, `miniz_oxide@0.8.9`, `miniz_oxide@0.9.1`,
    `zune-core@0.5.6`, `zune-jpeg@0.5.19`)
  - 2 `BSD-3-Clause OR Apache-2.0` crates (`moxcms@0.8.2`, `pxfm@0.2.5`, via `image`)
  - 1 `(MIT OR Apache-2.0) AND Unicode-3.0` crate (`unicode-ident@1.0.27`, build-time
    proc-macro dependency)
- **Bundling:** On Windows, `packaging/nikki.spec` and `packaging/nikki_slim.spec`
  always include `nikki-ctl.exe`, because it is Nikki's only desktop and browser
  engine there; a build stops when the binary is missing.
  For public releases, retain the required
  permissive crate notices (e.g. chosen `BSD-3-Clause` or `Apache-2.0` text for
  `moxcms`/`pxfm`, `Unicode-3.0` for `unicode-ident`, and `MIT`/`Apache-2.0`
  notices) and complete binary signing.
