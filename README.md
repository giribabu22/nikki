# Nikki (v2)

A modernized, cross-platform rewrite of the original `assistant_Nikki.py` /
`start.py` project. Speech in, speech out, a few browser-driven actions --
rebuilt on current dependencies with Playwright instead of Selenium, and
presented as a floating tap-to-talk bubble instead of a console window.

Plans, design references and audits: [docs/INDEX.md](docs/INDEX.md).

## What changed from the original project

- **Dependencies**: the old `requirements.txt`/`Pipfile` were full `pip
  freeze` dumps of an entire Ubuntu desktop (`apturl`, `systemd-python`,
  `dbus-python`, `python-apt`, ...). [requirements.txt](requirements.txt)
  here only lists what the code actually imports, at current versions.
- **Cross-platform**: no `dbus` import, no `os.system('sudo apt-get ...')`
  fallback chains, no hardcoded `/home/prem/...` paths. Paths come from
  [nikki/core/config.py](nikki/core/config.py) and resolve relative to the project or
  to `.env` settings.
- **Selenium -> Playwright**, for the flows that truly need to click a live
  page (YouTube Music play, Google Meet join, book search). See the docstring
  at the top of [nikki/automation/browser.py](nikki/automation/browser.py) for why this is lighter
  to operate (no chromedriver binary to manage, less boilerplate,
  auto-waiting). The old demo-blog flow was removed -- its Heroku target
  (exploring-blog-app.herokuapp.com) died when Heroku killed free dynos in
  2022.
- **Selenium dropped entirely** for everything that was just "open a URL" or
  "read a page": Google/YouTube search opens via the stdlib `webbrowser`
  module, and weather/time/who-is/news use `requests` + `BeautifulSoup`
  directly (this is unchanged from the original, which already did this part
  without a browser).
- **No stored Google/Instagram password.** The original automated typing
  your Google password into Google's login form via Selenium -- a pattern
  Google actively blocks/flags, and it meant a plaintext password living in
  `.env`. Instead, log into Google (and anything else you want a persistent
  session for) once by hand in the window Nikki opens; Playwright's
  persistent profile (`.browser_profile/`) keeps you signed in across runs,
  same as staying logged into a normal browser.
- **Meeting auto-join** now reads from a plain local `data/meetings.json`
  file instead of silently re-scraping Google Meet's homepage every loop
  (the old CSS class it depended on, `wKIIs`, is a webpack-generated name
  that Google changes often). The scrape still exists as an explicit,
  best-effort "collect my meetings" action -- see
  [nikki/companion/meetings.py](nikki/companion/meetings.py).
- **Instagram DM / blog-comment automation from the old `assistant_Nikki.py`
  was dropped**, not ported. That file turned out to be an earlier, abandoned
  draft that `start.py` never actually imported -- `module/lib.py` +
  `service/alg.py` was the code that really ran, and that's what this rewrite
  is based on.

## New in v2: face gate, hand-gesture mouse, open-any-app

- **Face gate + greet-by-name** ([nikki/interaction/face_auth.py](nikki/interaction/face_auth.py)):
  OpenCV's built-in LBPH recognizer (via `opencv-contrib-python`) checks who's
  in frame on startup before Nikki responds to anything, if
  `NIKKI_AUTH_REQUIRED=true` -- and if it recognizes an enrolled face, Nikki
  greets that person by name ("Hello, Prem!"). **This is a convenience gate,
  not real security** -- LBPH is not spoof-resistant (a photo can pass) and
  can be fooled by lighting/angle changes. Because a bad camera read could
  otherwise lock you out permanently, a failed face match always falls back
  to a spoken passphrase (`NIKKI_FALLBACK_PASSPHRASE`, greeted using
  `NIKKI_OWNER_NAME` since a passphrase match doesn't tell Nikki who's
  actually there); if you leave `NIKKI_AUTH_REQUIRED=false` (the default)
  this is skipped entirely. Deliberately not using the `face_recognition`/
  `dlib` package here -- it needs a CMake + C++ build toolchain that's a
  common source of Windows install failures; LBPH ships in
  `opencv-contrib-python` as a prebuilt wheel.
  Multiple people can be enrolled, each under their own name, and are all
  recognized against one shared model: `python -m nikki.face_auth "Name"`,
  or right-click the bubble -> "Re-enroll face" to add someone without a
  terminal.
