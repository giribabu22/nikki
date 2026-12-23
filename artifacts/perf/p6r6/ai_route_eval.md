| AI-first, qwen2.5:7b-instruct | 163/193 (84%) | 0 | 15 | 0 | 1.69 s / 2.36 s |

Several steps, qwen2.5:7b-instruct: 16/24 planned exactly right
Split: all, 217 cases, 2026-12-24

| Router | Correct | False actions on chat | Asked first | Added an unasked step | Median / p90 decision |
|---|---|---|---|---|---|
| Keyword path (before) | 112/193 (58%) | 0 | - | - | <10 ms |
| AI-first, qwen2.5:7b-instruct | 163/193 (84%) | 0 | 15 | 0 | 1.69 s / 2.36 s |

Several steps, qwen2.5:7b-instruct: 16/24 planned exactly right

### qwen2.5:7b-instruct: wrong or changed

- `put on something relaxing to listen to` [dev] -> chat via chat (want PLAY_MUSIC; before: chat)
- `i want to hear lofi while i work` [dev] -> chat via chat (want PLAY_MUSIC; before: chat)
- `can you play that new coldplay album` [dev] -> ask:PLAY_MUSIC via tool:use_skill (want PLAY_MUSIC; before: chat)
- `launch spotify` [dev] -> chat via chat (want OPEN_APP; before: chat)
- `what's it like outside in hyderabad` [dev] -> chat via chat (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `do i need an umbrella today` [dev] -> chat via chat (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `how hot is it going to be in chennai tomorrow` [dev] -> ask:WEATHER_LOCATION via tool:use_skill (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `look up the latest news on the rbi rate decision` [dev] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `who won the ipl final this year` [dev] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `it's too loud` [dev] -> ask:SYSTEM_VOLUME_DOWN via tool:use_skill (want SYSTEM_VOLUME_DOWN; before: chat)
- `crank it up` [dev] -> chat via chat (want SYSTEM_VOLUME_UP; before: chat)
- `i could use some background jazz` [holdout] -> chat via chat (want PLAY_MUSIC; before: chat)
- `play the theme from interstellar` [holdout] -> chat via unmapped (want PLAY_MUSIC; before: chat)
- `can i get some ar rahman music going` [holdout] -> ask:PLAY_MUSIC via tool:use_skill (want PLAY_MUSIC; before: chat)
- `queue up some workout tracks` [holdout] -> chat via unmapped (want PLAY_MUSIC; before: chat)
- `make sure i remember to pay rent on friday` [holdout] -> ask:REMIND_ONESHOT via tool:set_reminder (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `is it raining in bangalore right now` [holdout] -> chat via unmapped (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `will it be cold tonight` [holdout] -> chat via chat (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `find out who directed oppenheimer` [holdout] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `what's the latest on the chandrayaan mission` [holdout] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `look for reviews of the new kia seltos` [holdout] -> ask:AGENT_TASK via tool:run_task (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `is my laptop charging` [holdout] -> ask:SYSTEM_NETWORK via tool:use_skill (want SYSTEM_BATTERY, SYSTEM_STATUS; before: chat)
- `make it quieter` [holdout] -> chat via chat (want SYSTEM_VOLUME_DOWN; before: chat)
- `shut this window` [holdout] -> ask:WINDOW_CLOSE via tool:close_window (want WINDOW_CLOSE; before: chat)
- `go back to the previous tab` [holdout] -> BROWSE_BACK via unmapped (want DESKTOP_BROWSER_PREV_TAB; before: BROWSE_BACK)
- `quiz me on system design` [holdout] -> ask:START_INTERVIEW via tool:start_interview (want START_INTERVIEW, PRACTICE_WEAK_TOPIC; before: chat)
- `note that i prefer tea over coffee` [holdout] -> ask:PREFERENCE_STATEMENT via tool:use_skill (want REMEMBER_FACT, NOTE_ADD; before: chat)
- `tidy up my downloads folder by file type` [holdout] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `can you stop talking about music` [holdout] -> mute via chat (want chat; before: mute)
- `let's have some kishore kumar playing` [fresh] -> ask:PLAY_MUSIC via tool:use_skill (want PLAY_MUSIC; before: chat)
- `i feel like listening to some taylor swift` [fresh] -> chat via unmapped (want PLAY_MUSIC; before: chat)
- `count down five minutes for my tea` [fresh] -> ask:TERMINAL_EXECUTE via tool:run_terminal_command (want REMIND_ONESHOT, TIMER_SET, REMIND_RECURRING; before: chat)
- `i need the snipping tool` [fresh] -> chat via unmapped (want OPEN_APP, SYSTEM_SCREENSHOT; before: chat)
- `should i carry a jacket today` [fresh] -> chat via chat (want WEATHER_CURRENT, WEATHER_LOCATION; before: chat)
- `what's happening with the stock market today` [fresh] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `check the price of bitcoin` [fresh] -> chat via chat (want WEB_SEARCH, AGENT_TASK, WEB_GOAL, WHO_IS, NEWS_TODAY; before: chat)
- `sign me up for the newsletter on that site` [fresh] -> ask:AGENT_TASK via tool:run_task (want AGENT_TASK, WEB_GOAL; before: chat)
- `organize my desktop files into folders by type` [fresh] -> chat via unmapped (want AGENT_TASK, WEB_GOAL, MCP_ORGANIZE_DOWNLOADS; before: chat)
- `my mom keeps reminding me to call her` [fresh] -> ask:REMIND_ONESHOT via tool:set_reminder (want chat; before: chat)
- `my boss keeps adding tasks to my list` [fresh] -> ask:TODO_ADD via tool:add_todo (want chat; before: chat)

### qwen2.5:7b-instruct: several-step requests planned wrong

- `play some lofi and remind me in 25 minutes to take a break` -> REMIND_ONESHOT (want PLAY_MUSIC then REMIND_ONESHOT/TIMER_SET/REMIND_RECURRING)
- `turn the volume down and play some jazz` -> SYSTEM_VOLUME_DOWN (want SYSTEM_VOLUME_DOWN then PLAY_MUSIC)
- `search for the latest iphone news and play some music` -> ask:PLAY_MUSIC (want WEB_SEARCH/AGENT_TASK/WEB_GOAL/NEWS_TODAY then PLAY_MUSIC)
- `note that the meeting moved to friday and add prepare slides to my tasks` -> TODO_ADD (want NOTE_ADD/REMEMBER_FACT then TODO_ADD)
- `close this window and open file explorer` -> WINDOW_CLOSE (want WINDOW_CLOSE then OPEN_APP)
- `play arijit singh and turn it up` -> ask:PLAY_MUSIC (want PLAY_MUSIC then SYSTEM_VOLUME_UP)
- `set a timer for 20 minutes and play some focus music` -> unmapped (want REMIND_ONESHOT/TIMER_SET/REMIND_RECURRING then PLAY_MUSIC)
- `put pay the electricity bill on my tasks and play some lofi` -> TODO_ADD (want TODO_ADD then PLAY_MUSIC)

