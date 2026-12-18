# Nikki: to-do list

Goal: Nikki is a 3D companion who lives on the desktop and behaves like a real person. She knows what you're working on, notices when you're stuck or upset, remembers your days, and talks to you based on all of that.

Status updated after the Natural Communication 7-day sprint (2026-12-14). Tick remaining items as they're done.

## 0. Right now
- [x] Day recap (`what did I do today`), project minutes, and fake-action `reply_guard` wired across commands & planner.

## 1. Brain (talks like a real person)
- [x] Stop her claiming actions that never happened (`ca25301`)
- [x] Save each reply once in conversation history (`90f452f`)
- [x] Name the model that actually runs in `.env` (qwen2.5:7b-instruct)
- [ ] Decide on a stronger brain. qwen2.5:7b is the most your 8 GB graphics card holds; a cloud model would be smarter but sends your conversations off the laptop.
- [x] Structured `{"emotion", "speech", "body_action"}` reply parsing and incremental streaming JSON extractor wired cleanly (`llm.py`).
- [x] When speech-to-text is unclear/low-confidence, Nikki asks once to clarify and retries instead of guessing (`bubble.py`).

## 2. Serious emotional moments
- [x] Detect crisis & distress (English + Hinglish variants) and slow down empathetically without jokes or offline errors (`llm.py`, `commands.py`, `smalltalk.py`).
- [x] Offer crisis helpline resources including Tele-MANAS 14416 in India (`commands.py`).
- [x] Track mood over days (`digests.py`, `insights.py`) and gently check in on first chat of the day (`llm.py`, `daily.py`).
- [x] Combine signals across user cues, late-night hours, hydration tally, and work duration (`llm.py`).
- [ ] Teach the camera to recognise a sad or tired face. Today it only detects a smile.

## 3. Understanding the screen (privately, on the laptop)
- [ ] Read window titles: which file, page or ticket you're on, not just which app.
- [ ] Read on-screen text on the laptop itself, so no screenshots go to the cloud.
- [ ] Work out what you're trying to do from that, and confirm with you before acting on a guess.
- [ ] Improve stuck detection: the same error on screen for 20+ minutes, repeated searches for the same problem, a test failing again and again.
- [ ] When you're stuck, offer help once, briefly. Stay quiet during deep focus unless you're stuck.
- [ ] Test the existing stuck signals (failing builds, app-switching, uncommitted changes) on real work.

## 4. Memory
- [x] Daily journal, facts about you, memory search, "what do you remember about X", "forget X"
- [x] Day recap with time per project (`8483262`, needs a restart)
- [x] Bring yesterday's work and mood into today's first conversation lightly (`llm.py`, `daily.py`).
- [x] Weekly summary of what you worked on, breaks, meetings, interviews, tough days, and how you felt (`insights.py`, `llm.py`).

## 5. Body (3D on the desktop)
- [x] Emotion shows in her whole body, her hands move while she talks, she breathes, and she has her own moves, landings and stumbles
- [x] **3D faces & lip-sync:** CloneX (`ClonexBlend.qml`), Anime Nikki (`MiraBlend.qml`), and Robot (`RobotExpressiveBlend.qml`) support audio-driven mouth/jaw lip-sync via `mouthLevel`; Michelle stays subtle vertical voice modulation + glow due to no face morph targets.
- [ ] E6: give her movement intent: walk somewhere with purpose, glance back at you, settle into a spot, vary her idle the longer she's still.
- [ ] Check her size on screen (120x180 now). Does she feel present enough?
- [ ] Measure how alive she looks with `scripts/liveliness_report.py` on a real session.

## 6. Movement training (nikki-sim)
- [x] Balance, walk, run, jump, left turn, samba, landings and stumbles are trained and in the app
- [ ] Export the right turn (training started 23 Nov, never exported)
- [ ] Train side-steps (left and right) and walking backward
- [ ] Build the webcam recorder so she can learn moves from you
- [ ] Emotion styles of the same move (happy bouncy walk, tired slow walk)

## 7. Open decisions
- [ ] Mixamo licence: Michelle and Xbot come from Mixamo, so the trained clips stay local-only until you decide.
- [ ] Cloud brain or local brain (see section 1).
- [ ] Face option for Michelle (see section 5).

## 8. Housekeeping
- [x] Resolved Qt `QApplication`/`QGuiApplication`/`QCoreApplication` singleton mix and packaging/3D/dev-tools test drift across combined batches.
- [x] `tests/test_every_intent.py` no longer touches the real microphone: a conftest guard makes opening it raise OSError (71b7775). The file passes again.
