# Nikki shell (Tauri)

A light desktop shell for Nikki: a Rust core, the OS web view, a tray icon and a chat window. The Python brain runs as a hidden helper (`main.py --api-only`) that prints one JSON line (port and token) on a private pipe. The token stays in Rust; the page only calls the `chat` and `status` commands.

Build: `npm install`, `npx tauri icon ../nikki/assets/nikki.png`, then `cargo build --release` in `src-tauri`.

Run from source: set `NIKKI_PYTHON` to the project's Python and `NIKKI_ROOT` to the repo root. For a packaged brain, set `NIKKI_BRAIN_EXE` to `Nikki.exe`.
