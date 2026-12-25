# Nikki Universal Adaptive Computer Execution

## Architecture audit

The standalone proof of concept is a package at `poc/windows_cua/`. Its direct and local planners generate bounded lists. Its Session checks target identity and one-shot consent. Its optional vision client validates coordinates but a model listing alone cannot establish image support. Keep this useful test client separate. The workspace also has an untracked experimental computer_use_agent.py with its own loop. Neither is the production integration point.

* `agent/task_runner.py` already owns task lifetime, initial plans, replanning, cancellation, limits, checkpoints, takeover and model selection. Generic plans can advance on tool success and finish with an uncertain verdict. A drawing needs stricter evidence.
* `agent/gateway.py` owns tool lookup, permissions, policy, preflight, broker decisions, reinspection, receipts and verification. `results.py` guards repeated delivery. Preserve that boundary even for deterministic actions.
* WindowsAdapter delegates to ComputerDriver. WindowsDriver uses apps.app_snapshot and DesktopScene with timestamps, native rectangles, monitor scale, process, UIA, window JPEG, fallback OCR and optional detections. An app hotkey or a visible UI change alone cannot verify a drawing. Linux and macOS drivers explicitly refuse input.
* `ai/local_brain.py` manages the local server. `ollama_manager.py` inventories and selects chat/tool models. `llm.py` can route vision through configured endpoints. Keep the slice local and opt in to a specific installed Ollama vision model only. At audit time Ollama reported vision and a projector for gemma3:4b (3.4 GB installed). Disk size does not predict peak RAM.

## Technology comparison and selection

Effort estimates refer to integrating with Nikki. Resource figures describe examples or estimates, not guaranteed minimums. Check model, guest OS and application terms separately from repository licenses.

