# Browser agent: what a task costs (T20)

Measured on 2026-12-03 with [scripts/measure_agent.py](../scripts/measure_agent.py) on the development laptop: Intel i7-13650HX (14 cores, 20 threads), 32 GB RAM, RTX 4060 Laptop GPU, Windows 11. These numbers decide D3 in [NIKKI_BROWSER_AGENT_PLAN.md](NIKKI_BROWSER_AGENT_PLAN.md).

Rerun or extend them with:

```text
python scripts/measure_agent.py snapshot --seconds 10                 # Nikki already running
python scripts/measure_agent.py run --site fixture --model scripted   # browser side only
python scripts/measure_agent.py run --site web --model scripted       # real MCP server + Edge
python scripts/measure_agent.py run --site fixture --model live --backend local
python scripts/measure_agent.py run --site fixture --model live --backend cloud   # sends the fixture page to the cloud model
```

Add `--out docs/AGENT_MEASUREMENTS.md` to append the report to this file.

## Summary

| | RAM at peak | Time |
| --- | ---: | --- |
| Agent browser, real stack (agent_browser server + headless Edge, 2 public pages) | ~620 MB (Edge 490 MB in 8 processes, server 126 MB) | first navigation ~10 s cold, then 0.1–0.8 s per step |
| Agent browser, fixture (headless Chromium, 4 processes) | ~190 MB | first navigation ~9 s cold, then 0.3–0.9 s per step |
| On-device planner, gemma4-e4b on GPU | ~1.09 GB for local_llm_server | 1.6–1.7 s mean per LLM call, 3.3 s max; model load 13–14 s |
| On-device planner, gemma4-e2b on GPU | ~0.9 GB for local_llm_server | 0.9–1.0 s mean per LLM call, 2.7 s max; model load 10–13 s |

Prompts stay small: 1,370–1,480 characters on average (about 350 tokens, plus the tool schemas), 1,650 at most. That is well inside the on-device context, so the 4,800-character snapshot cap leaves room.

On the 4-action checkout fixture (open, fill the name, choose a country, place the order behind an approval):

| Planner | Runs | Completed and VERIFIED | LLM calls per task |
| --- | ---: | ---: | --- |
| gemma4-e4b, after the prompt fix below | 4 | 4 | 5 every time |
| gemma4-e2b, after the prompt fix below | 4 | 1 | 8 (ran out of steps in 3 runs) |
| both models, before the prompt fix | 1 each | 0 | stopped by the repeat guard |
| cloud model | not measured | | |

The cloud model was not measured: `.env` uses the cloud backend, and a live run sends the page and goal to the provider on the user's key. Run the last command above to add it.

## What the measurement changed

Before the fix, both on-device models typed into the name field, then typed into it again on the next step, until the repeat guard stopped the task. The prompt already showed `e1 textbox "Full name" [filled]` and the step summary "Filled 'Full name'". The models kept going back to the first instruction in the goal. Two changes in [task_runner.py](../nikki/agent/task_runner.py) fixed e4b completely:

- The step list is headed "Steps already done (don't repeat them; go on to the next part of the goal)".
- The model sees the text it typed (`fill(ref=e1, text="Sam")`), truncated to 40 characters. The text came from the model, so nothing new reaches it. The task history, store and Hub still show only `<3 chars>`.

e2b now fills the form and reaches the approval. It then types a made-up value into the Email field, the order does not go through (the verifier marks it UNCERTAIN rather than done), and it loops until the 8-step budget runs out. The verifier and the budget did their jobs: nothing was reported as done that wasn't.

## Decision on D3

