# Nikki Browser Bridge (Optional MV3 Extension)

Zero-install Rust UIA remains Nikki's default browser backend. This optional Manifest V3 extension upgrades `mybrowser_*` on **Chrome 136+** and **Edge** without `--remote-debugging-port` on your default profile.

## What it adds
- Clean DOM snapshots including open **Shadow DOM**
- SPA-safe form fills (native `value` setter + `input`/`change` events + readback verification)
- Guarded clicks with explicit `submit_guarded` protection for submit/pay/delete actions
- URL stripping (`username:password@`, `#fragment`, sensitive query params)
- Automatic blocks on private/Incognito tabs, `chrome://`/`edge://`/`file://`, private/local IPs, password forms, 2FA, and banking pages

## Local installation (Windows / Chrome 136+ or Edge)
1. Open `chrome://extensions` (or `edge://extensions`), enable **Developer mode**, click **Load unpacked**, and select `extensions/nikki-browser-bridge`.
2. Copy the assigned **Extension ID**.
3. Generate the Native Messaging manifest (dry-run by default):
   ```powershell
   python scripts/register_browser_bridge.py --extension-id <YOUR_EXTENSION_ID>
   ```
   Pass `--write` to write the manifest JSON and print the `HKCU` registry command for Chrome/Edge.
4. Keep Nikki running so `data/browser_bridge.json` exists with the authenticated loopback relay port & token.
