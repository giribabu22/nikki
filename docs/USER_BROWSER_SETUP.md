# Nikki in your own browser

On Windows, Nikki's web tasks run in the Chrome, Edge or other Chromium browser you already have
open. There is nothing to install: the Rust engine `nikki-ctl.exe` works the page with real mouse
and keyboard input. Turn it on with **Do web tasks for me** in Hub > Permissions.

By default she opens a new tab and works only there. If you say "in my browser", "in my Chrome" or
"this tab", she may use the tab you are on.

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
| Private or incognito windows | Never |

An approval covers the element as it was when you said yes. If the page changes before Nikki acts,
she asks again. "Stop everything" (Ctrl+Alt+Shift+X) ends the task at once.
