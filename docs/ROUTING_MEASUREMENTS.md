# AI-first routing measurements

Written by `scripts/ai_route_eval.py`. Cases: `tests/fixtures/ai_routing_cases.jsonl`.

Split: all, 189 cases, previous 2 exchanges as history, 2026-12-10

| Router | Correct | False actions on chat | Asked first | Median / p90 decision |
|---|---|---|---|---|
| Keyword path (before) | 109/189 (58%) | 0 | - | <10 ms |
| AI-first, qwen2.5:7b-instruct | 183/189 (97%) | 0 | 5 | 0.67 s / 1.08 s |
| AI-first, qwen2.5:3b | 156/189 (83%) | 3 | 13 | 0.56 s / 0.70 s |

### qwen2.5:7b-instruct: wrong or changed

- `tell me at 4 to join the client call` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `what's the forecast for this weekend` [holdout] -> WEB_SEARCH via tool:web_search (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `quiz me on system design` [holdout] -> AGENT_TASK via tool:run_task (want START_INTERVIEW, PRACTICE_WEAK_TOPIC; before: chat)
- `note that i prefer tea over coffee` [holdout] -> chat via chat (want REMEMBER_FACT, NOTE_ADD; before: chat)
- `i don't feel like working` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want chat; before: chat)
- `can you stop talking about music` [holdout] -> mute via chat (want chat; before: mute)
- `add renew passport to my tasks` [fresh] -> ask:TODO_ADD via tool:add_todo (want TODO_ADD; before: chat)
- `sign me up for the newsletter on that site` [fresh] -> ask:AGENT_TASK via tool:run_task (want AGENT_TASK, WEB_GOAL; before: chat)
- `my mom keeps reminding me to call her` [fresh] -> ask:AGENT_TASK via tool:run_task (want chat; before: chat)

### qwen2.5:3b: wrong or changed

- `put on something relaxing to listen to` [dev] -> ask:AGENT_TASK via tool:run_task (want PLAY_MUSIC; before: chat)
- `i'm in the mood for some old hindi classics` [dev] -> ask:AGENT_TASK via tool:run_task (want PLAY_MUSIC, chat; before: chat)
- `set a timer for 10 minutes` [dev] -> TODO_ADD via tool:add_task (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: TIMER_SET)
- `launch spotify` [dev] -> AGENT_TASK via tool:run_task (want OPEN_APP; before: chat)
- `get me into excel` [dev] -> ask:AGENT_TASK via tool:run_task (want OPEN_APP; before: chat)
- `crank it up` [dev] -> ask:AGENT_TASK via tool:run_task (want SYSTEM_VOLUME_UP; before: chat)
- `what time is it` [dev] -> SYSTEM_STATUS via tool:system_status (want SYSTEM_TIME, TIME_CHECK; before: SYSTEM_TIME)
- `my friend just opened a new cafe` [dev] -> ask:AGENT_TASK via tool:run_task (want chat; before: chat)
- `throw on some punjabi party songs` [holdout] -> ask:AGENT_TASK via tool:run_task (want PLAY_MUSIC; before: chat)
- `queue up some workout tracks` [holdout] -> ask:AGENT_TASK via tool:run_task (want PLAY_MUSIC; before: chat)
- `make sure i remember to pay rent on friday` [holdout] -> TODO_ADD via tool:add_task (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `wake me up in 15 minutes` [holdout] -> AGENT_TASK via tool:run_task (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `tell me at 4 to join the client call` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `could you open the calculator` [holdout] -> AGENT_TASK via tool:run_task (want OPEN_APP; before: OPEN_APP)
- `pull up file explorer` [holdout] -> ask:AGENT_TASK via tool:run_task (want OPEN_APP; before: chat)
- `will it be cold tonight` [holdout] -> WEB_SEARCH via tool:web_search (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `what's the forecast for this weekend` [holdout] -> WEB_SEARCH via tool:web_search (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `is my laptop charging` [holdout] -> AGENT_STATUS via tool:run_task (want SYSTEM_BATTERY, SYSTEM_STATUS; before: chat)
- `silence the sound` [holdout] -> chat via chat (want SYSTEM_VOLUME_MUTE; before: chat)
- `switch over to slack` [holdout] -> chat via chat (want WINDOW_FOCUS, OPEN_APP; before: chat)
- `make the code window full screen` [holdout] -> chat via chat (want WINDOW_MAXIMIZE; before: chat)
- `bring back the tab i just closed` [holdout] -> chat via chat (want DESKTOP_BROWSER_REOPEN_TAB; before: chat)
- `i don't feel like working` [holdout] -> ask:AGENT_TASK via tool:run_task (want chat; before: chat)
- `can you stop talking about music` [holdout] -> mute via chat (want chat; before: mute)
- `count down five minutes for my tea` [fresh] -> AGENT_TASK via tool:run_task (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `get powerpoint running` [fresh] -> ask:AGENT_TASK via tool:run_task (want OPEN_APP; before: chat)
- `i need the snipping tool` [fresh] -> chat via chat (want OPEN_APP, SYSTEM_SCREENSHOT; before: chat)
- `add renew passport to my tasks` [fresh] -> ask:TODO_ADD via tool:add_task (want TODO_ADD; before: chat)
- `how much disk space is left` [fresh] -> AGENT_TASK via tool:run_task (want SYSTEM_DISK, SYSTEM_STATUS; before: SYSTEM_DISK)
- `the sound is way too low` [fresh] -> SYSTEM_VOLUME_DOWN via tool:control_volume (want SYSTEM_VOLUME_UP; before: chat)
- `sign me up for the newsletter on that site` [fresh] -> WEB_SEARCH via tool:web_search (want AGENT_TASK, WEB_GOAL; before: chat)
- `my laptop is so slow these days` [fresh] -> VISION_ANALYZE_SCREEN via tool:analyze_screen (want chat, SYSTEM_STATUS, SYSTEM_FULL_REPORT, SYSTEM_PROCESSES; before: chat) FALSE ACTION
- `my mom keeps reminding me to call her` [fresh] -> ask:TODO_ADD via tool:add_task (want chat; before: chat)
- `we should plan a trip sometime` [fresh] -> PLAN_TODAY_NOW via tool:plan_today (want chat; before: chat) FALSE ACTION
- `don't set any alarms tonight` [fresh] -> CANCEL via tool:run_task (want chat; before: chat) FALSE ACTION
