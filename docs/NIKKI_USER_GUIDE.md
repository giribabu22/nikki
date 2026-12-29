# Nikki User Guide

Nikki is a desktop companion that lives on your screen. You can talk to her or type to her. She sets reminders, opens apps and arranges windows, plays music, looks things up, researches the web, runs mock interviews and plays games. She also remembers what you tell her. She reacts to you with a face, a body and a voice.

This guide is for people using Nikki, not developing her. Every phrase in it is one Nikki understands today (version 4.1.0). For the complete list, say **"what can you do?"** or open **Hub › Help & examples**.

## Contents

1. [Install and first start](#1-install-and-first-start)
2. [Your first conversation](#2-your-first-conversation)
3. [Talking and typing](#3-talking-and-typing)
4. [Commands and shortcuts](#4-commands-and-shortcuts)
5. [AI brains and models](#5-ai-brains-and-models)
6. [Memory](#6-memory)
7. [Everyday help](#7-everyday-help)
8. [Desktop control](#8-desktop-control)
9. [Web tasks and research](#9-web-tasks-and-research)
10. [Approvals and safety](#10-approvals-and-safety)
11. [Personality and play](#11-personality-and-play)
12. [Camera, gestures and eye control](#12-camera-gestures-and-eye-control)
13. [The Nikki Hub](#13-the-nikki-hub)
14. [Settings and permissions](#14-settings-and-permissions)
15. [Troubleshooting](#15-troubleshooting)
16. [FAQ](#16-faq)

---

## 1. Install and first start

**Windows installer.** Run the Nikki setup program. The slim installer is small. Camera and gesture support download on first use, and Nikki asks first.

**From source.** In the project folder, run `start_nikki.bat`, or run `python main.py` inside the virtual environment.

**First start** opens a four-step setup:

1. **Welcome**
2. **Microphone**: pick your mic and test it.
3. **AI brain**: choose how Nikki thinks (see [section 5](#5-ai-brains-and-models)). You can skip this step, and many things still work without a brain.
4. **Ready**: choose what Nikki may do, such as control app windows, use your browser tabs, see your screen and look things up online.

You can set up the speaker and camera later in **Hub › Devices**.

## 2. Your first conversation

1. **Click Nikki** on your desktop, or press **Ctrl+Alt+N**.
2. Speak when she's listening (a small waveform appears).
3. Try one of these:
   - "What's the weather today?"
   - "Set a timer for 15 minutes"
   - "Tell me a funny joke"
   - "Check my CPU load, RAM usage, and battery"
   - "Sit down in your chair"

After she answers, the mic stays open for a few seconds, so you can ask a follow-up without clicking again. Say **"that's all"** or **"bye"** to end.

## 3. Talking and typing

| Way | How |
| --- | --- |
| Click | Click Nikki and speak |
| Hotkey | **Ctrl+Alt+N** from any app |
| Wake word | Say "Nikki". This is off by default; turn on **Wake word** in Settings |
| Type | **Hub › Talk to Nikki**, or the floating chat bar. Up/Down recalls what you typed before |
| Menu | Right-click Nikki or the tray icon |

Useful habits:

- **Interrupt her** by talking over her. She stops speaking.
- **"go on"** or **"what were you saying"** picks up where she was cut off.
- **"be quiet"** mutes her: "for a bit" is 10 minutes, "for some time" is 30 minutes. **"unmute"** or **"wake up"** brings her back.
- **Silent mode** (in the menu) shows text instead of speaking. Say **"speak again"** to turn it off.
- **Languages:** Nikki can listen in English, Hindi and Telugu. Pick the language in **Hub › AI setup**.

## 4. Commands and shortcuts

### Keyboard

| Keys | Does |
| --- | --- |
| **Ctrl+Alt+N** | Talk to Nikki |
| **Ctrl+Alt+Shift+X** | Stop everything |
| **Esc, Esc** (quickly) | Stop everything |

### Phrases by topic

These come from Nikki's built-in help. Words in [brackets] are yours to fill in.

**System:** "what time is it", "battery", "cpu or system status", "disk space", "am I online", "what's running", "full system report", "lock the screen", "screenshot", "take a photo", "record my screen" / "stop recording", "volume up" / "volume down" / "mute the volume", "read my clipboard".

**PC checks:** "wifi status", "ping google.com", "flush dns", "health check", "set brightness to [level]", "organize downloads", "backup [folder]".

**Info:** "who is [name]", "weather in [place]", "time in [place]", "news today", "translate [word]", "define [word]", "calculate [sum]", "currency USD to INR", "what's my IP", "ask nikki [anything]".

**Music:** "play [song] on youtube" (works without a brain), "play [song]" (with a brain), "stop music", "next track", "previous track", "open youtube [search]", "open the book [title]".

**Several steps at once** (needs "AI decides every request", which is on by default):

- "open notepad, then snap it to the right"
- "set a timer for 20 minutes and play some focus music"
- "add milk to my to-do list and remind me to buy it at 7 pm"

## 5. AI brains and models

Nikki works in two layers:

- **Built-in commands** (timers, reminders, apps, windows, music, PC checks, small talk) work **without any AI**.
- An **AI brain** adds free conversation, screen help, research, interviews, planning and multi-step requests.

Choose a brain in **Hub › AI setup**:

| Choice | What it is |
| --- | --- |
| **Ollama** (recommended) | Free local models on your PC. One-click downloads include SmolLM2 (~390 MB), Llama 3.2 3B (~2 GB), Qwen 2.5 3B (~1.9 GB) and DeepSeek-R1 1.5B (~1.1 GB) |
| **LM Studio** | Another local model app |
| **Google Gemini** | Cloud. Needs an API key |
| **Other AI server** | Any OpenAI-compatible address |
| **Built-in brain** | Experimental. Runs Gemma inside Nikki and needs an optional add-on |

On most PCs, Nikki prepares a small local model (SmolLM2 through Ollama) by herself in the background on first start. On PCs with less than about 6 GB of RAM she skips this and recommends a cloud key instead.

**Screen help** ("look at my screen") needs a model that can see images: a cloud model, or a vision model in Ollama.

The **speech engine** (Whisper on CPU or GPU, or Google) is also chosen in **AI setup**.

## 6. Memory

| Say | Nikki |
| --- | --- |
| "remember that I like [thing]" | Saves it |
| "what do you remember about me" | Tells you what she knows |
| "what do you remember about [topic]" | Searches everything she has saved |
| "that's wrong, it's [fact]" | Corrects it |
| "where were we" / "continue from yesterday" | Picks up your last work |
| "what did I do today" | Recaps your day |
| "forget this" / "forget today's memories" | Deletes recent memories |
| "forget everything about [topic]" | Deletes one topic |
| "clear all Nikki memory" | Deletes everything |

If you tell her something that contradicts an earlier fact, she asks which one is right. Memory stays on your PC, in Nikki's `data` folder.

## 7. Everyday help

**Reminders and timers**

- "remind me in 10 minutes to stretch"
- "remind me tomorrow at 9 AM to call the bank"
- "remind me every 30 minutes to drink water"
- "remind me when I open Chrome to check email"
- "snooze", "my reminders", "cancel my reminder about [thing]"

If you leave out the time, Nikki asks for it. Reminders that come due while Nikki is closed are delivered when she starts again.

**Notes and to-dos:** "note this down [text]", "add [task] to my to-do list", "mark [task] done", "show my to-do list".

**Your day:** "brief me" (morning briefing), "recap my day", "help me plan today", "what should I do next", "move [task] to tomorrow", "join my meeting".

**Goals and learning:** "my goal is to [goal]", "track project [name]", "I want to learn Python", "give me an exercise", "how is my learning going".

**Calendar:** in Setup, give Nikki the path or link of a calendar `.ics` file. She reads it but cannot change it.

**Suggestions:** Nikki sometimes offers help, for example before a meeting or after a long stretch of work. Answer "yes", "later" or "no". Say **"stop suggesting that"** to mute one kind, or **"stop all suggestions"** to mute them all.

**Interview practice**

- "start a 15 minute interview", "start a 30 minute senior system design interview"
- "practice my weak topic", "revise my last interview", "interview stats"
- During an interview: "repeat", "hint", "skip", "pause", "stop the interview"

Without an AI brain, Nikki still asks questions, but she won't score your answers.

## 8. Desktop control

**Apps and windows:** "open [app or website]", "open downloads", "switch to [app]", "minimize [app]", "maximize [app]", "snap [app] to the left", "close [app]", "save the file in [app]".

**Browser tabs** (your own browser): "list browser tabs", "switch to the [name] tab", "open a new tab", "close this tab", "reopen tab", "refresh the page", "browser zoom in".

**Files:** "organize my Downloads folder", "tidy my desktop by type", "undo the last file change".

**Inside apps** (optional: turn on **UI automation** in Settings): "what can I click in notepad", "click save in notepad", "type hello into notepad".

**Desktop tasks:** "Open Calculator and calculate 7 times 8". While a task runs, Nikki moves her own cursor. If you move your mouse, she pauses for a few seconds.

**On-screen pointers:** "Draw a circle around the search button", "Draw an arrow pointing to the toolbar", "Show a checklist to review settings and save changes".

Nikki will never shut down, restart or sign out of your PC.

## 9. Web tasks and research

**Research** works as soon as you have a brain:

- "research the best budget earbuds" (she reads a few pages and summarizes them)
- "open the second link", "what links did you find"
- "compare [this] and [that]"

**Web tasks**, where Nikki uses a website for you, need the **"Do web tasks for me"** permission, which is off by default:

- "open amazon and search for earbuds"
- "find the cheapest iphone on flipkart"
- "look for backend engineer jobs in Bangalore over 20 lpa" (she ranks jobs against your profile and saves drafts; she never applies for you)

Nikki works in a new tab of the browser you have open (Windows only), so sites see you as signed in. She reads only the tab she opened, unless you say "in my browser" or "this tab".

**Steering a running task:** "pause the task", "resume the task", "take control", "what are you doing", "redirect the current task to [goal]", "after that research [topic]", "stop the task".

## 10. Approvals and safety

- Before anything consequential (submitting a form, placing an order, sending, downloading), Nikki **asks first**. A card with a countdown appears. Answer by voice or click. If you don't answer within 2 minutes, the answer is no.
- She **never types passwords, card numbers or codes**.
- **Stop everything** at any time: say "stop everything", press **Ctrl+Alt+Shift+X**, or press **Esc** twice.
- **Hub › Voice & desktop controls** shows past tasks, their results (verified, uncertain or failed) and a tamper-evident activity log you can verify. It also has rules you can tighten, such as blocking a site or always asking before clicks.
- Secrets such as your API key are stored encrypted by Windows, not in plain text.

## 11. Personality and play

Nikki has her own personality, moods and needs, and your friendship with her grows over time ("how is our relationship"). Some games unlock as it grows.

**Move her:** drag her, pet her (click and hold), or toss her. Or say:

- "follow me" / "stay here"
- "sit on the window" / "get down"
- "sit on the chair" / "stand up"
- "play ball" / "use your phone" / "dance" / "go to sleep"

**Look:** right-click › Appearance changes the model (Robot, Michelle, Human, Anime Nikki), the size, the walking speed and the accessory.

**Behaviour:** right-click › Behaviour offers Quiet, Balanced, Playful or Very Social.

**Games:** "play trivia", "word guess", "guess the number", "rock paper scissors", "hide and seek", "memory cards", "reaction time", "target practice".

**Just talk:** "how are you", "tell me a fun fact", "why did you say that".

## 12. Camera, gestures and eye control

The camera is **off** until you allow it. Nikki never saves camera frames.

1. Allow the camera in **Settings › Permissions** (or when Nikki asks).
2. Say **"start gesture control"**. The first time, Nikki offers to download gesture support.

| Gesture | Does |
| --- | --- |
| Turn your head | Moves the cursor ("recenter" if it drifts) |
| Pinch thumb + index | Click; hold to drag |
| Pinch thumb + middle | Right click |
| Thumb + pinky, raise or lower | Zoom |
| Two fingers up | Scroll |
| Open palm, held | Pause |
| Right wink | Left click (long wink = drag) |
| Left wink | Right click |
| Double blink | Double click |
| Eyes closed 1.5 s | Emergency pause |
| Nod / shake | Yes / no to Nikki's question |

Tune it by voice: "make the cursor faster", "cursor is too jumpy", "precision mode". The **accessibility wizard** ("accessibility wizard") walks you through setup, and **"calibrate my eyes"** enables eye-tracking phrases like "click here" and "switch to this window".

**Hand play:** "start hand play", then "rotate mode", "scale mode" or "animate mode" lets you move Nikki with your hands.

**Accessibility mode** and **large target mode** ("accessibility mode on", "large target mode on") make targets bigger, including on web pages.

## 13. The Nikki Hub

The Hub is Nikki's main window. Open it from the tray icon or the right-click menu.

| Page | Use it for |
| --- | --- |
| Home | Start here, and see what needs attention |
| Talk to Nikki | Typed chat |
| History | Everything you and Nikki said, searchable |
| Today | Meetings, plan, to-dos, notes |
| Interview | Mock interviews |
| Gold | Gold prices and a jewellery calculator (experimental; history is simulated, so not real advice) |
| Activities | Games and help inside other apps |
| Desktop Nikki | How Nikki looks and behaves |
| Voice & desktop controls | Tasks, approvals, activity log, rules |
| Devices | Mic, speaker, camera, add-on downloads |
| AI setup | Brain, models, speech engine, language |
| Settings | Everything else, permissions, tool servers |
| Help & examples | Phrases with a **Try** button |

## 14. Settings and permissions

**Permissions** (Settings › Permissions):

| Switch | Default |
| --- | --- |
| Control app windows | on |
| Use your browser tabs | on |
| Do web tasks for me | off |
| Personal info, calendar and memory | on |
| Read documents and spreadsheets | on |
| Write and fill documents | on |
| Send emails and calendar invites | off |
| Microphone | on |
| Camera | off |
| See your screen | on |
| Look things up online | off |

If a request needs a permission that is off, Nikki tells you which one.

Commonly changed **settings** (Hub › Settings): talk hotkey, wake word, conversation mode, voice, mic and speaker, theme (light, dark or follow Windows), break reminders, suggestions, cursor follow, window sitting.

## 15. Troubleshooting

| Problem | Try |
| --- | --- |
| Nikki doesn't hear me | Check **Hub › Devices** (mic meter). Check Windows Settings › Privacy › Microphone. Speak after the waveform appears |
| She mishears names or words | Pick a larger Whisper model or your language in **AI setup** |
| "I need a brain for that" | Set one up in **Hub › AI setup** |
| "Look at my screen" doesn't work | Use a vision-capable model (cloud, or a vision model in Ollama) |
| Weather or news fails | Turn on **Look things up online** |
| Web task refused | Turn on **Do web tasks for me** |
| Gestures don't start | Allow the camera, then let Nikki download gesture support |
| Meeting join fails | Sign in to Google in the browser you have open |
| Something is missing or broken | Run the **System Doctor** from the app window, or `python -m nikki.core.deps_check --fix` |
| Nikki crashed | She restarts by herself (up to 5 times in 30 minutes). Logs are in `data/nikki.log` |
| She talks too much | "be quiet", the Quiet behaviour preset, or "stop all suggestions" |

## 16. FAQ

**Does Nikki work offline?** Yes, for built-in commands, reminders, notes, apps, windows, PC checks and small talk, and also for conversation with a local brain. Weather, news, research and web tasks need the internet.

**Is my microphone always on?** No. It opens when you click, press the hotkey, or after she asks you something. It is only always listening if you turn on the wake word.

**Does she record the camera?** No. Frames are processed live and never saved.

**Where is my data?** In Nikki's `data` folder on your PC. Nothing is uploaded unless you choose a cloud brain or cloud speech recognition.

**Can she buy things or send email on her own?** No. Purchases and submissions always ask first. Email sending is off unless you enable it and allow **Send emails**, and every send asks first.

**Can she shut down my PC?** No, by design.

**Is face login secure?** It is a convenience check, not strong biometrics. A passphrase fallback exists.

**Does she work on Mac or Linux?** Builds exist, but several Windows-only features (inside-app control, global hotkeys, OCR, notifications) are limited or missing there.
