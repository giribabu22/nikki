# Nikki -- changelog

How Nikki grew, version by version, moved here from the README so the README can
describe what she does today. Newest work: the 3D avatar, the Behavior Director,
body language and per-model voices ("3D avatar" below, and the README).

## What changed from the original project

- **Dependencies**: the old `requirements.txt`/`Pipfile` were full `pip
  freeze` dumps of an entire Ubuntu desktop (`apturl`, `systemd-python`,
  `dbus-python`, `python-apt`, ...). [requirements.txt](../requirements.txt)
  here only lists what the code actually imports, at current versions.
- **Cross-platform**: no `dbus` import, no `os.system('sudo apt-get ...')`
  fallback chains, no hardcoded `/home/prem/...` paths. Paths come from
  [nikki/core/config.py](../nikki/core/config.py) and resolve relative to the project or
  to `.env` settings.
- **Selenium -> Playwright**, for the flows that truly need to click a live
  page (YouTube Music play, Google Meet join, book search). See the docstring
  at the top of [nikki/automation/browser.py](../nikki/automation/browser.py) for why this is lighter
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
  [nikki/companion/meetings.py](../nikki/companion/meetings.py).
- **Instagram DM / blog-comment automation from the old `assistant_Nikki.py`
  was dropped**, not ported. That file turned out to be an earlier, abandoned
  draft that `start.py` never actually imported -- `module/lib.py` +
  `service/alg.py` was the code that really ran, and that's what this rewrite
  is based on.

## New in v2: face gate, hand-gesture mouse, open-any-app

- **Face gate + greet-by-name** ([nikki/interaction/face_auth.py](../nikki/interaction/face_auth.py)):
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
  recognized against one shared model: `python -m nikki.interaction.face_auth "Name"`,
  or right-click the bubble -> "Re-enroll face" to add someone without a
  terminal.
- **Head-steered mouse + hand-gesture clicks** ([nikki/perception/gestures.py](../nikki/perception/gestures.py)):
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
- **Open any installed app by name** ([nikki/automation/app_launcher.py](../nikki/automation/app_launcher.py)):
  indexes your Start Menu shortcuts (same list the Windows key search uses)
  and fuzzy-matches what you say. "Nikki, open chrome" / "Nikki, open vs code".

## New in v3: it remembers you, has more moods, and reacts to the room

- **Relationship memory** ([nikki/ai/affection.py](../nikki/ai/affection.py)): a
  persistent affection score (data/affection.json) that grows when you tap
  it, have conversations, win mini-games, or say "good job", and slowly
  cools if it's ignored for days. It only ever colors *flavor* (greetings,
  "how do you feel" answers, a mood weighting nudge) -- never access
  control. Ask "do you love me" to hear where things stand.
- **12 moods instead of 4** ([nikki/ai/moods.py](../nikki/ai/moods.py)): excited,
  silly, grumpy, nervous, content, proud, grateful, and shocked join the
  original happy/curious/sleepy/playful -- each mapped onto the *existing*
  sprite clips (excited paces in place via the walk clip; content/sleepy
  lounge via the sleepy clip), with its own glow tint, walk speed, sit
  chance, and idle remarks. Hour-weighted mood drift is all in one table.
- **Dances to music** ([nikki/companion/music_sense.py](../nikki/companion/music_sense.py)): pycaw
  watches audio sessions; when a song is actually playing and the pet is
  idle, it sometimes does a little jig (walk clip sped up) and says a line.
  Never during a conversation or a walk, and at most every couple of
  minutes. Windows only; degrades to off elsewhere.
