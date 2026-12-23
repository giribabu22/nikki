# Step 1: Live Microphone Validation

Date: 2026-12-21. Status: **NOT COMPLETED**. No human speech reached the microphone in the session that ran this, so no scored voice result exists. Nothing in this document is marked correct that was not observed.

## 1. Environment

| Item | Value |
|---|---|
| Machine | Windows 11 Home, RTX 4060 8 GB, 32 GB RAM |
| Speech provider at runtime | `google` (`stt.STT_BACKEND`, `config.STT_BACKEND`, env `NIKKI_STT_BACKEND` all `google`) |
| Google locale sent | `en-IN` (languages listened for: `en,te,hi`) |
| Microphone permission | Nikki `mic_access` granted; Windows privacy not blocking |
| Selected input | Microphone Array (Realtek(R) Audio), device 1 |
| Other inputs present | Realtek HD Audio Mic input (13), Mic Array input (14), Stereo Mix (16), two Bluetooth Hands-Free headsets (OnePlus BulletsWireless Z2 ANC, M434SP) |
| Chat model | `gemma3:4b` via Ollama; router `qwen2.5:7b-instruct`; tiny fallback `smollm2:360m-instruct-q8_0` |
| Code state | Uncommitted working tree; 10 known suite failures (see section 7) |

## 2. What was run and what happened

1. `stt.calibrate()` opened the real microphone: ambient level 183.4 on the first call (a noise burst) and 6.9 on the script's own calibration, speech threshold 40. The microphone captures audio.
2. `python scripts/conversation_live_check.py converse --voice --free 2`:
   - Turn 1: a phrase was captured and sent to Google, which returned nothing intelligible (`unclear`). Only room noise was present.
   - Turn 2: no speech started within 10 s (`silence`).
   - Log: `data/conversation-check-gemma-voice-20261221-200410.jsonl`.
3. The scripted voice run (28 prompts, `data/conversation-check-gemma-voice-20261221-200610.jsonl`) was then started after "go ahead". 27 of 28 prompts ended with `nothing recognised: unclear` and one picked up background speech from the room ("Prem Rog bro I am already thinking something", confidence None), which is not any scripted prompt. No prompt was heard as the scripted text, so the run produced no scored result. It needs a person reading each prompt aloud when it starts.

## 3. Evidence that is not a microphone test

Windows text-to-speech (David and Hazel voices, en-US and en-GB) was sent through Nikki's real Google path (`stt._transcribe`) on 2026-12-21. This confirms the network path, the default provider, the `en-IN` setting and the alternative selection. It does **not** test your voice, accent, pace or room, so it cannot stand in for the live test.

| Spoken (synthesized) | Google transcript, selected | Result |
|---|---|---|
| can we talk about artificial intelligence | same | correct |
| how does machine learning actually work | same | correct |
| can you open paint | can you open Paint | correct |
| open visual studio code and search github for react hooks | open Visual Studio code and search gifts | **wrong**: "github for react hooks" lost (Google ranked a truncated reading first; the correct one was alternative 2; the selector did not pick it because no known word separates them) |
| Nikki can you lock my computer and remind me to call mom at six | Nikki can you lock my computer and remind me to call mum at 6 | correct after repair (top reading was "knock"; the right one was alternative 3) |
| explain how neural networks and transformer models learn from large amounts of training data | same | correct |

Google returned **no confidence value** for any of these, so the "ask again when unsure" guard cannot trigger on Google results.

## 4. Manual test instructions (run this next)

Close other apps that use the microphone. Sit where you normally talk to Nikki.

```
python scripts/conversation_live_check.py converse --voice --brain gemma
```

It prints `Say: <prompt>` for each scripted turn: read it aloud naturally, in your own accent and pace. Actions are dry runs (nothing opens). Then run `--voice --free 15` and talk freely for 15 turns. Repeat once with `--brain tiny`.

Add these to the free run, in this order: a long sentence with a pause in the middle; speak, stop, and continue after 2 s; say a wrong word and correct it ("open notepad ... no, I meant calculator"); a name or app you use (for example "open Visual Studio Code", "search GitHub for React hooks"); "don't open anything, I'm just asking"; a Telugu or Hindi phrase mixed into English; talk over Nikki once.

To read the result table afterwards:

```
python - <<'PY'
import json, sys, glob
f = sorted(glob.glob("data/conversation-check-*-voice-*.jsonl"))[-1]
for l in open(f, encoding="utf-8"):
    d = json.loads(l)
    print(f"{d.get('said','')!r:50} heard={d.get('heard')!r} alts={d.get('alternatives')} conf={d.get('confidence')}")
    print(f"    router={d.get('router')} check={d.get('check')} acted={d.get('acted')} asked={d.get('asked')} matched={d.get('matched')}")
    print(f"    reply={' '.join(d.get('replies', []))[:200]!r}")
PY
```

## 5. Result sheet to fill in

For each turn record: spoken prompt, Google top transcript, selected transcript, intent, ability, reply, correct (yes/no, your judgement). Classify each failure using section 6. Do not count a turn as correct because the script's `matched` flag says so; it only compares the ability name.

| # | Spoken | Google top | Selected | Intent / ability | Reply | Correct | Failure class |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

## 6. Failure classification guide

| Class | Signs in the log |
|---|---|
| Microphone capture | `status` is `silence`/`no_mic`, a clipped start or end, ambient level high, wrong device selected |
| Google recognition | `alternatives` all wrong or empty; wrong words in every alternative |
| Alternative selection | `heard` differs from `alternatives[0]` and is worse, or the right reading sits in `alternatives` but was not chosen |
| Context handling | The topic is empty after on-topic turns; a follow-up ("that", "the models") is answered as new |
| Intent routing | `router`/`check`/`acted` show an ability the speaker did not ask for, or chat where an action was wanted |
| Response generation | Correct route but the reply is wrong, invented, off-topic, or an "I didn't do that" line |

## 7. Known issues (reproduced earlier, typed input unless noted)

- Google gives no confidence, so the low-confidence clarification never fires on Google (reproduced with synthesized audio).
- Context repair cannot fix words outside Nikki's vocabulary ("GitHub" to "gifts").
- Gemma answers took 12-34 s per turn in the typed run; the router model was not loaded in that run, which suggests GPU memory contention (not re-measured here).
- One unreproduced false "I didn't actually do that" reply to a pure chat question.
- Short "On it." filler lines precede some pure-chat answers.
- The tiny model routes correctly but invents facts in answers.
- Suite: 10 failures, none caused by these changes (preference-recall x2 and routing-eval timers x2 reproduced on the last commit; dashboard, screen-inspector and suggestion-flow x2 seen in earlier runs); two further GUI timing tests failed once and passed alone.

## 8. Recommended corrections (not applied; awaiting approval)

1. Use Google's alternatives with the router model as the judge when the top reading contains words unknown to Nikki ("gifts", "knock").
2. Give the Google path a "possibly misheard" signal when alternatives disagree on words, since no confidence exists.
3. Confirm the real GPU memory split between Gemma and the router before judging latency.

## 9. Final recommendation

**NOT APPROVE.** The real-microphone validation was not performed, so the spoken-conversation claims are unverified. Typed benchmark (Gemma 27 of 29 turns, tiny 28 of 29 routing) and synthesized-audio Google results are promising but do not replace a live run. Re-run section 4 and fill in section 5, then decide.