- **Keep 8 steps on-device.** e4b used 5 calls for a 4-action task, so the budget did not limit it. A larger budget would only let e2b loop longer.
- **On-device, the agent needs gemma4-e4b.** With e2b it fails most multi-step forms. When `NIKKI_LLM_BACKEND=local` and the model is e2b, Nikki now says so once per session when a form task starts (research tasks are a fixed skill and aren't affected).
- **Keep 30 steps for a cloud model,** unmeasured until someone runs the cloud command above.
- **Memory:** the first agent task adds about 0.6 GB for the browser on top of Nikki, and the on-device brain is already 0.9–1.1 GB. Both are acceptable on this machine. The runner now closes the agent's browser 10 minutes after a task (`NIKKI_AGENT_IDLE_CLOSE_MIN`, 0 keeps it open), which gives back the browser's ~0.5 GB. If the page changed in the meantime, someone is using it and the timer starts over. The agent_browser server (~0.13 GB) stays running.

## Live web runs (smoke steps 17 and 18, headless)

Run on 2026-12-03 through the real agent_browser server and headless Edge, with gemma4-e4b on-device, so nothing went to the cloud model.

- **Research ("research the best budget wireless headphones").** DuckDuckGo's HTML search shows automated browsers a "prove you're human" challenge, so the first run reported "no results". Search now recognizes the challenge and hands the window to the user ("solve it, then tell me to carry on"); after the user says carry on, the research skill retries the search once. A headless run can't be handed over, so it stops there. In the real app the window is visible and you can solve the challenge. Nikki doesn't try to get past these checks herself.
- **Form with the approval refused (httpbin.org/forms/post).** E4B opened the page, typed the name, then asked before "Submit order"; the answer was no and nothing was sent. Before this run, a refused send left the model to "find another way", and it used up the remaining steps refilling fields. Refusing a consequential action now ends the task: "You said no, so I stopped there." 4 LLM calls, 1.5 s mean, 15 s in all; local_llm_server 1.06 GB, headless Edge 0.43 GB, server 0.12 GB at peak.
- **A weakness the checks don't catch.** E4B typed "medium" into the second text box instead of choosing the Medium size option. The fill verified (the box shows what was typed), so a step can be verified and still be the wrong field. The approval card is where you'd see it before anything is sent.

## Notes on the method

- RSS is summed per process group at each 0.5 s sample. "Peak" is the highest sum and "Mean CPU" is the average over the run, in percent of one core (so 200 means two cores).
- Groups come from process command lines and the parent chain: `nikki`, `local_llm_server`, each `mcp: <server>`, `agent browser` (Edge or Chromium under the agent server, under this script, or using the `.browser_profile-agent` profile), `nikki browser (music, meet)` and `playwright driver`.
- In fixture runs the browser driver runs inside the script, so "this script" (80–90 MB, about 40–60% of a core) stands in for the runner's side in Nikki.
- The first navigation in a fresh profile costs 8–10 s in every run; later steps do not. A real Nikki session pays it once, when the agent browser opens.
- Approvals are accepted by the script at once, so approval wait time is not included.

## Raw runs

### Real stack, scripted, 2026-12-03 15:32

- Site: the web through the agent_browser MCP server, headless, throwaway profile
- Goal: Open example.com, then the IANA page about example domains, and tell me what it says.
- Result: completed, verdict verified, 4 of 8 steps, 0 approvals, 11.4 s

| Process group | Processes | Peak RSS (MB) | Mean CPU (% of a core) | Peak CPU |
| --- | ---: | ---: | ---: | ---: |
| agent browser | 8 | 490 | 58 | 212 |
| mcp: agent_browser_server | 4 | 126 | 32 | 67 |
| this script | 1 | 73 | 53 | 100 |
| playwright driver | 1 | 66 | 5 | 11 |

| Step | Tool | Class | Verdict | Seconds |
| ---: | --- | --- | --- | ---: |
| 1 | `open(url=https://example.com)` | navigate | verified | 10.5 |
| 2 | `open(url=https://www.iana.org/help/example-domains)` | navigate | verified | 0.8 |
| 3 | `read()` | read | verified | 0.1 |

### Fixture, scripted, 2026-12-03 15:31

- Result: completed, verdict verified, 5 of 8 steps, 1 approval, 10.3 s

| Process group | Processes | Peak RSS (MB) | Mean CPU (% of a core) | Peak CPU |
| --- | ---: | ---: | ---: | ---: |
| agent browser | 4 | 192 | 16 | 21 |
| this script | 1 | 81 | 62 | 88 |
| playwright driver | 1 | 55 | 15 | 26 |

| Step | Tool | Class | Verdict | Seconds |
| ---: | --- | --- | --- | ---: |
| 1 | `open(url=https://shop.example.test/checkout.html)` | navigate | verified | 8.7 |
| 2 | `fill(ref=e1, text=<4 chars>)` | input | verified | 0.4 |
| 3 | `select(ref=e3, option=Japan)` | input | verified | 0.4 |
| 4 | `click(ref=e7)` | consequential | verified | 0.9 |

### Fixture, gemma4-e4b on GPU (one of four identical runs)

- Result: completed, verdict verified, 5 of 8 steps, 1 approval, 15.8 s
- LLM: 5 calls; latency mean 1.7 s, max 3.1 s; prompt mean 1,370 chars (~342 tokens), max 1,621

| Process group | Processes | Peak RSS (MB) | Mean CPU (% of a core) | Peak CPU |
| --- | ---: | ---: | ---: | ---: |
| local_llm_server | 6 | 1086 | 37 | 85 |
| agent browser | 4 | 191 | 5 | 27 |

| Step | Tool | Class | Verdict | Seconds |
| ---: | --- | --- | --- | ---: |
| 1 | `open(url=https://shop.example.test/checkout.html)` | navigate | verified | 9.0 |
| 2 | `fill(ref=e1, text=<3 chars>)` | input | verified | 1.9 |
| 3 | `select(option=Japan, ref=e3)` | input | verified | 1.5 |
| 4 | `click(ref=e7)` | consequential | verified | 1.9 |

### Fixture, gemma4-e2b on GPU (a typical failed run)

- Result: failed, ran out of steps (8), 1 approval, 16.5 s
- LLM: 8 calls; latency mean 0.9 s, max 2.6 s; prompt mean 1,474 chars (~369 tokens)

| Step | Tool | Class | Verdict | Seconds |
| ---: | --- | --- | --- | ---: |
| 1 | `open(url=https://shop.example.test/checkout.html)` | navigate | verified | 8.8 |
| 2 | `fill(ref=e1, text=<3 chars>)` | input | verified | 1.2 |
| 3 | `select(option=Japan, ref=e3)` | input | verified | 1.0 |
| 4 | `fill(ref=e2, text=<3 chars>)` | input | verified | 1.0 |
| 5 | `click(ref=e7)` | consequential | uncertain | 1.5 |
| 6 | `fill(ref=e1, text=<3 chars>)` | input | verified | 1.0 |
| 7 | `select(option=Japan, ref=e3)` | input | verified | 0.9 |
| 8 | `fill(ref=e1, text=<3 chars>)` | input | verified | 1.0 |

## CPU-only Ollama runs (8 GB target, A0/A1)

Measured on 2026-12-06 with `scripts/measure_agent.py run --site fixture --model live --backend local --cpu-only --tools-model <tag>` (after the text-tool-call and intention-guard fixes in `76bc3d3`, with `NIKKI_LOW_MEMORY=true` and the lean prompt budget).

| Tools model | Latency (mean / max) | Prompt (mean) | Ollama peak RSS | Sum of peaks | Outcome (4-action checkout fixture) |
| --- | ---: | ---: | ---: | ---: | --- |
| `qwen2.5:1.5b` | 13.3 s / 16.2 s | 1,972 chars (~493 tok) | 1,417 MB | 2,441 MB | Failed honestly (3/8 steps): opened page, then kept describing what it would do |
| `phi4-mini` | 18.9 s / 53.5 s | 2,088 chars (~522 tok) | 4,444 MB | 5,501 MB | Failed honestly (6/8 steps): ran `search`, `open`, `fill`, `select`, then described what it would do |
| `qwen2.5:3b` | 7.6 s / 25.4 s | 1,814 chars (~453 tok) | 5,393 MB | 6,426 MB | Failed (8/8 steps): ran out of steps repeating `search` and `open()` |
| `llama3.2:3b` | 11.1 s / 28.4 s | 2,073 chars (~518 tok) | 5,154 MB | 6,189 MB | Failed (5/8 steps): stopped by repeat guard on `fill(ref=e2)` |

Notes:
- **Prompt size:** lean step prompts are ~453–522 tokens (1,814–2,088 chars), down from ~1,100 tokens.
- **8 GB memory budget:** `qwen2.5:1.5b` (~1.42 GB Ollama peak, ~2.44 GB total across processes) is the only tested tools model that fits 8 GB comfortably alongside the browser and app. `phi4-mini`, `qwen2.5:3b`, and `llama3.2:3b` peak at 4.4–5.4 GB in Ollama alone (5.5–6.4 GB total across processes). Note that Ollama stayed running across sequential `measure_agent.py` invocations (`ollama (models)` process count rose from 6 to 8 after the first run), which can keep prior models resident if not restarted.
- **Multi-step reliability:** On CPU, none of the tested 1.5B–3.8B models completed the 4-action checkout fixture reliably. With the `76bc3d3` guards, `qwen2.5:1.5b` and `phi4-mini` now fail honestly instead of reporting false `completed, verified` results, and `phi4-mini`'s `browser_search(query=...)` kwarg call executes as a real step.

