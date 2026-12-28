# Nikki on macOS and Linux

Nikki started on Windows. This page covers what's different on a Mac or a
Linux PC: which file to download, the one extra step macOS needs, what
Nikki sets up on her first run, and what still works only on Windows.

## Which file to download

| Computer | File from the [Releases page](https://github.com/giribabu22/nikki/releases) |
| :--- | :--- |
| Mac with Apple silicon (M1 or later), macOS 14 or newer | `Nikki_v…_macOS_arm64.dmg` |
| Mac with an Intel processor | `Nikki_v…_macOS_x86_64.dmg` |
| Ubuntu, Debian, Linux Mint | `nikki-slim_…_amd64.deb` |
| Other Linux | `Nikki_v…_linux_x86_64.tar.gz` |

To find out which Mac you have, open the Apple menu → About This Mac and
look at "Chip" or "Processor".

Linux builds need a 64-bit Intel or AMD PC running Ubuntu 22.04 or newer,
or another system with glibc 2.35 or newer (Debian 12, Linux Mint 21,
Fedora 36 and later). Install the `.deb` with
`sudo apt install ./nikki-slim_…_amd64.deb`, then start Nikki from your
app menu or by running `nikki`. To use the `.tar.gz`, unpack it anywhere
and run `./launch_nikki.sh` in that folder.

## Opening Nikki on a Mac for the first time

Releases are signed with an Apple Developer ID only when the maintainers
have set that up (see [below](#signing-macos-releases)). Until then macOS
blocks the first open with "Apple could not verify Nikki is free of
malware". To open her anyway:

1. Open the `.dmg` and drag Nikki into Applications.
2. Open Nikki. When macOS shows the warning, click **Done**.
3. Open **System Settings → Privacy & Security**, scroll down to the
   message about Nikki, click **Open Anyway** and confirm with your
   password.

Or run this once in Terminal:

```
xattr -dr com.apple.quarantine /Applications/Nikki.app
```

When Nikki asks for the microphone, allow it so she can hear you. She
asks for the camera only if you turn on face unlock or hand gestures.

## What Nikki sets up on her first run

- **Her voice.** A small window downloads her voice files (about 10 MB)
  and closes by itself. The first time she speaks she also downloads her
  voice model (about 340 MB). If you skip the small window, install the
  voice later from the Hub's **AI Brain** page.
- **Her offline brain.** So she can answer without a cloud API key,
  Nikki installs Ollama for you, with no admin password, and downloads a
  small model:
  - macOS: Ollama.app (about 240 MB) goes into your own
    `Applications` folder (`~/Applications`).
  - Linux: Ollama (about 1.7 GB) goes into `~/.local/share/Nikki/ollama`.

  If you already have Ollama (from ollama.com or Homebrew), Nikki uses
  it.

## Linux desktops that use Wayland

Ubuntu and Fedora start Wayland by default, and Wayland doesn't let an
app place its own windows or keep them on top. Nikki needs both to float
over your desktop, so on Wayland she runs through XWayland, which these
desktops include. To try Wayland anyway, start her with
`QT_QPA_PLATFORM=wayland nikki`.

## What works only on Windows

Chat, voice, reminders, web lookups, the avatar, and opening apps and
folders are built to work on every system. These features use Windows'
own programming interfaces and don't work on macOS or Linux yet:

- moving, snapping, focusing or closing other apps' windows
- the talk-from-anywhere hotkey
- reading text from other apps' windows and the screen (including OCR)
- locking the screen
- reacting to notifications and to music that's playing
- Windows' built-in voice, used when her own voice isn't installed

Volume, media keys and screenshots work by sending keys and capturing the
screen. On a Mac they need Nikki to be allowed under **Privacy & Security
→ Accessibility** and **Screen Recording**.

## Signing macOS releases

The build pipeline (`.github/workflows/build.yml`) signs, notarizes and
staples the Mac app when these repository secrets are set. It needs a
paid Apple Developer account.

| Secret | What it is |
| :--- | :--- |
| `MACOS_SIGNING_IDENTITY` | The certificate's name, such as `Developer ID Application: Your Name (TEAMID)` |
| `MACOS_CERTIFICATE_P12` | The Developer ID Application certificate exported as `.p12`, base64-encoded (`base64 -i certificate.p12`) |
| `MACOS_CERTIFICATE_PASSWORD` | The password chosen when exporting the `.p12` |
| `APPLE_ID` | The Apple ID email of the developer account |
| `APPLE_TEAM_ID` | The 10-character team ID |
| `APPLE_APP_PASSWORD` | An app-specific password for that Apple ID (created at appleid.apple.com) |

Without them the Mac app is still built, just not signed with a Developer
ID, and users open it as described above.
