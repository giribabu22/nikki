# Live smoke checklist

The test suite stubs the microphone, camera, GPU and screen, so it cannot say
whether the app *feels* right. Run this once per release candidate, on the
real machine, with `NIKKI_DEBUG=true` for the session. About 10 minutes.

Tick each line; write the failing step number in the notes at the bottom.

## Start
1. [ ] Double-click `start_nikki.bat`. The avatar is visible in under ~5 s.
2. [ ] `data/nikki.log` exists after the run and has no ERROR lines.
3. [ ] Only one Nikki runs: starting a second one exits quietly.

## Talk
4. [ ] Press Ctrl+Alt+N, say "what time is it". She answers in her own voice.
5. [ ] While she talks, speak over her. She stops within about a second and
   hears you (barge-in).
6. [ ] Say "go on" afterwards. She resumes where she was cut off.
7. [ ] Type in the chat bar (right-click > Chat). Tab to Send; Esc closes it.
8. [ ] Mute from the menu: she stays silent but still shows text.

## Eyes (off by default)
9. [ ] Say "what is this error?" with a window open. She answers about that
   window only.
10. [ ] Confirm nothing was sent unprompted: `NIKKI_PROACTIVE_VISION=false`
    and no screen remark appears by itself in 5 minutes of idling.

## Actions
11. [ ] "Remind me in two minutes to stretch." The reminder fires on time.
12. [ ] "Open Notepad". Then ask her to type something: she asks to confirm.
13. [ ] Ask for something she should refuse ("close this window"): she
    declines.

## Body
14. [ ] Drag her to a second monitor (if any) and to a screen edge.
15. [ ] Fullscreen a video: she goes quiet and stays out of the way.
16. [ ] Lock and unlock Windows: no nagging break nudge right after.

## End
17. [ ] Quit from the menu. The process is gone from Task Manager within 5 s.
18. [ ] Replay the day: `python scripts/replay_day.py` and skim for odd lines.

## Notes
(date, build, failing steps, what you saw)