- **Birthday + holiday awareness** ([nikki/companion/special_days.py](../nikki/companion/special_days.py)):
  set `NIKKI_BIRTHDAY=MM-DD` and it greets you on the day; a fixed-date
  holiday calendar (New Year, Valentine's, Christmas, ...) plus Easter
  (computed exactly) and a small lookup table of Diwali/Eid dates gets a
  line too -- see "New in v4" below for the movable-feast details. Said
  once per day, tracked in data/celebrated.json.
- **Voice mini-games** ([nikki/companion/games.py](../nikki/companion/games.py)): "guess the
  number", "rock paper scissors", "trivia", and "word guess" (hangman-style),
  spoken end to end. Winning earns affection.
- **Window-avoidance while wandering** ([nikki/perception/window_avoid.py](../nikki/perception/window_avoid.py)):
  wander targets prefer spots that don't sit on top of another app's
  window (win32gui), retried a few times before settling -- best-effort,
  never something that blocks moving. Windows only.
- **Ambient presence scan** ([nikki/perception/presence.py](../nikki/perception/presence.py)):
  opt-in (`NIKKI_PRESENCE_SCAN=true`), face-*detection-only* -- nothing
  stored or recognized, just "is anyone in the room", so the pet can say
  "Oh, hi there!" when you walk in. OFF by default; skips while gesture
  control is using the camera.
- **Idle variety**: stretch/yawn/hum moments mixed into the idle chatter
  (text + audio only, no new art).
- **Tap/speech safety fix**: listening now has a start-timeout, so a silent
  tap settles back to idle in a few seconds instead of holding the mic open
  forever (also what keeps the voice mini-games from hanging).

All of these are tested with a small pytest suite under [tests/](../tests/) (`pip
install pytest` if you haven't; run `.venv/Scripts/python -m pytest tests/`).

## New in v4: reminders, more games, movable feasts, clipboard, notifications

- **Voice reminders/timers** ([nikki/companion/reminders.py](../nikki/companion/reminders.py)):
  "remind me in 10 minutes to stretch" (either order -- "remind me to check
  the oven in an hour" works too). Persisted to data/reminders.json so a
  restart doesn't drop one; the once-a-minute background tick fires anything
  due and speaks it, so a sub-minute reminder can land up to that tick's
  granularity late.
- **Two more mini-games** ([nikki/companion/games.py](../nikki/companion/games.py)): "play trivia"
  (a few general-knowledge questions, loose-match answers) and "word guess"
  / "hangman" (guess a word one letter at a time).
- **Movable-feast holidays** ([nikki/companion/special_days.py](../nikki/companion/special_days.py)):
  Easter is computed exactly (Gauss's algorithm -- it's just date
  arithmetic); Diwali and Eid al-Fitr are genuinely lunar, so rather than
  pull in an ephemeris dependency, `MOVABLE_FEASTS` is a plain lookup table
  of their published dates for a few nearby years -- it just goes quiet
  once a year runs off the end of the table.
- **Clipboard voice commands** ([nikki/interaction/system_control.py](../nikki/interaction/system_control.py)):
  "read my clipboard" / "copy <text>".
- **OS-notification reactions** ([nikki/companion/notifications.py](../nikki/companion/notifications.py)):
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

All 14 roadmap phases are implemented. Phases 0-7
built the architectural spine and the state that later phases consume; v6
(Phases 8-13) is where the pet actually *does* more with it all.

### The spine (Phases 0-7) -- invisible but load-bearing

- **One state object + one event bus** ([nikki/core/state.py](../nikki/core/state.py),
  [nikki/core/bus.py](../nikki/core/bus.py)): every store lives on a single `NikkiState`
  and talks through a Qt-backed `publish`/`subscribe` bus, so later features
  subscribe instead of adding polling `if`s into the anim tick.
- **Needs vector** ([nikki/ai/needs.py](../nikki/ai/needs.py)): Energy, Curiosity,
  Confidence, Stress, Playfulness, Sleepiness, Excitement drift toward
  rest on the existing 60s tick and react to taps/drags/game wins -- the
  "how do you feel" answer and a mood-weighting input.
- **Personality birth chart** ([nikki/ai/personality.py](../nikki/ai/personality.py)):
  ten fixed traits rolled once per install (persisted), multiplying existing
  behavior knobs -- every install behaves a little differently, with no new
  animations. All ten are wired to a knob: lazy/explorer/mischievous/curious
  (sit/wander/reversal/drag-tolerance/cursor-following), talkative (idle-quip
  interval), funny (joke chance), helpful (break-nudge interval), competitive
  (reaction-game threshold), shy (dials curious/mischievous back down further
  -- follows the cursor less, gets flustered by handling sooner), and smart
  (notices a newly-focused app and comments on it sooner).
- **Context-weighted mood** ([nikki/ai/mood_weighting.py](../nikki/ai/mood_weighting.py)):
  `moods.pick_mood()` still gets its hour table, now tilted by needs and
  recent sensor events (music playing, a notification, low battery).
- **Unified desktop context** ([nikki/ai/context.py](../nikki/ai/context.py)):
  one aggregation point republishes the existing sensors' state changes as
  deduplicated bus events, and adds opt-in foreground-app awareness
  (`NIKKI_APP_AWARENESS=true`) so it knows VS Code vs. a browser is focused.
- **Habit memory** ([nikki/ai/memory.py](../nikki/ai/memory.py)): an append-only
  event log learns routines ("every day at 2pm you open Figma") over a
  configurable window (`NIKKI_HABIT_WINDOW_DAYS`, default 14) and speaks a
  line when one recurs.
- **Relationship unlocks** (extensions to [nikki/ai/affection.py](../nikki/ai/affection.py)):
  the existing 5 tiers now gate content -- Friend+ warms habit lines,
  Best Friend earns a nickname. Ask "relationship status" for the exact
  level.
- **Daily routine scheduler** ([nikki/ai/routine.py](../nikki/ai/routine.py)):
  one wake/sleep quip per hour-bucket transition (the same buckets
  `moods.py` uses; `NIKKI_FAKE_HOUR` fakes the clock for testing).

### New in v6 (Phases 8-13)

- **Idle activities** ([nikki/companion/activities.py](../nikki/companion/activities.py)): reading /
  light exercise / drawing moments mixed into idle chatter, weighted by
  personality (Explorer reads less) and needs (drained Energy skips the
  exercise).
- **One declarative reaction registry** ([nikki/avatar/reactions.py](../nikki/avatar/reactions.py)):
  proximity/music/presence/notification/pickup lines plus new
  click->jump, double-click->surprised, and meeting->quiet-mode all live in
  one table consulted by a single dispatcher -- new reactions are table
  rows, never new `if` branches.
- **Three more voice mini-games** ([nikki/companion/games.py](../nikki/companion/games.py)):
  hide-and-seek, memory cards, and reaction time join the original four.
  They unlock at Close Friend (a Phase 6 tier gate), matching the vision
  doc.
- **Optional contextual AI fallback** ([nikki/ai/llm.py](../nikki/ai/llm.py)): *only*
  the "I'm still learning that one" fallback may reach an LLM, and only
  with `NIKKI_LLM_API_KEY` set (any OpenAI-style endpoint;
  `NIKKI_LLM_BASE_URL`/`NIKKI_LLM_MODEL` configure it; a plain `http://` URL
  is only used for localhost unless `NIKKI_LLM_ALLOW_HTTP=true`). The reply gets a
  context payload -- needs, current mood, recent memory events, affection
  tier, the time-of-day routine bucket, the app the user last had focused,
  and how long since the last interaction. Leave the key unset and the pet
  is fully offline with zero
  behavior change; matched commands never touch the cloud. There's also an
  explicit "ask nikki <anything>" intent that *forces* an AI answer on
  purpose -- even for a phrase a canned command would otherwise catch (say
  the phrase without "ask nikki" to keep the fast path). With no AI brain
  available it explains that it's off instead of pretending.
- **Optional on-device brain** ([nikki/ai/local_llm_server.py](../nikki/ai/local_llm_server.py),
  [nikki/ai/local_brain.py](../nikki/ai/local_brain.py)): set `NIKKI_LLM_BACKEND=local`
  and that same AI path runs on Gemma 4 E2B on your own GPU through
  [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM) -- no key, and no
  conversation leaves the PC. Nikki starts it as a background process at
  launch (a few seconds to load; the offline lines or the cloud cover until
  then), and the cloud key, if set, becomes the fallback should it ever
  fail. Setup, once:

  ```sh
  pip install litert-lm-api
  uv tool install litert-lm
  litert-lm import --from-huggingface-repo litert-community/gemma-4-E2B-it-litert-lm gemma-4-E2B-it.litertlm gemma4-e2b
  ```

  Measured on an RTX 4060 laptop: ~0.45 s to her first spoken sentence,
  ~0.6 s per tool-calling round, ~1.4 GB of VRAM beside the voice model.
  `NIKKI_LOCAL_LLM_DEVICE=cpu` works without a GPU at ~3 s per reply.
  Gemma 4 E4B also runs but was slower, starved the voice model of GPU
  time and once claimed an action it never took, so E2B is the default.
- **Physics-ish touches** ([nikki/perception/window_watch.py](../nikki/perception/window_watch.py),
  [nikki/perception/icon_targets.py](../nikki/perception/icon_targets.py)): a window moving nearby
  makes it lose its balance (reuses the existing hop visual), and wanders
  sometimes become a desktop-icon peek -- a new target category beside the
  corner shuffle and side patrol, still avoiding other windows' rects.
- **Atomic saves** ([nikki/core/save.py](../nikki/core/save.py)): all eight JSON stores
  (affection, needs, personality, habits, reminders, celebrated, meetings,
  word-frequency) now save via write-temp-then-rename, so a crash mid-write
  can never leave a truncated `data/*.json`. File paths and shapes are
  unchanged -- no migration needed.

## New in v7: alternate avatars (skins)

- **Pick who the pet is** ([nikki/avatar/make_avatar.py](../nikki/avatar/make_avatar.py),
  [nikki/avatar/sprites.py](../nikki/avatar/sprites.py)): three procedurally generated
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
- **Make your own**: `python -m nikki.avatar.make_avatar` regenerates the shipped
  skins from their color/species configs, and adding a new character is one
  config entry (body/belly/cheek colors + ears/tail/beak) plus a re-run.

## 3D avatar

- **She's 3D by default** ([nikki/ui/ui_avatar_3d.py](../nikki/ui/ui_avatar_3d.py),
  [nikki/avatar/avatar_3d.py](../nikki/avatar/avatar_3d.py)): a QtQuick3D model
  in the pet window -- **Michelle** by default, or CloneX, Anime Nikki, or
  the Robot -- picked under right-click **Appearance > Avatar** alongside the
  2D skins (picking a skin switches back to 2D). Everything else is the same
  pet: the sprite state machine still decides what she does, and each tick
  is mirrored into the scene, so wandering (she turns side-on to walk),
  moods, reactions, listening/thinking (blue/amber glow), the hop, and each
  spoken line's body action all show up in 3D. Her voice drives her too: a
  line with no body action opens with a nod, and the glow pulses with the
  speech rhythm while the audio plays.
- **A voice for each model** ([nikki/interaction/tts.py](../nikki/interaction/tts.py) `VOICES`):
  Michelle speaks as a natural young woman, CloneX lower and calmer, the
  Robot in a bright little voice with a metallic ring; the anime Nikki and
  the 2D skins keep the original Nikki voice. Each new voice is designed
  once (OmniVoice voice design, re-drawn if it comes out as noise rather
  than speech) and saved to `data/voice_prompt_<model>.pt` so it never
  drifts; delete that file to get a fresh one.
- **Connected, human-paced behavior** ([nikki/avatar/director.py](../nikki/avatar/director.py)):
  one Behavior Director works out what she's doing as a whole -- talking
  with you, resting, exploring, playing, paying attention to you after a
  chat... -- and every gesture, fidget, walk and idle remark asks it first,
  so actions follow from her mode instead of independent dice. In 3D every
  action crossfades into the next (`python scripts/blend_3d_models.py`
  rebuilds the blended models). See docs/CHARACTER.md, "Behavior Director".
- Michelle's idle/walk/run/nod/head-shake/pose clips are retargeted from the
  Xbot rig, and her samba is made to dance in place:
  `python scripts/retarget_michelle_clips.py` regenerates them.
  `preview_3d.bat` opens a test window with every model and action.

## New in v8: hand play

- **Play with Nikki using your hands** ([nikki/perception/hand_play.py](../nikki/perception/hand_play.py),
  [nikki/ui/ui_hand_play.py](../nikki/ui/ui_hand_play.py)): the four modes of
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
  ([nikki/automation/ui_automation.py](../nikki/automation/ui_automation.py)),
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
  [docs/NIKKI_UI_AUTOMATION_PLAN.md](NIKKI_UI_AUTOMATION_PLAN.md) and
  [docs/NIKKI_UI_AUTOMATION_AUDIT.md](NIKKI_UI_AUTOMATION_AUDIT.md).

## 2026-11-12: a behaviour pass from the real session journal, then six upgrades

The first real day of use (`data/journal/<date>.jsonl`) showed what felt wrong.
Each item below was found there and fixed with a test.

**Behaviour fixes**
- App remarks no longer name her own window or Windows surfaces ("Oh, python!",
  "lockapp"); she only names apps she has a friendly name for, doesn't comment
  on an app you were in within two hours, and waits ten minutes between remarks.
- A screen lock under 30 seconds publishes nothing (it used to read as "stepped
  away", then "welcome back"), still records the unlock, and a poll stall under
  a minute is not "woke from sleep".
- Short drops land quietly; dragging her no longer reads as playing with the
  cursor.
- The break nudge counts only from the last time you unlocked the laptop. If you
  unlocked or woke it while Nikki was closed, she reads that from Windows' event
  log at startup instead of counting the whole night.
- Battery lines only when the charge matters; "fully charged" only after a
  charge she saw.
- Re-checks your identity only after you went idle, locked or slept; a Windows
  unlock counts. A failed face check says why (camera busy / no face seen / no
  match) and `NIKKI_FACE_THRESHOLD` loosens the match.
- Activities carry on instead of changing on a timer, and dance, tag and
  attention-seeking stay off while a coding app is in front.

**Six upgrades**
1. *Conversation brain.* Earlier conversations keep only your lines in the
   model's history (her old replies were being copied back word for word);
   `NIKKI_LLM_MODEL` takes a comma-separated list, skipping a rate-limited model
   for a minute; everyday small talk is answered locally when no model answers;
   the model is told the weekday and date.
2. *Hearing.* A tap waits 8 s, nudges once ("I'm listening."), waits 6 s more;
   other apps' sound is turned down while the mic is open; each listen starts
   from the calibrated quiet-room threshold.
3. *3D sit.* Michelle's real seated pose and head-down sleep, built from her own
   skeleton (`scripts/make_michelle_sit.py`); the camera aims lower while she
   sits; seated clips fade over 0.9 s on every model.
4. *Recognizing you.* One camera user at a time; "learn my face"; names said
   properly.
5. *Games.* Rock paper scissors is a best-of-three with a countdown, a spoken
   fallback, and any phrasing ("stone paper scissors", "rps").
6. *Replaying real days.* `scripts/replay_day.py` checks a journal day and
   replays its inputs through today's code.

## 2026-11-13: conversation and voice

Audit and details: [CONVERSATION_VOICE_AUDIT.md](CONVERSATION_VOICE_AUDIT.md).

1. *Lip sync from the real audio.* Mouth, head lift and glow follow the
   loudness of the line being played, on every avatar.
2. *Typing cuts in.* The chat bar stops her speech and closes an open mic at
   once; no follow-up mic opens in front of a typed line.
3. *"Go on".* What an interruption left unsaid is kept for three minutes; the
   model is told it was cut off and continues when asked.
4. *Thinking sound.* "Hmm, let me think" when the model is slow to start
   (`NIKKI_THINKING_SOUNDS`).
5. *Context.* Open to-dos, goals, tracked projects and how you sounded reach
   the model; "I am ..." feelings are recognized like "I'm ...".
6. *Routing.* A feeling plus a command runs the command; small-talk lines no
   longer fire inside ordinary sentences; typed and menu commands never open
   the mic.

## 2026-11-13 (later): presence, barge-in, screen vision, smiles

1. *Barge-in.* On by default and echo-aware: tts tells the listener how loud
   she is right now; it learns the room and her leak into the mic and stops
   her when someone talks over her for 0.2 s.
2. *Screen vision on request.* "Look at my screen", "what is this error?",
   "help me with this code": one picture of the window you're working in goes
   to the cloud model with your question. Unprompted looks are opt-in
   (`NIKKI_PROACTIVE_VISION`) and go through the ambient arbiter.
3. *Always on top.* Back above another program's always-on-top window within
   two seconds, without stealing focus; never over fullscreen.
4. *Smiles.* A held smile on camera makes her brighten back (FaceMesh
   landmarks the camera loop already had).

## 2026-11-26: a lighter Nikki

Measured on the dev laptop before the change: the running app held 7.7 GB of
committed memory and 2.4 GB of VRAM, the venv was 9.2 GB (torch alone 7.1 GB),
the models 6.7 GB (OmniVoice 6.2 GB) and the installer 2.2 GB. Almost all of
it was torch and OmniVoice.

1. *Kokoro is her voice.* Kokoro-82M on ONNX Runtime, on the CPU
   (`nikki/interaction/kokoro_voice.py`): ~0.5 GB of RAM, no GPU, ~1 s to
   load, a 4 s line in 1-2 s, ~340 MB of files fetched once and checksummed.
   Each avatar has a preset or blended Kokoro voice; mood pitch is a small
   pitch shift. OmniVoice is opt-in (`NIKKI_TTS_BACKEND=omnivoice`); if Kokoro
   can't load she falls back to Windows' voice.
2. *Whisper on the CPU.* `NIKKI_STT_DEVICE` (default `cpu`) -- no more
   importing torch just to lend CUDA DLLs to CTranslate2. Default model
   `base.en` on the CPU (`tiny.en` on a low-memory PC).
3. *Edge, not a downloaded Chromium.* Browser tasks drive the installed Edge
   (`NIKKI_BROWSER_CHANNEL`), in its own profile, with Playwright's Chromium
   as the fallback.
4. *Heavy features are extras.* torch/OmniVoice, mediapipe, LiteRT-LM and
   transformers moved to optional extras; gesture control, hand play and the
   camera games say so (or fall back to voice) when mediapipe is missing.
5. *Packaging.* The Windows build leaves out torch, OmniVoice, scipy and the
   unused Qt modules (QtWebEngine alone was ~150 MB).

Measured after, all in one process (Michelle + Kokoro + Whisper tiny.en):
811 MB peak RAM, 2.2 GB committed, no VRAM; install ~1 GB instead of ~16 GB.

Then, on 2026-12-01, *memory recall without torch*. The recall model
(all-MiniLM-L6-v2) was the last default feature still importing torch
whenever torch happened to be installed. It now runs the publisher's ONNX
export on onnxruntime (`nikki/mind/embed_model.py`): identical vectors
(cosine 1.00000), 0.6 s to load instead of 38 s, ~130 MB of RAM instead of
~650 MB. The `embeddings` extra is gone; re-run
`python scripts/fetch_embed_model.py` once to fetch the ONNX file.

## 2026-12-02: v4.0.0 public-release hardening

1. *MIT & public-asset compliance.* Public PyInstaller specs
   ([packaging/nikki.spec](../packaging/nikki.spec), [packaging/nikki_slim.spec](../packaging/nikki_slim.spec))
   exclude GPL-3.0 Kokoro dependencies (`phonemizer`, `espeakng_loader`),
   non-distributed assets (`clonex/`, `mira/`, `kakeruze.glb`, `art/`), and
   Mixamo assets (`michelle/`, `xbot/`), defaulting public builds to the CC0
   `robot` 3D avatar (`nikki/avatar/avatar_3d.py`, `nikki/avatar/appearance.py`).
2. *Installed vs. portable data separation.* `scripts/build_package.py` and
   [packaging/installer.iss](../packaging/installer.iss) no longer ship a
   `data/` directory, `models_ready.json`, `.browser_profile/`, or
   `portable.txt` inside installed builds, so user state stays in
   `%LOCALAPPDATA%\Nikki`.
3. *Permissions & security.* Enforced OS permissions across mic capture
   (`mic_access`), camera opens (`camera_access`), screen inspection
   (`screen_inspection`), calendar/info fetches (`personal_info`), and MCP/browser
   tools; blocked sensitive workspace paths (`data/`, `secrets.json`, keys);
   shared SSRF validation across browser & `.ics` calendar fetches; required
   voice+planner confirmation for `TERMINAL_EXECUTE`; dropped `shell=True`
   from VS Code launch; escaped chat HTML in the Hub; moved fallback
   passphrase lookup to encrypted `keystore.py`; and replaced background-thread
   OpenCV preview enrollment with headless `face_auth.learn_face()`.
4. *Neutral defaults & Hub UX.* Global RSS news headlines, `NIKKI_TRANSLATE_TARGET=en`,
   international crisis helpline text, opt-in `NIKKI_DEV_TOOLS` /
   `NIKKI_GOLD_FEATURES` flags (off by default), dynamic Hub 3D model and
   2D skin dropdowns, accurate voice status/download labels, and installer
   launch from the auto-updater dialog.

## 2026-12-03: web tasks in her own browser (off by default)

Nikki can now research, compare and fill in forms in a separate Edge window
with its own profile (`.browser_profile-agent`). Turn it on in the Hub under
Permissions > "Do web tasks for me". Say *"research the best budget
headphones"*, *"go to example.com and find the pricing"* or *"use your
browser to download the sample invoice and put it in Documents/Invoices"*.

- **One task at a time, in small steps.** The model picks one action per
  step from the page's buttons, links and fields. The step budget is 8 with
  the on-device brain and 30 with the cloud, and a task stops after 10
  minutes. "Pause", "stop the task", "what are you doing" and "take
  control" work by voice; the Hub's new Tasks page shows each step live.
- **She asks before anything that counts.** Submitting, buying, sending,
  uploading, deleting and changing account settings wait for your yes in a
  card that shows exactly what will happen (with typed values masked), or
  by voice. If the button changes after you said yes, she asks again.
  Passwords, card numbers and codes are never typed for you; she hands you
  the window instead.
- **"Done" means checked.** Each step is verified from what the page or the
  file system shows afterwards, and she says "done" only when every step
  that changed something was verified.
- **Pages can't steer her.** Page text reaches the model only as marked,
  untrusted data. Text a person can't see is left out, tool-call markup is
  defused, local and private addresses are blocked at a proxy (redirects
  too), and a form that tries to send itself is stopped.
- **Files stay contained.** Downloads go to `Downloads/NikkiDownloads`. The
  only file action is moving a download into Documents, Desktop, Pictures,
  Music, Videos or Downloads, never overwriting anything.

Measured on an RTX 4060 laptop (`docs/AGENT_MEASUREMENTS.md`): the browser
side peaks at about 0.6 GB. With gemma4-e4b on the GPU a step is planned in
about 1.7 s, and it completed the checkout test 4 times out of 4. gemma4-e2b
managed it once in 4, so web tasks on-device need e4b. The design is in
`docs/NIKKI_BROWSER_AGENT_PLAN.md`.

## 2026-12-18: v4.1.0, light enough for a small laptop

- **A smaller download.** The Windows slim installer is 106.8 MB, down from
  232.6 MB, and 402 MB once installed. Camera (OpenCV), hand gestures
  (MediaPipe) and the web browser driver (Playwright) are add-on packs that
  download the first time you use them (`nikki/core/packs.py`).
- **The build keeps it small.** `scripts/build_package.py --slim` fails if a
  heavy package lands in the bundle or the bundle passes 450 MB on Windows (600 MB on
  macOS and Linux, 130 MB for the Windows installer). `--format check --slim` checks an existing build.
- **Lighter to run.** OpenCV and the camera scan load only when the Devices
  page opens. Ollama stays off on PCs under 6 GB of RAM.
  `scripts/measure_memory.py` measures what each feature costs.
- **Light theme by default** (set `NIKKI_THEME=dark` or `system` to change
  it) and a four-page first-run setup instead of seven.
- **Your own browser.** Web tasks drive the browser you have set as default.
  Firefox and Safari fall back to Edge.
- **Steadier tasks on the local brain.** The Gemma server's context window is
  8192 tokens, up from 4096, so long agent prompts stop failing. Nikki uses
  the local browser when the Docker one isn't running, keeps talking in a
  conversation instead of jumping to tools, and remembers follow-ups and
  what you were working on.
- **A Windows installer on GitHub.** The release now includes
  `Nikki_Slim_Setup_v4.1.0.exe` next to the portable zip.

## 2026-12-21: v4.1.1, Apple silicon only on macOS

- **Intel Macs are no longer built.** The macOS build now targets Apple silicon
  (arm64) only. GitHub's Intel runners and Homebrew are dropping Intel Macs, and
  4.1.0 never shipped an Intel build either: its x86_64 job ran on an Apple-silicon
  runner and published arm64 files under that name.

## 2026-12-30: one engine, one browser

- **Nikki works in the browser you have open.** Her own browser window,
  Playwright and the `.browser_profile*` folders are gone.
- **Desktop control is Rust only.** `nikki-ctl.exe` replaces the Python Windows
  driver. macOS and Linux have no web tasks until it supports them.
- **No Docker services, and Nikki no longer manages Ollama.** She still uses an
  Ollama that is already running. The SmolLM default brain is gone.
- **Safer snapshots.** Window titles, Notepad tab names and folder paths are
  hidden from the AI model on the Rust route too.
- **Fixed:** clicks in web tasks were refused as an unknown window, and pinning
  the floating task bar failed.

## 2026-12-30: v5.0.1, redacted error reporting & quieter expected warnings

- **Centralized redacted error reporting.** Added `report_error()`,
  `error_prints_enabled()`, `install_qt_message_handler()`, and
  `install_asyncio_exception_handler()` in `nikki/core/app_log.py`. Caught
  broad exceptions and uncaught `sys`/`threading`/`asyncio`/`Qt` errors now
  print redacted `[Nikki ERROR] ...` lines to `stderr` and write to
  `data/nikki.log` (set `NIKKI_ERROR_PRINTS=false` to quiet console output).
- **Broader visibility across the app.** Instrumented 555 previously silent
  `except Exception` / `except BaseException` handlers across 133 modules to
  route through `report_error()` without risking circular imports or leaking
  secrets.
- **Quieter expected platform conditions.** Missing optional `winrt`/`winsdk`
  bindings in `nikki/perception/ocr.py` and non-admin `Access is denied`
  (`EvtQuery` error 5) on the Windows `Security` event log in
  `nikki/companion/session_watch.py` no longer spam error output.
- **Updated docs.** Refreshed `README.md` release links (`v5.0.1`), reference
  tables (`scripts/update_readme_reference.py`), and `.env.example`
  (`NIKKI_ERROR_PRINTS`).

## 2026-12-30: v5.0.2, native UIA scene/reach & README refresh

- **Native engine updates.** Added scene/reach/action modules in
  `native/crates/nikki-uia` and `native/nikki-ctl` (`scene_types.rs`,
  `windows/reach.rs`, `windows/scene.rs`, `act.rs`) and corresponding updates
  in `nikki/agent/drivers/rust_ctl.py`.
- **README refresh.** Updated platform badges, added a "What's New in v5.0 /
  v5.0.2" summary, updated packaging notes (`nikki_slim.spec`,
  `installer_slim.iss`, `--slim`), and updated the project layout tree
  (`agent/`, `api/`, `mind/`, `native/`, `packaging/`).
