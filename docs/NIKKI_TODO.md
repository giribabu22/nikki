# Nikki: to-do list

Goal: Nikki is a 3D companion who lives on the desktop and behaves like a real person. She knows what you're working on, notices when you're stuck or upset, remembers your days, and talks to you based on all of that.

Status as of 2026-12-02. Tick items off as they're done.

## 0. Right now
- [ ] Quit Nikki from her menu and start her again. Until then she runs this morning's code, without the break-reminder fix, the day recap or the fake-action guard.
- [ ] After the restart, ask "what did I do today" and check that each project shows its minutes.
- [ ] Ask her to do something she can't. She should say she hasn't done it rather than pretend.
- [ ] Decide what happens to the other session's uncommitted edits in 19 files under `nikki/ai/` (planner, moods, her instructions; about 640 lines): commit them, rework them or drop them.

## 1. Brain (talks like a real person)
- [x] Stop her claiming actions that never happened (`ca25301`)
- [x] Save each reply once in conversation history (`90f452f`)
- [x] Name the model that actually runs in `.env` (qwen2.5:7b-instruct)
- [ ] Decide on a stronger brain. qwen2.5:7b is the most your 8 GB graphics card holds; a cloud model would be smarter but sends your conversations off the laptop.
- [ ] The model often skips the `{"emotion", "speech"}` reply format, so her emotion is missing on those turns. Make that format reliable.
- [ ] When she misses what you said (speech-to-text garbles it), ask you to repeat instead of guessing.

## 2. Serious emotional moments (missing)
- [ ] Spot real distress (hopeless or self-harm talk, "I can't do this anymore"), not just "I'm stressed".
- [ ] In those moments, slow down, be gentle, stay with you and drop jokes and suggestions.
- [ ] For crisis words, offer a real helpline: Tele-MANAS 14416 in India.
- [ ] Track mood over days (rough day, rough week) and check in later: "Yesterday was hard, how are you today?"
- [ ] Combine more signals: what you say, your voice tone, late nights, long sessions without breaks.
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
- [ ] Bring yesterday's work and mood into today's first conversation without being asked (lightly).
- [ ] Weekly summary of what you worked on and how you felt.

## 5. Body (3D on the desktop)
- [x] Emotion shows in her whole body, her hands move while she talks, she breathes, and she has her own moves, landings and stumbles
- [ ] **Decide on her face (E5).** Michelle has no smile, frown, blink or lip movement. Options: add face shapes in Blender (best, most work), make the robot avatar the default, or stay faceless.
- [ ] Lip movement in time with her voice (after the face decision).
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
- [ ] 3 tests already fail before the latest commits: `test_avatar_3d` camera framing, `test_dev_tools_server` config, and `test_props_3d` QML (the Clonex scene file is missing from a clean checkout).
- [x] `tests/test_every_intent.py` no longer touches the real microphone: a conftest guard makes opening it raise OSError (71b7775). The file passes again.
