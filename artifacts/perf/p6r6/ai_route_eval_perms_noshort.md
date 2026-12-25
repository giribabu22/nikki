| AI-first, qwen2.5:7b-instruct | 177/193 (92%) | 1 | 8 | 0 | 2.08 s / 3.25 s |

Several steps, qwen2.5:7b-instruct: 20/24 planned exactly right
Split: all, 217 cases, 2026-12-24

| Router | Correct | False actions on chat | Asked first | Added an unasked step | Median / p90 decision |
|---|---|---|---|---|---|
| Keyword path (before) | 114/193 (59%) | 0 | - | - | <10 ms |
| AI-first, qwen2.5:7b-instruct | 177/193 (92%) | 1 | 8 | 0 | 2.08 s / 3.25 s |

Several steps, qwen2.5:7b-instruct: 20/24 planned exactly right

### qwen2.5:7b-instruct: wrong or changed

- `it's too loud` [dev] -> ask:SYSTEM_VOLUME_DOWN via tool:use_skill (want SYSTEM_VOLUME_DOWN; before: chat)
- `crank it up` [dev] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `make sure i remember to pay rent on friday` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `look for reviews of the new kia seltos` [holdout] -> ask:AGENT_TASK via tool:run_task (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `is my laptop charging` [holdout] -> chat via unmapped (want SYSTEM_BATTERY, SYSTEM_STATUS; before: chat)
- `i can barely hear anything` [holdout] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `louder please` [holdout] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `shut this window` [holdout] -> ask:WINDOW_CLOSE via tool:close_window (want WINDOW_CLOSE; before: chat)
- `go back to the previous tab` [holdout] -> OPEN_APP via tool:navigate_browser (want DESKTOP_BROWSER_PREV_TAB; before: BROWSE_BACK)
- `quiz me on system design` [holdout] -> ask:START_INTERVIEW via tool:start_interview (want START_INTERVIEW, PRACTICE_WEAK_TOPIC; before: chat)
- `note that i prefer tea over coffee` [holdout] -> ask:PREFERENCE_STATEMENT via tool:use_skill (want REMEMBER_FACT, NOTE_ADD; before: chat)
- `tidy up my downloads folder by file type` [holdout] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `can you stop talking about music` [holdout] -> mute via chat (want chat; before: mute)
- `i need the snipping tool` [fresh] -> chat via unmapped (want OPEN_APP, SYSTEM_SCREENSHOT; before: chat)
- `capture my screen` [fresh] -> chat via chat (want SYSTEM_SCREENSHOT; before: chat)
- `can you help me prepare for a behavioral interview` [fresh] -> chat via unmapped (want START_INTERVIEW, PRACTICE_WEAK_TOPIC; before: chat)
- `sign me up for the newsletter on that site` [fresh] -> chat via unmapped (want AGENT_TASK, WEB_GOAL; before: chat)
- `organize my desktop files into folders by type` [fresh] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `my mom keeps reminding me to call her` [fresh] -> ask:REMIND_ONESHOT via tool:set_reminder (want chat; before: chat)
- `what is photosynthesis` [fresh] -> WEB_SEARCH via tool:web_search (want chat; before: chat) FALSE ACTION
- `my boss keeps adding tasks to my list` [fresh] -> ask:TODO_ADD via tool:add_todo (want chat; before: chat)

### qwen2.5:7b-instruct: several-step requests planned wrong

- `note that the meeting moved to friday and add prepare slides to my tasks` -> TODO_ADD then ask:NOTE_ADD (want NOTE_ADD/REMEMBER_FACT then TODO_ADD)
- `minimize chrome and bring up vs code` -> WINDOW_MINIMIZE then WINDOW_MAXIMIZE (want WINDOW_MINIMIZE then WINDOW_FOCUS/OPEN_APP)
- `set a timer for 20 minutes and play some focus music` -> PLAY_MUSIC (want REMIND_ONESHOT/TIMER_SET/REMIND_RECURRING then PLAY_MUSIC)
- `switch to chrome and turn the volume up` -> SYSTEM_VOLUME_UP then WINDOW_FOCUS (want WINDOW_FOCUS/OPEN_APP then SYSTEM_VOLUME_UP)

