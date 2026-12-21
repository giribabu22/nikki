# Nikki Windows CUA proof of concept

This standalone Python CLI uses [TryCua's native Windows SDK](https://github.com/trycua/cua/tree/main/libs/cua-driver/python). It imports Nikki's observation type, policy classifier, window guard and approval broker. Nikki's production driver, task runner, package dependencies and entry points stay unchanged. No VM, Docker, model or cloud API key is required for the built-in instructions.

## Start on Windows 11

Use a signed-in Windows x64 desktop and Nikki's Python 3.11 environment. From the repository root, install the optional wheel once in its own directory. Skip the first command if it is already installed.

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --target .venv\cua-poc cua-driver==0.73.7
.\.venv\Scripts\python.exe -m poc.windows_cua --check
.\.venv\Scripts\python.exe -m poc.windows_cua "open Calculator then inspect"
```

The check starts the embedded runtime, lists its tools and checks the window query with a nonexistent process ID. The last command previews the plan. Neither requests a screenshot or sends input.

For a real run, start the following command from a terminal. Use a clean desktop with disposable data. It will ask for observation consent, then prompt for each change. Type `yes` only after reviewing the target, operation and content. Other answers stop the run. Press Ctrl+C to stop requesting further actions. Already delivered input cannot be recalled.

```powershell
.\.venv\Scripts\python.exe -m poc.windows_cua --live --interactive
```

At **APPROVAL**, enter `yes` to approve just that operation. Enter or `no` cancels it. The Notepad demo requests four separate approvals after session consent, for creating the empty file, launching Notepad, typing and saving. Choose a filename that is not already open.

At **TASK**, enter an instruction or type `examples` to see sample tasks. Use `exit` or a blank line to end the session. A failed task cancels its remaining steps and returns to TASK. Review any partial changes before continuing. For one instruction, omit `--interactive` and enter it at the prompt. This avoids PowerShell stripping embedded quotes.

```text
list windows
observe desktop
open Calculator then inspect
click Seven then verify "7"
inspect Calculator then maximize then minimize then restore
open Paint then inspect
open Notepad and write "Meeting summary. Review the demo on Friday." and save as meeting.txt
create folder review
open Settings then inspect
browse https://example.org then verify "Example Domain"
```

Use the labels from `inspect` in the app's language. The CLI rejects missing or ambiguous targets. Use `focus Window title` to switch to a particular window. Launch names include Notepad, Calculator, Paint, File Explorer, Settings, Chrome and Edge. The OS must resolve the name. Existing multi-window apps may refuse ambiguous launches.

- **Desktop** — CUA captures the screen or a selected window. The built-in planner uses Windows accessibility names, values and observed text. The optional model can also interpret image pixels. Window coordinates start at the top left of the native window capture. Examples include `move to 50,80`, `double-click 80,90`, `right click 80,90`, `scroll down at 150,250`, `drag 30,40 to 100,120`, `press ctrl+a` and `type "Hello"`. Choose coordinates appropriate to your scratch window. A drag stays within one window.
- **Windows** — CUA handles launch and focus. Minimize, maximize and restore use Win32 on the approved window handle. Settings changes use visible controls. Direct filesystem operations are limited to creating a folder or a new text file in a unique directory under Windows Temp. The Notepad demo creates an empty file exclusively, opens it, requests foreground typing and Ctrl+S, then compares the full saved contents. It prints the path. Files remain there after exit, including an empty file if a later step is declined. No general file deletion, shell, app termination or registry tool is exposed.
- **Web** — Use `browse https://...` to start a [fresh CUA-managed Chromium profile](https://cua.ai/docs/cua-driver/guides/browsers) and bind exactly one active tab. A system installation of Chrome or Edge is needed. Use `inspect`, `fill "Name" with "Demo"`, `click Next` and `verify "Thank you"` on a disposable form. Direct browser launches through `open Chrome` or `open Edge` are ordinary desktop apps and may use your personal profile. Use `browse` for isolated web tasks. The POC checks explicit destinations and observed URLs. It does not intercept network traffic or prevent all redirects. Use trusted demo sites only.

## Multi-step plans with Nikki's local models

Preview a free-form goal without opening the desktop driver.

```powershell
.\.venv\Scripts\python.exe -m poc.windows_cua --planner local "Launch Calculator, maximize it, minimize it, restore it, then open Paint and inspect it. Create a folder named Meeting Notes."
```

In live mode, the default `--planner auto` runs exact commands directly and sends other instructions to Nikki's local text planner. Start a task with `ai ` to explicitly request local planning. Use `--planner local` to use the model for every ordinary task or `--planner direct` to disable model calls. The CLI checks Nikki's configured local server first, then uses Nikki's Ollama manager to select an installed chat model. Text planning uses only the task text, with no cloud fallback. An unavailable model or invalid plan stops that task.

At TASK, enter a single goal or join exact commands with semicolons.

```text
open Calculator; maximize; minimize; restore; open Paint; inspect; create folder Meeting Notes
```

Alternatively enter `batch` at TASK, paste one exact instruction per line and submit a blank line. Enter `cancel` to discard the batch. Batch always uses the direct parser. Each plan supports up to 20 steps. Review the numbered plan since a model can omit or misinterpret instructions. A refusal or failure cancels the remaining steps. Input at APPROVAL is never queued as a new task.

## Optional vision planning

Run a vision-capable OpenAI-compatible model server you trust on 127.0.0.1. Supply its model ID and port. For example, replace LOCAL_MODEL below.

```powershell
.\.venv\Scripts\python.exe -m poc.windows_cua --live --model LOCAL_MODEL --port 1234
```

The model receives the goal, completed commands, accessibility text and the latest available image. It can propose one supported instruction at a time for up to 12 turns. The first turn has no screenshot. The parser and approvals still apply. The model must finish with a text check or a saved note. Without a model, use the phrases in `--help` and quote literal text. A meeting summary must be supplied or generated from details you give the model.

## Boundaries and evidence

This is a separate, interactive experiment. It reads Nikki's automation policy and uses a temporary approval store. It does not run the entire production gateway or inherit all Hub permission switches. The CLI requests its own consent. It never exposes arbitrary SDK calls to the model. Scratch creation uses a separate path check and confirmation. Treat the terminal as private. It displays actions and can include typed content. Keep passwords and private material off the desktop. Full desktop images may include other apps. The CLI does not save images, but a local model server can log or forward inputs.

The POC refreshes the target before input, checks window identity, compares state and resolves new element references. An explicitly stale reference allows one fresh approval and retry. Uncertain inputs are never replayed. The runner polls for observable effects. A visual change alone cannot establish that a task succeeded. Add a specific `verify "..."` check or use file readback. Animations, language differences, focus changes, inaccessible controls and unsupported background input can prevent verification.

Run the separate automated suite with `.\.venv\Scripts\python.exe -m pytest poc/windows_cua`. Its desktop, browser and model are simulated. Set `CUA_POC_SCHEMAS` to a JSON file produced by the SDK's `list_tools_json()` to validate the simulated calls against the native schemas with jsonschema.

The CLI prints completed and attempted steps, wall time, action approval wait, process CPU seconds, peak working set and median SDK call latency. These exclude separate apps and model server resources. On this Windows host, five fresh `--check` processes all succeeded with median 134 ms wall time, 125 ms CPU time and 46.4 MiB peak working set. Timing covers SDK initialization, inventory and shutdown after Python imports. Desktop task latency and reliability still require live trials.
