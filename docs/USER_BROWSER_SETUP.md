# Let Nikki work in your own Chrome or Edge (optional)

Normally Nikki's tasks run in her own browser, which has its own profile. This option lets a task
work in a tab of **your** Chrome or Edge, where you're already signed in. It's off by default, and
only tasks that mention it ("in my browser", "in my Chrome", "this tab") use it.

## What you need

1. **Node.js 20 or newer:** `node --version`.
2. **The Playwright extension** installed in the Chrome or Edge profile you want to share. Install it as
   the [setup notes](https://github.com/microsoft/playwright/tree/main/packages/extension#readme)
   describe.
3. Fetch the bridge once, because the first download takes a few minutes:
   `npx -y @playwright/mcp@0.0.86 --version`.
4. In Hub › Tasks › Web search, tick **Let tasks that say 'my browser' use the tab I share in Chrome or
   Edge**, then **Save**. Or set `NIKKI_USER_BROWSER=extension` in `.env`.

The first task that uses it starts Microsoft's Playwright MCP bridge
(`npx -y @playwright/mcp@0.0.86 --extension`). The extension then asks you which tab to share. You have about two minutes to choose. The
bridge connects only through the extension. Nikki never opens a remote-debugging port and never
attaches to a browser you didn't share.

## What Nikki may do there

| Action | Rule |
|---|---|
| Read the page, list tabs, switch tabs, go back | Runs without asking |
| Open a web address | Asks first (unless "Ask before every desktop app action" is off). Private and blocked addresses are refused |
| Click anything | Always asks, naming the exact element |
| Type text | Always asks, showing the text with numbers masked |
| Type into password, card, PIN or code fields | Never |
| Press Enter | Always asks, because it may submit a form |
| Other keys | Only Tab, Escape, arrows, Page Up/Down, Home and End |

An approval covers the element as it was when you said yes. If the page changes before Nikki acts,
she asks again. "Stop everything" (Ctrl+Alt+Shift+X) ends the task at once.

## Version

The bridge version is pinned (`@playwright/mcp@0.0.86`), so an update can't arrive unannounced in a
tool that has your logins. `NIKKI_USER_BROWSER_MCP` overrides it. Change it deliberately.