| Source and kind | Scope and purpose | Local operation and resources | License and fit |
| --- | --- | --- | --- |
| [UFO² paper](https://arxiv.org/abs/2504.14603) and [UFO³ framework](https://github.com/microsoft/UFO) | Windows host/app agents and hybrid API/UI execution, extended to multiple devices | Local controller, model service or sufficient inference hardware per backend | MIT. High effort to adopt. Borrow hierarchical dispatch and recovery |
| [UI-TARS paper](https://arxiv.org/abs/2501.12326) and [1.5-7B checkpoint](https://huggingface.co/ByteDance-Seed/UI-TARS-1.5-7B) | Screenshot reasoning and grounding across desktop, browser and mobile images | Local inference possible. Roughly 14 GB for 7B two-byte weights alone plus image/context/runtime memory. Prefer GPU | Apache-2.0 checkpoint. Medium/high effort, evaluate predictions offline first |
| [OmniParser v2](https://huggingface.co/microsoft/OmniParser-v2.0) | OS-independent icon detection and caption models | Local PyTorch, GPU preferred. Card benchmarks A100 and 4090 | Original detector AGPL-3.0, v3 detector and caption weights MIT. Medium effort. Evaluate on custom controls before adding weights |
| [Windows UI Automation](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-uiautomationoverview) | Native control tree, patterns and hit testing | Local Windows CPU, interactive session | Windows SDK/OS terms. Low effort, already integrated |
| [AT-SPI](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/) | Linux desktop accessibility objects and actions | Local CPU, accessible session bus. Screen capture and input permissions depend on compositor | libatspi LGPL-2.1-or-later. Medium/high effort for a separate driver |
| [AXUIElement](https://developer.apple.com/documentation/applicationservices/axuielement) | macOS native accessibility attributes and actions | Local CPU with accessibility trust, separate screen capture consent | Apple SDK/OS terms. Medium/high effort, future driver |
| [Cua](https://github.com/trycua/cua) | Cross-OS control and isolation framework | Native driver locally, extra RAM and virtualization for guests | MIT repo. Medium effort, keep optional POC for comparison |
| [OSWorld](https://github.com/xlang-ai/OSWorld) | Desktop benchmark across Ubuntu, Windows and macOS tasks | Local supported VM providers need disk, virtualization and guest RAM | Apache-2.0 code. High effort. Reuse independent artifact scoring concept |
| [Windows Agent Arena](https://github.com/microsoft/WindowsAgentArena) | Windows VM benchmark with environment resets | Local Docker/virtualization or Azure, example agent uses model APIs, optional GPU | MIT code. High effort. Use isolated Windows tasks later |
| [Mind2Web](https://github.com/OSU-NLP-Group/Mind2Web) | Browser dataset and benchmark for element selection | OS independent, local CPU for data processing, model-dependent inference | Data CC BY 4.0, code MIT. Medium effort for later DOM ranking |
| [AndroidWorld](https://github.com/google-research/android_world) | Android emulator benchmark with programmatic checks | Local emulator, hardware acceleration and guest RAM | Apache-2.0 code. High effort, borrow reset and scoring patterns |
| [WindowsWorld](https://github.com/HITsz-TMG/WindowsWorld) | Windows professional cross-app checkpoint benchmark | Local Windows VM and installed apps, inference separate | OSWorld-derived portions Apache-2.0. Verify remaining artifact terms before reuse. High effort, later multi-app evaluation |

## Proposed slice and module boundaries

1. Opt in via `TaskRunner.start(goal, task_type="nuace")`. Keep the normal planner and other task types unchanged. Refuse unsupported clauses in this mode. Use the existing runner loop, one gateway request per decision, and existing PlanStep checkpoints. Never resume uncertain input from a serialized action list.
2. `agent/nuace.py` holds platform-independent goal, dependencies, estimates, allowed phase transitions, verification/recovery and trace data. Separate planning from the ability to deliver input. TaskStatus remains the durable public lifecycle.
3. `agent/skills/paint.py` translates constrained English to drawing requirements. Bind a new untitled Paint window, identify a blank drawing area, select missing strokes from current pixel evidence, handle only recognized interruptions, use Save As and inspect the decoded PNG. A filename must be new and in an allowed location. Refuse overwrite dialogs. Recheck the target after approval. Wait for delayed evidence without replaying input.
4. `agent/drivers/windows.py` and Windows UIA provide native facts. Prefer structured controls. Convert screenshot coordinates through native window bounds and monitor scaling only for freehand drawing. Optional vision supplies untrusted hints, never tool arguments, consent or proof.
5. `scripts/nuace.py` provides preview and interactive evaluation. No model installation, training or new runtime framework.

## Test and evaluation strategy

Run mocked runner and driver tests with real policy, one-shot broker, receipts and temporary files. Cover delayed launch, welcome UI, changing layout, uncertain input, wrong process, refusal, cancellation, unsupported platforms and corrupt or unrelated images. In a separate live run use a disposable Windows desktop with English Paint closed, a blank white canvas, a dark brush and no sensitive content. Verify the actual output independently. Do not pool live, replay and mock results.

Compare verified tasks per attempt, verified steps per dispatch, resolved recoveries per recovery episode, elapsed wall time, process CPU seconds and sampled RSS, observation and model time. Label unnecessary actions and incorrect clicks against fixture ground truth or human review. Unknown counts stay unknown. Later benchmark cases include a conditional folder creation after a verified Paint save, transferring the path into Notepad, and refusing a substituted destination. Gate these on a successful live Paint run.

Trace exports are opt-in. Keep successful and unsuccessful runs separate. Retain structural UI evidence and verification decisions only. Omit raw tasks, filenames, titles, typed text, screenshot bytes, OCR and model prose. Never feed traces to training automatically. Nikki's existing local task history and approvals have their own retention policy.

## Running the Paint slice

### Voice commands

Speak a complete drawing request with Paint named in the same sentence. The normal voice intent handler recognizes the request before generic app launch or model routing. The deterministic drawing skill can run without a tool-calling language model. Window control, screen inspection, approval and file permissions still apply.

| Say | Expected behaviour |
| --- | --- |
| “Nikki, draw a red circle in Paint” | Select Oval and the red swatch, verify the outline and leave it open |
| “Open Paint and draw a green rectangle” | Select Rectangle and Green, then drag a wide box |
| “Use the pencil in Paint to draw a house” | Verify Pencil is selected and check each line before drawing the next |
| “Draw a triangle with the brush in Paint” | Use the current brush for three strokes |
| “Open Paint and draw a square and save it as sample dot png” | Check the square and request approval to save a new Desktop PNG |

The supported shapes are line, triangle, rectangle, square, circle, oval and house. Explicit colours are black, red, green and blue. The blue request uses the Blue swatch when present or Indigo on the tested English Paint palette. A curve requires the Oval tool. Missing controls, unsupported requests and failed selection checks stop the drawing. The tool and primary colour are read back via accessibility. The image check requires matching pixels along the expected geometry.

Drawing without saving can use a single existing untitled window with an empty white region. A new drawing with a save request requires Paint to be closed at the start. The existing save-only instruction is separate. Speak the full command together. A long pause can cause streaming speech recognition to dispatch the first clause early.

### CLI

From the repository root, preview the structured goal and action estimates without capturing the desktop or sending input.

```powershell
.\.venv\Scripts\python.exe -m scripts.nuace "Open Paint, draw a line and save as sample.png"
```

When saving, use a new PNG basename on Desktop, with letters, numbers, hyphens or underscores. The default is `nikki-<shape>.png`. Keep other tasks on the standard planner. This mode rejects additional clauses, unavailable UIA, unresolved targets and interrupted task resumes. It requires English Paint and a clean white drawing area. For drawings without an explicit colour use a dark foreground. The verified geometry is approximate and cannot establish artistic quality.

For a separate save-only task, use `Save the existing line in Paint as sample.png`. This requires exactly one untitled Paint window. It checks the expected geometry in the original layout again before offering Save As. It cannot launch Paint, redraw missing strokes or recover a closed document.

For live evaluation add `--live`. Each action requires a separate native Windows confirmation. Check the destination and the foreground window. An expired request, refusal or unverified effect stops execution. Previously delivered input stays in Paint. The runner will never confirm a file replacement. A changed target before dispatch may result in a fresh approval request. A delayed effect after dispatch gets more observations only.

Optionally pass `--vision gemma3:4b` to classify a Paint window image through local Ollama. The client in `agent/nuace_vision.py` checks model metadata again before image submission. A dialog label prompts another observation. This mode uses no cloud endpoint. A local model can still mistake a blank surface for a dialog. Keep sensitive content off the desktop.

Use `--trace-dir out/nuace` to write a structural JSON record per live run. It includes phase transitions, goal category, subgoal dependencies, UI structure, expected and actual evidence, delivery flags, recovery and verification. A null screenshot reference means pixels were discarded. The success field is a per-task indicator. Aggregate it over a cohort with the same scenario and environment. The step denominator excludes undelivered proposals. CPU and RSS describe the Python process, excluding Paint and the model server. Observation duration includes UIA and capture work. For click accuracy and unnecessary actions, use external labels.

## Evaluation cases

| Goal or fault | Independent check | Coverage |
| --- | --- | --- |
| Draw line, triangle or house | Reopen the PNG, normalize ink bounds, check each segment and reject unrelated marks | Mock driver and real file I/O |
| Paint opens slowly with a welcome panel | One launch, dismiss only the unique known control, then inspect again | Mock |
| Move Paint during approval | No input at the old location, fresh approval and one stroke | Mock |
| Change the process, edit the destination or create the file during approval | No Save action after substitution | Mock |
| Freeze the canvas or return old frames | Bounded observation, no duplicate stroke | Mock |
| Save a drawing and, only on verified success, create My Artwork and paste its path in Notepad | Read back the image and folder, compare document text, require no downstream effects after a failed save | Future multi-application fixture, outside this slice |

The live pilot predated the voice and tool-selection changes. It verified Paint launch and one line. The Save As approval ended at 30 seconds and the broker recorded rejection. The CLI now uses the broker expiry and distinguishes timeout from refusal. A save-only attempt found the original window closed and sent no input. A second authorized new drawing succeeded through stroke verification. Its F12 request expired after 120 seconds. Neither live drawing reached file creation. The subsequent toolbar inspection read real UIA labels and states. The voice tests used transcripts and a simulated desktop. No external benchmark score is implied.

| Cohort | Verified tasks | Verified actions | Recovery | Other measurements |
| --- | --- | --- | --- | --- |
| Three simulated happy paths with delayed startup and welcome panel | 3 of 3 | 28 of 28 | 3 of 3 delays resolved | 0 excess actions and 0 incorrect clicks against the fixture |
| First Windows drawing | 0 of 1 | 2 of 2 dispatched | No recovery needed | 69.1 s elapsed including prompts, 3.38 s observing, 2.16 CPU seconds, 152 MiB final RSS. No model call |
| Save-only attempt | 0 of 1 | No actions dispatched | Original window absent | 0.16 s elapsed. No model call |
| Second Windows drawing | 0 of 1 | 2 of 2 dispatched | No recovery needed | 133.36 s elapsed including prompts, 3.42 s observing, 2.13 CPU seconds, 152 MiB final RSS. No model call |

The separate Ollama check rejected qwen2.5:3b before sending image bytes. Gemma 3 4B accepted a synthetic white image but labeled it as a dialog. That single request took about 10.3 seconds including capability checks. It demonstrates input support only.
