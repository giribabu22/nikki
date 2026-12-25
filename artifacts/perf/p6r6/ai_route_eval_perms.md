| AI-first, qwen2.5:7b-instruct | 179/193 (93%) | 1 | 8 | 1 | 2.44 s / 3.45 s |

Several steps, qwen2.5:7b-instruct: 21/24 planned exactly right
Split: all, 217 cases, 2026-12-24

| Router | Correct | False actions on chat | Asked first | Added an unasked step | Median / p90 decision |
|---|---|---|---|---|---|
| Keyword path (before) | 114/193 (59%) | 0 | - | - | <10 ms |
| AI-first, qwen2.5:7b-instruct | 179/193 (93%) | 1 | 8 | 1 | 2.44 s / 3.45 s |

Several steps, qwen2.5:7b-instruct: 21/24 planned exactly right

### qwen2.5:7b-instruct: wrong or changed

- `it's too loud` [dev] -> ask:SYSTEM_VOLUME_DOWN via tool:use_skill (want SYSTEM_VOLUME_DOWN; before: chat)
- `crank it up` [dev] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `make sure i remember to pay rent on friday` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `is my laptop charging` [holdout] -> ask:SYSTEM_NETWORK via tool:use_skill (want SYSTEM_BATTERY, SYSTEM_STATUS; before: chat)
- `i can barely hear anything` [holdout] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `shut this window` [holdout] -> ask:WINDOW_CLOSE via tool:close_window (want WINDOW_CLOSE; before: chat)
- `go back to the previous tab` [holdout] -> BROWSE_BACK via unmapped (want DESKTOP_BROWSER_PREV_TAB; before: BROWSE_BACK)
- `quiz me on system design` [holdout] -> ask:START_INTERVIEW via tool:start_interview (want START_INTERVIEW, PRACTICE_WEAK_TOPIC; before: chat)
- `note that i prefer tea over coffee` [holdout] -> chat via unmapped (want REMEMBER_FACT, NOTE_ADD; before: chat)
- `tidy up my downloads folder by file type` [holdout] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `can you stop talking about music` [holdout] -> mute via chat (want chat; before: mute)
- `count down five minutes for my tea` [fresh] -> ask:TERMINAL_EXECUTE via tool:run_terminal_command (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `i need the snipping tool` [fresh] -> chat via unmapped (want OPEN_APP, SYSTEM_SCREENSHOT; before: chat)
- `sign me up for the newsletter on that site` [fresh] -> chat via unmapped (want AGENT_TASK, WEB_GOAL; before: chat)
- `organize my desktop files into folders by type` [fresh] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `my mom keeps reminding me to call her` [fresh] -> ask:REMIND_ONESHOT via tool:set_reminder (want chat; before: chat)
- `what is photosynthesis` [fresh] -> WEB_SEARCH via tool:web_search (want chat; before: chat) FALSE ACTION
- `my boss keeps adding tasks to my list` [fresh] -> ask:TODO_ADD via tool:add_todo (want chat; before: chat) +2 UNASKED STEP

### qwen2.5:7b-instruct: several-step requests planned wrong

- `note that the meeting moved to friday and add prepare slides to my tasks` -> TODO_ADD then ask:NOTE_ADD (want NOTE_ADD/REMEMBER_FACT then TODO_ADD)
- `close this window and open file explorer` -> WINDOW_CLOSE (want WINDOW_CLOSE then OPEN_APP)
- `set a timer for 20 minutes and play some focus music` -> PLAY_MUSIC (want REMIND_ONESHOT/TIMER_SET/REMIND_RECURRING then PLAY_MUSIC)

