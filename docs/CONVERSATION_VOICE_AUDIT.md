# Conversation and voice: audit and upgrade (2026-11-13)

An audit of how a conversation with Nikki flows from microphone to avatar,
measured against the "Overall Conversation & Voice Upgrade" brief, and what
this pass changed. Nothing here has been run in the live app yet; every
claim is backed by the test suite (see "Tests" below).

## The pipeline, stage by stage

| Stage | Module | What it does |
|---|---|---|
| Start a turn | [nikki/ui/bubble.py](../nikki/ui/bubble.py) `BrowserWorker` | Tap, hotkey or a question she asked opens one listen; typed lines go through `submit_typed` |
| Hear | [nikki/interaction/stt.py](../nikki/interaction/stt.py) | Local faster-whisper (Google fallback), baseline threshold, other apps ducked while listening, cancellable listen |
| Keep listening | [nikki/interaction/follow_up.py](../nikki/interaction/follow_up.py) | Mic stays open a few seconds after each answer; closers and goodbyes end it |
| Understand | [nikki/automation/commands.py](../nikki/automation/commands.py) `handle` | Mute, feelings (social cues), open questions, "go on", chat vs. command routing, intent registry, AI tools, offline small talk |
| Feel | [nikki/ai/social_cues.py](../nikki/ai/social_cues.py), [nikki/ai/emotion_engine.py](../nikki/ai/emotion_engine.py) | What they said and how, into her mood before she answers |
| Remember | [nikki/ai/conversation.py](../nikki/ai/conversation.py), [nikki/ai/llm.py](../nikki/ai/llm.py) `build_context` | Turn history (only exchanges), facts, profile, journal, recall, to-dos, goals, projects, tone, interruptions |
| Think | [nikki/ai/llm.py](../nikki/ai/llm.py) | Streamed reply, emotion first, sentence by sentence; model fallback list; planner tools when an action is asked |
| Speak | [nikki/interaction/tts.py](../nikki/interaction/tts.py) | Per-avatar voice, mood delivery, next sentence synthesized while this one plays, interrupts, the unsaid record |
| Perform | [nikki/avatar/performance.py](../nikki/avatar/performance.py), [nikki/ui/ui_speech.py](../nikki/ui/ui_speech.py) | One timeline per line: text reveal, body action, face, mouth level from the real audio |
| Show | [nikki/avatar/avatar_3d.py](../nikki/avatar/avatar_3d.py), [nikki/avatar/ui_animation.py](../nikki/avatar/ui_animation.py) | 3D head lift, glow, listening and emotion clips; 2D mouth and face |

## Against the brief

| Requirement | Already there before this pass | Gap found | This pass |
|---|---|---|---|
| Natural conversation | Streamed persona prompt, history, Hinglish, offline small talk, repeated-opener guard | Small-talk patterns fired inside ordinary sentences | Tightened patterns |
| Voice end to end | Tap, hotkey, follow-up listening, answering her own questions | None structural | Unchanged |
| Avatar sync | One timeline drives text, body and face | Mouth followed a letter-count guess, not the audio | Mouth level from the real audio, offset by speaker latency, every avatar |
| Smart listening | Tap or voice interrupt, follow-up turns | A typed line waited out an open mic (up to 6 s per listen); after being cut off she forgot what she was saying | Typing closes the mic at once; "go on" resumes |
| Context | Facts, profile, recall, journal, situation | To-dos and goals missing from the model's context | Open to-dos, goals, projects and recent tone in context |
| Emotional intelligence | Social cues into the emotion engine, mood-shaped delivery | "I am stressed" (long form, common from speech recognition) wasn't recognized; tone never reached the model | Long forms folded in; tone kept for 15 minutes |
| Smart assistance | Planner tools, chat vs. task routing | A feeling plus a command ("I'm bored, let's play rock paper scissors") risked a tool-less reply | A matched command or request always wins |
| Performance | Latency HUD, pipelined TTS, model cooldown | Silence while a slow model starts | "Hmm, let me think" after 2.5 s, kept out of history |

## Commits in this pass

1. `0319174` Adopt last night's conversation upgrade, with its rough edges fixed.
2. `9b474a4` Move her mouth with her real voice, on every avatar.
3. `55abe57` Let typing cut in at once while she listens or talks.
4. `a12ce35` Remember what she was saying when cut off, and go on when asked.
5. `15ff7bc` Say "hmm, let me think" when a reply is slow to start.
6. This document, the end-to-end test, and long-form feelings.

## Tests

- `tests/test_e2e_conversation_voice.py` runs one whole conversation on
  Michelle, CloneX, Anime Nikki and the robot. A spoken feeling, a
  follow-up, an interruption and a typed "go on" go through the real
  listener, handler, context builder, TTS worker and avatar driver. Only the
  microphone, the model and the speaker are replaced.
- `tests/test_lip_sync.py`, `tests/test_typed_cut_in.py`,
  `tests/test_interrupt_resume.py`, `tests/test_thinking_sound.py` and
  `tests/test_conversation_voice_upgrade.py` cover each piece.

## Not done, and open risks

- **Not run live.** Lip-sync feel, the 2.5 s thinking delay and the
  cancellable listen with a real PyAudio stream need a live session.
- **Voice barge-in default.** Uncommitted edits in the working tree (not
  part of this pass) turn `NIKKI_VOICE_INTERRUPT` on by default and make it
  more sensitive. Without a headset her own voice can trigger it, which is
  why it was opt-in, and one existing test fails with that change.
- **Proactive screen vision.** An uncommitted module in the working tree,
  `nikki/perception/proactive_vision.py`, is on by default and sends a
  full-screen screenshot to the cloud model every few minutes. It should be
  opt-in (default off) before it is committed, like every other sensing
  feature here.
- **No real phoneme lip sync.** Michelle and CloneX have no mouth morph
  targets, so on them the voice shows as head lift and glow, not lips.