- **Head-steered mouse + hand-gesture clicks** ([nikki/perception/gestures.py](nikki/perception/gestures.py)):
  MediaPipe FaceMesh + hand-tracking + `pyautogui`. Turning/tilting your head
  away from center steers the cursor joystick-style (further off-center =
  faster, centered = stopped); the hand handles everything else at the same
  time -- thumb+index pinch = left click (hold = drag), thumb+middle pinch =
  right click, thumb+pinky pinch raised/lowered = zoom in/out (Ctrl+scroll),
  index+middle raised and held together, then raised/lowered = scroll, open
  palm held = pause hand gestures. Off by default, toggled with "Nikki,
  start/stop gesture control" since it drives your real OS cursor while
  running; say "recenter" if the cursor drifts, "precision mode" for small
  targets. `NIKKI_GESTURE_CURSOR_SPEED` / `NIKKI_GESTURE_DEADZONE_DEG` tune the
  feel, and `python scripts/gesture_diagnostics.py` shows live what it sees
  (head offset, pinch distances vs thresholds, hand shape) without touching
  the real cursor. `pyautogui`'s corner fail-safe stays on: yank the cursor
  into any screen corner to kill it instantly if a gesture misfires.
  Pinned to `mediapipe==0.10.18` -- mediapipe 1.0+ removed the
  `solutions.hands` API this module uses in favor of a new Task API, so
  don't casually bump this dependency without a rewrite.
- **Open any installed app by name** ([nikki/automation/app_launcher.py](nikki/automation/app_launcher.py)):
  indexes your Start Menu shortcuts (same list the Windows key search uses)
  and fuzzy-matches what you say. "Nikki, open chrome" / "Nikki, open vs code".

## New in v3: it remembers you, has more moods, and reacts to the room

- **Relationship memory** ([nikki/ai/affection.py](nikki/ai/affection.py)): a
  persistent affection score (data/affection.json) that grows when you tap
  it, have conversations, win mini-games, or say "good job", and slowly
  cools if it's ignored for days. It only ever colors *flavor* (greetings,
  "how do you feel" answers, a mood weighting nudge) -- never access
  control. Ask "do you love me" to hear where things stand.
- **12 moods instead of 4** ([nikki/ai/moods.py](nikki/ai/moods.py)): excited,
  silly, grumpy, nervous, content, proud, grateful, and shocked join the
  original happy/curious/sleepy/playful -- each mapped onto the *existing*
  sprite clips (excited paces in place via the walk clip; content/sleepy
  lounge via the sleepy clip), with its own glow tint, walk speed, sit
  chance, and idle remarks. Hour-weighted mood drift is all in one table.
- **Dances to music** ([nikki/companion/music_sense.py](nikki/companion/music_sense.py)): pycaw
  watches audio sessions; when a song is actually playing and the pet is
  idle, it sometimes does a little jig (walk clip sped up) and says a line.
  Never during a conversation or a walk, and at most every couple of
  minutes. Windows only; degrades to off elsewhere.
- **Birthday + holiday awareness** ([nikki/companion/special_days.py](nikki/companion/special_days.py)):
  set `NIKKI_BIRTHDAY=MM-DD` and it greets you on the day; a fixed-date
  holiday calendar (New Year, Valentine's, Christmas, ...) plus Easter
  (computed exactly) and a small lookup table of Diwali/Eid dates gets a
  line too -- see "New in v4" below for the movable-feast details. Said
  once per day, tracked in data/celebrated.json.
- **Voice mini-games** ([nikki/companion/games.py](nikki/companion/games.py)): "guess the
  number", "rock paper scissors", "trivia", and "word guess" (hangman-style),
  spoken end to end. Winning earns affection.
- **Window-avoidance while wandering** ([nikki/perception/window_avoid.py](nikki/perception/window_avoid.py)):
  wander targets prefer spots that don't sit on top of another app's
  window (win32gui), retried a few times before settling -- best-effort,
  never something that blocks moving. Windows only.
- **Ambient presence scan** ([nikki/perception/presence.py](nikki/perception/presence.py)):
  opt-in (`NIKKI_PRESENCE_SCAN=true`), face-*detection-only* -- nothing
  stored or recognized, just "is anyone in the room", so the pet can say
  "Oh, hi there!" when you walk in. OFF by default; skips while gesture
  control is using the camera.
- **Idle variety**: stretch/yawn/hum moments mixed into the idle chatter
  (text + audio only, no new art).
- **Tap/speech safety fix**: listening now has a start-timeout, so a silent
  tap settles back to idle in a few seconds instead of holding the mic open
  forever (also what keeps the voice mini-games from hanging).

All of these are tested with a small pytest suite under [tests/](tests/) (`pip
install pytest` if you haven't; run `.venv/Scripts/python -m pytest tests/`).

## New in v4: reminders, more games, movable feasts, clipboard, notifications

- **Voice reminders/timers** ([nikki/companion/reminders.py](nikki/companion/reminders.py)):
  "remind me in 10 minutes to stretch" (either order -- "remind me to check
  the oven in an hour" works too). Persisted to data/reminders.json so a
  restart doesn't drop one; the once-a-minute background tick fires anything
  due and speaks it, so a sub-minute reminder can land up to that tick's
  granularity late.
- **Two more mini-games** ([nikki/companion/games.py](nikki/companion/games.py)): "play trivia"
  (a few general-knowledge questions, loose-match answers) and "word guess"
  / "hangman" (guess a word one letter at a time).
- **Movable-feast holidays** ([nikki/companion/special_days.py](nikki/companion/special_days.py)):
  Easter is computed exactly (Gauss's algorithm -- it's just date
  arithmetic); Diwali and Eid al-Fitr are genuinely lunar, so rather than
  pull in an ephemeris dependency, `MOVABLE_FEASTS` is a plain lookup table
  of their published dates for a few nearby years -- it just goes quiet
  once a year runs off the end of the table.
- **Clipboard voice commands** ([nikki/interaction/system_control.py](nikki/interaction/system_control.py)):
  "read my clipboard" / "copy <text>".
- **OS-notification reactions** ([nikki/companion/notifications.py](nikki/companion/notifications.py)):
  opt-in (`NIKKI_NOTIFICATIONS=true`), Windows-only, and genuinely optional
  -- it needs the `winrt-Windows.UI.Notifications.Management` /
  `winrt-Windows.Foundation` packages (commented out in requirements.txt,
  install them yourself if you want this), and Windows will prompt you once
  for "let this app read your notifications" consent the first time it
  runs. Say no, don't install the packages, or run on Mac/Linux, and this
  module just quietly does nothing -- same degrade-gracefully shape as
  music_sense.py. When it works, the pet comments when a new toast
  notification (email, chat, ...) shows up while it's idle.

## New in v5+v6: an event bus, needs, personality, habits, and the rest of the living-companion roadmap

All 14 roadmap phases ([PHASE_AUDIT.md](docs/PHASE_AUDIT.md)) are implemented. Phases 0-7
built the architectural spine and the state that later phases consume; v6
(Phases 8-13) is where the pet actually *does* more with it all.

### The spine (Phases 0-7) -- invisible but load-bearing

- **One state object + one event bus** ([nikki/core/state.py](nikki/core/state.py),
  [nikki/core/bus.py](nikki/core/bus.py)): every store lives on a single `NikkiState`
  and talks through a Qt-backed `publish`/`subscribe` bus, so later features
  subscribe instead of adding polling `if`s into the anim tick.
- **Needs vector** ([nikki/ai/needs.py](nikki/ai/needs.py)): Energy, Curiosity,
  Confidence, Stress, Playfulness, Sleepiness, Excitement drift toward
  rest on the existing 60s tick and react to taps/drags/game wins -- the
  "how do you feel" answer and a mood-weighting input.
- **Personality birth chart** ([nikki/ai/personality.py](nikki/ai/personality.py)):
  ten fixed traits rolled once per install (persisted), multiplying existing
  behavior knobs -- every install behaves a little differently, with no new
  animations. All ten are wired to a knob: lazy/explorer/mischievous/curious
  (sit/wander/reversal/drag-tolerance/cursor-following), talkative (idle-quip
  interval), funny (joke chance), helpful (break-nudge interval), competitive
  (reaction-game threshold), shy (dials curious/mischievous back down further
  -- follows the cursor less, gets flustered by handling sooner), and smart
  (notices a newly-focused app and comments on it sooner).
- **Context-weighted mood** ([nikki/ai/mood_weighting.py](nikki/ai/mood_weighting.py)):
  `moods.pick_mood()` still gets its hour table, now tilted by needs and
  recent sensor events (music playing, a notification, low battery).
- **Unified desktop context** ([nikki/ai/context.py](nikki/ai/context.py)):
  one aggregation point republishes the existing sensors' state changes as
  deduplicated bus events, and adds opt-in foreground-app awareness
  (`NIKKI_APP_AWARENESS=true`) so it knows VS Code vs. a browser is focused.
- **Habit memory** ([nikki/ai/memory.py](nikki/ai/memory.py)): an append-only
  event log learns routines ("every day at 2pm you open Figma") over a
  configurable window (`NIKKI_HABIT_WINDOW_DAYS`, default 14) and speaks a
  line when one recurs.
- **Relationship unlocks** (extensions to [nikki/ai/affection.py](nikki/ai/affection.py)):
  the existing 5 tiers now gate content -- Friend+ warms habit lines,
  Best Friend earns a nickname. Ask "relationship status" for the exact
  level.
- **Daily routine scheduler** ([nikki/ai/routine.py](nikki/ai/routine.py)):
  one wake/sleep quip per hour-bucket transition (the same buckets
  `moods.py` uses; `NIKKI_FAKE_HOUR` fakes the clock for testing).

### New in v6 (Phases 8-13)

- **Idle activities** ([nikki/companion/activities.py](nikki/companion/activities.py)): reading /
  light exercise / drawing moments mixed into idle chatter, weighted by
  personality (Explorer reads less) and needs (drained Energy skips the
  exercise).
- **One declarative reaction registry** ([nikki/avatar/reactions.py](nikki/avatar/reactions.py)):
  proximity/music/presence/notification/pickup lines plus new
  click->jump, double-click->surprised, and meeting->quiet-mode all live in
  one table consulted by a single dispatcher -- new reactions are table
  rows, never new `if` branches.
- **Three more voice mini-games** ([nikki/companion/games.py](nikki/companion/games.py)):
  hide-and-seek, memory cards, and reaction time join the original four.
  They unlock at Close Friend (a Phase 6 tier gate), matching the vision
  doc.
- **Optional contextual AI fallback** ([nikki/ai/llm.py](nikki/ai/llm.py)): *only*
  the "I'm still learning that one" fallback may reach an LLM, and only
  with `NIKKI_LLM_API_KEY` set (any OpenAI-style endpoint;
  `NIKKI_LLM_BASE_URL`/`NIKKI_LLM_MODEL` configure it). The reply gets a
  context payload -- needs, current mood, recent memory events, affection
  tier, the time-of-day routine bucket, the app the user last had focused,
  and how long since the last interaction. Leave the key unset and the pet
  is fully offline with zero
  behavior change; matched commands never touch the cloud. There's also an
  explicit "ask nikki <anything>" intent that *forces* an AI answer on
  purpose -- even for a phrase a canned command would otherwise catch (say
  the phrase without "ask nikki" to keep the fast path). With no key set
  it explains that its AI brain is off instead of pretending.
- **Physics-ish touches** ([nikki/perception/window_watch.py](nikki/perception/window_watch.py),
  [nikki/perception/icon_targets.py](nikki/perception/icon_targets.py)): a window moving nearby
  makes it lose its balance (reuses the existing hop visual), and wanders
  sometimes become a desktop-icon peek -- a new target category beside the
  corner shuffle and side patrol, still avoiding other windows' rects.
- **Atomic saves** ([nikki/core/save.py](nikki/core/save.py)): all eight JSON stores
  (affection, needs, personality, habits, reminders, celebrated, meetings,
  word-frequency) now save via write-temp-then-rename, so a crash mid-write
  can never leave a truncated `data/*.json`. File paths and shapes are
  unchanged -- no migration needed.

## New in v7: alternate avatars (skins)

- **Pick who the pet is** ([nikki/avatar/make_avatar.py](nikki/avatar/make_avatar.py),
  [nikki/avatar/sprites.py](nikki/avatar/sprites.py)): three procedurally generated
  characters ship in `nikki/assets/skins/` -- **milo** (a teal cat with a
  swishing tail), **coco** (a mint bunny), and **pip** (an orange chick) --
  each a full 102-frame sheet in the exact same 96x104 format and action-row
  layout as the original hand-drawn Nikki (idle, walk both directions, turn,
  sit-down, sleep, bow), so every existing pose just works with zero
  animation-code changes. The generated sheets are also **smoother** than the
  built-in art (12-frame idle/walk cycles, 8-frame sit/turn/bow, 16-frame
  breathing sleep) and ship four poses the original doesn't have: **dance**
  (arms up, used for the music reaction and "Hold a pose > Dance"),
  **cheer** (a game-win jump), **wave** (goodbye), and a **grumpy** slump
  (used when the pet's mood turns grumpy). Switch live via right-click
  **Appearance > Avatar** (persisted in `data/appearance.json`);
  `NIKKI_SKIN` in `.env` seeds the startup default.
- **Make your own**: `python -m nikki.make_avatar` regenerates the shipped
  skins from their color/species configs, and adding a new character is one
  config entry (body/belly/cheek colors + ears/tail/beak) plus a re-run.

## New in v8: hand play

- **Play with Nikki using your hands** ([nikki/perception/hand_play.py](nikki/perception/hand_play.py),
  [nikki/ui/ui_hand_play.py](nikki/ui/ui_hand_play.py)): the four modes of
  the [3D Model Playground](https://github.com/collidingScopes/3d-model-playground)
  (MIT), adapted to a 2D desktop pet, on top of a hand-driven mouse.
- **Your hand is the mouse**: moving your hand moves the real cursor
  (it follows your index knuckle, so pinching doesn't knock it off target;
  slow moves are precise, quick sweeps cross the screen). A thumb+index
  pinch is the left mouse button -- click and drag anything. What a pinch
  that starts *on Nikki* does depends on the mode:
  - **drag** -- a plain mouse press, so she's picked up and carried; let go
    and she drops back to the taskbar.
  - **rotate** -- pinch and swipe sideways to turn her to face that way.
  - **scale** -- pinch, add your other hand's pinch, and pull them apart or
    together to resize her (0.5x-2x, kept across restarts as a custom size).
  - **animate** -- pinch and swipe up/down to flip through her poses (only
    the ones the current avatar has); the pose holds until you pick her up
    or stop hand play.
  During rotate/scale/animate the cursor stays put so the swipe doesn't
  fling it off her.
- **Built to hold on**: you don't need pixel-perfect aim -- a pinch within
  40px of her catches her (her glow brightens when it would), and in drag
  mode the cursor snaps onto her first. A carry survives a blurred frame or
  a hand briefly lost to motion blur; the cursor glides at ~120Hz rather
  than jumping once per camera frame, and holds still for a moment around
  each press/release so clicks land where you aimed. Only one hand is
  tracked except in scale mode, which keeps tracking fast. With
  `NIKKI_DEBUG=true`, `data/debug.log` records the hand-tracking frame rate
  every few seconds.
- **Hand shapes** (hold your hand still for about a second, no pinch):
  open palm -> she waves, fist -> she cheers, thumbs up -> she's happy,
  pointing finger -> a random trick (dance, spin, bow, cheer...). Skins
  without a clip (the built-in sheet lacks most) hop instead.
- **Turning it on**: right-click Nikki -> **Start hand play** (right under
  "Start gesture control"; it becomes "Stop hand play" while running), or
  say "start hand play" / "stop hand play". **Feature Status** shows whether
  it's on and in which mode.
- **Switching modes**: right-click -> **Hand play mode**, say "drag mode" /
  "rotate mode" / "scale mode" / "animate mode", or hold a peace sign
  (index + middle finger up) for about two-thirds of a second to cycle to
  the next mode. A colored glow under her feet shows the active mode (blue
  drag, yellow rotate, green scale, purple animate).
- **Never alongside gesture control**: both need the webcam and both drive
  the cursor, so starting one turns the other off. pyautogui's corner
  fail-safe still applies: slam the real mouse into a screen corner and any
  held pinch lets go.
  Camera games pause hand play and bring it back in the same mode.

## New in v9: working inside your apps (off by default)

- **Nikki can see and use the controls inside a window**
  ([nikki/automation/ui_automation.py](nikki/automation/ui_automation.py)),
  through Windows UI Automation: the buttons, menus, tabs, fields and folder
  items of Notepad, File Explorer and VS Code. She acts through each
  control's own "press" or "set text" action, never by moving your mouse,
  so she can't fight gesture control or hand play.
- **What to say**:
  - "what can I click in notepad"
  - "read the address bar in explorer" / "read what's in notepad"
  - "click save in notepad" / "click sub_a in file explorer"
  - "type hello into notepad" / "replace the text in notepad with ..."
  - "inside apps report" (how it's gone lately; or
    `python scripts/ui_report.py`)
- **She always asks before clicking or typing**, even when you say it
  yourself: "Should I click save in Notepad?" Answer yes or no, or nod or
  shake. If the window changes before you answer (another tab, another
  folder), she doesn't do it. After acting she checks that something really
  happened, and says so when she can't tell.
- **What she won't do**:
  - type over text that's already there, unless you say "replace";
  - type into or read password fields;
  - press a window's own Close/Minimise/Maximise buttons;
  - press Delete, Close Tab, Don't save and the like unless you say that
    exact name;
  - work inside browsers (she uses her own for web pages), sign-in or
    administrator prompts, or any app not on your list;
  - guess between two controls with similar names (she asks which you
    meant).
- **With an AI key**: the AI can look inside windows and ask to click or
  type for you (you still say yes first), but it can't start a
  delete/close-type click. It never sees what's in your fields, your window
  titles, or your Notepad tab names: only app names, control names and
  types. File and folder names in a listing *are* visible to it, so it can
  open them for you. One caveat: what *you* say, e.g. "type my PIN into
  notepad", is part of the conversation like anything else you say.
- **Turning it on**: `pip install uiautomation` (in requirements.txt), then
  right-click Nikki -> **Setup...** -> tick "Work inside Notepad, File
  Explorer and VS Code" and restart her (or set `NIKKI_UI_AUTOMATION=true`
  in `.env`). `NIKKI_UI_APPS` lists the apps she may work inside (default
  `notepad,explorer,code`; process names without `.exe`). **Feature
  Status** shows whether it's on.
- **From the menu**: right-click -> **Inside Apps** for one-click "what can
  I click in Notepad / File Explorer / VS Code", "Read Notepad aloud" and
  the report; "Click or type something..." opens the typing bar for the
  rest. Help lists all of it under **Inside Apps**.
- Details, safety rules and test results:
  [docs/NIKKI_UI_AUTOMATION_PLAN.md](docs/NIKKI_UI_AUTOMATION_PLAN.md) and
  [docs/NIKKI_UI_AUTOMATION_AUDIT.md](docs/NIKKI_UI_AUTOMATION_AUDIT.md).

## Floating desktop pet ([nikki/ui/bubble.py](nikki/ui/bubble.py))

Nikki is a small always-on-top roaming character instead of a console window
-- **the microphone only opens when you start talking to her**: a tap, the
talk hotkey, or the few seconds after she answers you (see Usage). There is
no always-listening loop, so there's no continuous mic-indicator flicker. The
pet itself shows an interaction in progress -- no generic recording or
loading bubble: while listening it leans in with a soft breathing glow
tinted by its mood and live sound waves driven off your actual mic volume;
while thinking it glows warm with a little thought cloud and drifting
sparkles, gently swaying as it works. A matching icon sits in the system
tray.

The rest of the time it's a character, not a static icon:
- **Wanders on its own** between the bottom corners (staying near the bottom
  edges and out of the center of the screen), with the occasional vertical
  patrol straight up one side of the screen or a brief shadow of your cursor
  along the bottom edge -- pick it up any time by dragging it, which cancels
  the current walk; it settles wherever you drop it and waits its normal
  pause before wandering off again.
- **Has a face** -- blinking eyes whose pupils glance toward your actual
  cursor while it's standing still.
- **Has a mood** (happy / curious / sleepy / playful) that drifts every few
  minutes, coloring how fast/far it wanders and what it says.
- **Occasionally says something on its own** (roughly every 8-20 minutes,
  only while idle) -- e.g. "Just enjoying the desktop!", "Might take a
  little nap soon." This is output-only: it never opens the microphone on
  its own. Unprompted speech and the tap-to-talk mic-open are deliberately
  independent, so the "mic only opens when you tap it" guarantee still
  holds.

Still deliberately not implemented (and why):
- **No persistent pathing around windows** -- window-avoidance only nudges
  *target selection*; the pet won't pathfind around a window mid-walk.
  Real pathfinding against a changing window layout is a big, easily-buggy
  feature with little payoff for a pet that mostly hugs screen edges.
- **No hiding behind windows** -- would need z-order juggling per screen
  change; it reads as glitchy more than charming, and is easy to get wrong.
- **No mini-game menu/state machine** -- seven spoken games exist now, but a
  full EMO-style game list (rounds, difficulty, rewards) is a separate
  sizeable feature.
- **Presence scan is detection-only and off by default** -- ambient camera
  use is opt-in by design, and it never runs recognition or stores frames.
- **Notification reactions are opt-in and best-effort** -- see "New in v4"
  above; it's real, but gated behind consent and an optional dependency on
  purpose, not silently active.
- **No cloud/LLM brain by default** -- responses are a local rule engine
  unless you set `NIKKI_LLM_API_KEY`, and even then only the unmatched-input
  fallback and the explicit "ask nikki" intent ever make a cloud call;
  matched commands stay local and predictable.

Right-click the pet (or its tray icon) for Show/Hide, gesture-control
toggle, face re-enrollment, a "Hold a pose (5-10 min)" submenu (Sit /
Dance / Sleep / Bow -- picks that pose and holds it well past the normal
few-second one-shots, instead of the mood/wander cycle picking for it),
and Quit -- so gesture control, face auth, and posing aren't
voice-command-only. A forced pose is meant to be overridable, not a lock:
picking the pet up (drag) cancels it immediately and it goes back to
wandering normally, same as "Back to normal" in that submenu. Tap it, say
your request, wait for it to settle back to idle.

This replaces the original always-listening console loop entirely -- there
is no other entry point anymore.

## Setup

```
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
playwright install chromium
copy .env.example .env          # everything in it is optional; defaults give you a working pet
python main.py
```

That's the whole quick start -- every `.env` value is optional, and
`NIKKI_AUTH_REQUIRED` defaults to `false`, so the pet talks to you
immediately with no enrollment step. `.env.example` documents ~20 further
opt-in toggles (LLM fallback, app-awareness, notifications, presence scan,
weather, birthday, ...); ignore all of them for a first run and turn on
whichever ones you want later.

First run: the bubble appears; tap it to talk. Nikki only opens her browser
window (a fresh, empty profile in `.browser_profile/`) the first time you ask
for something that needs it -- playing music, a YouTube search, joining a
meeting. Log into whatever sites you want a session for (Google, etc.) in
that window -- it persists to future runs. If the browser can't start,
everything else (chat, reminders, games, system commands) keeps working.

Want the face-match gate? Enroll first, *then* turn it on -- flipping
`NIKKI_AUTH_REQUIRED=true` before enrolling (or with no
`NIKKI_FALLBACK_PASSPHRASE` set) can lock the pet out with no way back in:

```
python -m nikki.face_auth "Your Name"
```
then set `NIKKI_AUTH_REQUIRED=true` and `NIKKI_FALLBACK_PASSPHRASE=...` in `.env`.

Platform note: this is built and tested on Windows -- several optional
features (`pycaw` music-sense, notifications, window-avoidance, OS idle
detection, app-launcher) use Windows-only APIs and quietly no-op elsewhere.
Core features (tap-to-talk, moods/personality/needs, mini-games, browser
actions) don't depend on Windows.

## Usage

Tap the bubble (or press **Ctrl+Alt+N** from any app), then say your request
-- no wake word needed, the tap is the activation. After she answers, she
keeps listening for about 6 seconds, so you can just carry on: ask the next
thing, or answer her question ("Should I click Save in Notepad?" ->
"yes") without tapping again. Stay quiet, say "that's all", or say bye to
end it. When she asks *you* something on her own -- a reminder check-in,
"want to take a break?" -- she listens for your answer as soon as she's
finished asking, so that needs no tap either (staying quiet just leaves the
question for later). Turn this off with right-click -> **Keep listening after I answer**
(or `NIKKI_CONVERSATION_MODE=false`); change or disable the hotkey with
`NIKKI_TALK_HOTKEY` (e.g. `ctrl+shift+space`, or `off`). **Feature Status**
shows both.

- "weather in Hyderabad"
- "time in Tokyo"
- "who is Alan Turing"
- "search for the capital of France"
- "play some music, [song name]"
- "open youtube [search]"
- "open [any installed app name]"
- "start gesture control" / "stop gesture control"
- "news today"
- "tell me a joke"
- "remind me in 10 minutes to stretch"
- "read my clipboard" / "copy some text I want to save"
- "play trivia" / "word guess" / "guess the number" / "rock paper scissors"
- "play hide and seek" / "play memory cards" / "reaction time" (unlock at
  Close Friend)
- "relationship status" (exact affection tier + nickname at Best Friend)
- "ask nikki <anything>" (forces an AI answer, needs `NIKKI_LLM_API_KEY`)
- "mute" / "unmute" (kept from the original; with tap-to-talk this mostly
  matters if you want Nikki to ignore everything except "unmute" for a while)

## Known limitations carried over from the original design

- `who_is`/`time_in` scrape Google's search-result snippet HTML by CSS class
  name, same as the original. Google changes these classes without notice,
  so these two can silently start returning nothing. They're small,
  isolated functions in [nikki/companion/info.py](nikki/companion/info.py) if you want to swap
  in a proper API later.
- Speech recognition uses `SpeechRecognition`'s free Google Web Speech API
  backend (same as the original) -- it needs network access and has informal
  rate limits; it's not meant for heavy use.
