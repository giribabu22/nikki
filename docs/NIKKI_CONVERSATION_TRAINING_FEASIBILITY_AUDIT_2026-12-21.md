# Nikki Conversation Intelligence: Training Feasibility Audit

Date: 2026-12-21. Audit only: no code, model, config or data was changed, and nothing was committed.

Builds on `docs/NIKKI_LOCAL_AI_AUDIT_2026-12-16.md` (sections 9 to 11). Where that audit already measured something, this one cites it instead of measuring again.

---

## 0. Answer first

**Recommendation: a hybrid approach (option G). Do not fine-tune the Gemma chat model now.**

1. Most of the failures seen in real use are not "the model doesn't understand English". They come from three places:
   - misheard speech reaching the brain unchanged;
   - the chat-or-action decision;
   - missing dialogue state: what was just asked, what "it" refers to, whether this is a correction.

   Training the chat model fixes none of these well.
2. There is no training data yet. Under about 1,000 real unique user utterances exist, mixed with test phrases. No audio is kept, and the only clean labelled sets (290 routing cases) are the evaluation set, so they must not be trained on.
3. The chat brain is **Gemma 4 E2B on LiteRT-LM**. The route from a fine-tuned checkpoint back to `.litertlm` has not been proven on this machine. The Ollama/GGUF route has been proven elsewhere, but it applies to the router, not to the chat brain.
4. Recommended order:
   - build the benchmark and the unseen test set;
   - fix the speech path (n-best list plus context correction, then clarification);
   - add a small trained classifier for dialogue acts and for the chat-or-action decision;
   - then train a QLoRA router on a model of 3B parameters or less, to replace `qwen2.5:7b-instruct` and free about 2.5 GB of VRAM;
   - fine-tune the Gemma chat model last, and only if the benchmark shows a gap that prompts cannot close.

---

## 1. Current architecture assessment

### 1.1 Models actually in use (this machine, `.env` as of today)

| Role | Model | Runtime | Evidence |
|---|---|---|---|
| Chat brain (first choice) | **Gemma 4 E2B**, `.litertlm` (6.4 GB on disk), GPU | LiteRT-LM 0.19.2, own process on port 9379, OpenAI-style server | `NIKKI_LLM_BACKEND=local`, `NIKKI_LOCAL_LLM_MODEL=gemma4-e2b`; `nikki/ai/local_llm_server.py`, `nikki/ai/local_brain.py` |
| Chat fallback | `gemma3:4b`, Q4_K_M, 3.9B parameters, 131k max context. Capabilities: completion and vision, **no tools** | Ollama 127.0.0.1:11434, called as the "cloud" endpoint | `NIKKI_LLM_MODEL=gemma3:4b`; `ollama show gemma3:4b` |
| Small brain | `smollm2:360m-instruct-q8_0` | Ollama | `nikki/ai/smol_brain.py:28` |
| Request router (chat or action, tool choice) | **`qwen2.5:7b-instruct`**, Q4_K_M, 4.7 GB VRAM, 4,096 context | Ollama, kept loaded for 30 minutes | `NIKKI_ROUTER_MODEL`; `nikki/ai/request_router.py:18-22`; `ollama ps` today |
| Second check on a tool choice | the same router model, YES/NO | Ollama | `request_router.verify_choice`, `request_router.py:325` |
| Memory recall embeddings | all-MiniLM-L6-v2 (ONNX, about 90 MB) | onnxruntime | `semantic_memory.py:260-266`, `core/deps_check.py:102` |
| Speech-to-text | Google Web Speech through `SpeechRecognition` 3.10.4 (`recognize_google`), locale `en-IN`; faster-whisper is the offline option | HTTP | `NIKKI_STT_BACKEND=google`, `NIKKI_STT_LANGUAGE=en,te,hi`; `nikki/interaction/stt.py:251-263, 398-414` |

Also installed but not in the active path: `gemma4-e4b` (5.5 GB), `qwen2.5:3b`, `qwen2.5:14b-instruct` (9 GB), `mistral:7b-instruct`, `phi4-mini`, `llama3.2:3b`, `mxbai-embed-large`.

### 1.2 Loading and inference

- **LiteRT brain.** `local_brain.py` starts `local_llm_server.py` as a child process. That way a GPU crash cannot take the app down, and the model weights are not held in Nikki's own process.
  - Load time is about 4 s once kernels are cached, and 15 to 30 s on first run.
  - The server turns constrained decoding off. With it on, the first token took about 1.6 s; with it off, about 0.12 s (measured on the RTX 4060, per the module docstring).
  - The server fills in sampling defaults, honours `max_tokens`, and caps context at 8,192 tokens in the balanced profile (`local_llm_server.py:46`).
- **Endpoint order.** `nikki/ai/router.py:endpoints_for`:
  - chat: LiteRT Gemma, then SmolLM, then the other endpoints (Ollama gemma3:4b);
  - tools: the Ollama tools model first, never SmolLM.
- **Replies.** The chat reply is a JSON envelope (speech, emotion, body action). It is parsed by `llm._parse_structured_reply`. A streaming speech splitter (`llm._SpeechStream`) speaks complete sentences as they arrive.

### 1.3 How a spoken turn flows

```
mic -> SpeechRecognition (energy VAD) -> Google Web Speech, n-best list (up to 4) + confidence
    -> _pick_alternative: if confidence < 0.9, prefer the alternative that names the live topic
       or a word from the vocabulary list
    -> stt_filter (drops Whisper hallucinations; Google path: low-confidence flag)
    -> threads.py: is this the answer to a question Nikki just asked?
    -> request_router.decide (qwen2.5:7b, last 4 turns, tools from the intent registry + run_task + use_skill)
         -> tool: verify_choice (second YES/NO pass for play_music, interview, run_task, use_skill)
                   -> intent registry / planner (risk tiers: LOW allowed, MEDIUM confirmed, HIGH refused)
         -> CHAT: llm.build_context (memory, preferences, references, mood, desktop context)
                  -> Gemma 4 E2B stream -> TTS
    -> fast keyword paths stay in front for safety intents (STOP_EVERYTHING, AGENT_STOP, ...)
```

### 1.4 Conversation-understanding components

| Concern | Where | Type |
|---|---|---|
| Conversation history (last N turns, kept across restarts) | `ai/conversation.py`, `data/conversation.jsonl` | rules + storage |
| Open questions ("Weather where?") | `ai/threads.py` | rules |
| Topic tracking (feeds the STT hint) | `ai/topic.py`, `stt.set_context_hint` | rules |
| Follow-up references ("open the second one", "that") | `ai/references.py` (1,079 lines), `clarify()` | rules |
| Intent registry | `core/intents.py`, 263 intents; `automation/commands.py` (2,727 lines) | regex/keyword plus LLM router |
| Ability descriptions shown to the models | `ai/capabilities.py`, generated from `core/intent_examples.py` (284 phrases) | generated |
| Memory | semantic facts (22), episodic (144), habits (103 + 2,559 events), FTS5 and vector recall, `memory_reconcile.py` (conflicts), `preferences.py` | SQLite (`data/nikki.db`) |
| Reply quality | `dialogue_quality.py` (avoids repeating itself), `reply_guard.py` | rules |
| Emotion and distress | `llm.detect_distress`, `emotion_rules.py`, `emotion_engine.py` | rules |

### 1.5 Training and evaluation infrastructure that exists

- **Evaluation:**
  - `scripts/ai_route_eval.py`, which writes `docs/ROUTING_MEASUREMENTS.md`;
  - `scripts/router_eval.py`, `scripts/conversation_live_check.py`, `scripts/scenario_eval.py`;
  - `scripts/measure_memory.py`, `scripts/benchmark_memory_fts.py`;
  - `core/latency.py` (time per stage).
- **Test suites:**
  - `tests/test_every_intent.py` (every intent has a phrase that reaches it);
  - `test_conversation_eval.py` (32 tests), `test_natural_conversation.py` (30);
  - `test_follow_up_references.py` (50), `test_transcript_2026_12_18.py` (18, from a real transcript);
  - `test_request_router.py` (35), `test_stt_clarification.py` (9), `test_routing_eval.py`.
- **Training:** none. The packages needed to train are missing: there is no `peft`, `trl`, `bitsandbytes`, `unsloth` or `datasets`. Nikki's own venv (`.venv`, Python 3.11.15) has no `torch` or `transformers` either; it carries `litert-lm-api 0.19.0`, `onnxruntime 1.31.1`, `faster-whisper` and `SpeechRecognition`. (Corrected 2026-12-21: an earlier draft read the packages of a different venv that is first on PATH.) There is no CUDA toolkit (`nvcc`), which is fine for prebuilt wheels.
- **Not built yet:** B1.2 `scripts/brain_bench.py` and `docs/BRAIN_MEASUREMENTS.md` from the 2026-12-16 audit. As a result there are no measured numbers for Gemma 4 E2B versus E4B versus gemma3:4b in time to first token, tokens per second, VRAM or JSON validity.

---

## 2. Existing model capabilities (measured)

| Measure | Result | Source |
|---|---|---|
| Router, AI-first, qwen2.5:7b, 189 cases, 2 turns of history | **183/189 (97%), 0 false actions, 5 asked first**, median 0.67 s, p90 1.08 s | `docs/ROUTING_MEASUREMENTS.md` (2026-12-10) |
| Router, qwen2.5:3b | 156/189 (83%), **3 false actions** (`we should plan a trip sometime` → plan_today; `my laptop is so slow` → analyze_screen; `don't set any alarms tonight` → cancel) | same |
| Keyword path only | 109/189 (58%) | same |
| Router misses with 7B | indirect requests ("note that i prefer tea" → chat), feelings read as tasks ("i don't feel like working" → reminder), "stop talking about music" read as mute | same |
| Speech failures seen in real logs | `can we do normal chart` (said: "normal chat"), and Nikki replied about charts. Names: `Niki`, `Nicky`, `Nikhil` for "Nikki" | `data/conversation.jsonl`, `data/history/history.txt` |
| Context failure seen | "Nikki previously what we are talking about" / "we had a discussion previously about Allu Arjun". The user had to re-establish the topic | `data/conversation.jsonl` summary row |

**What the 7B router does well:** paraphrased actions, multi-step requests (up to 3 tool calls), and topic-aware tool arguments.

**Where it is weak:**
- negated requests and requests that only mention a topic;
- feelings that look like tasks;
- weather versus web search;
- interview versus run_task.

**gemma3:4b cannot be the router in Ollama:** it has no tool capability.

---

## 3. Training options compared

Scores are for Nikki on this hardware, not in general.

| | Approach | Benefits | Limitations | Complexity | Suitability now |
|---|---|---|---|---|---|
| **A** | Prompt and context optimisation | Zero training. Changes ship immediately and can be undone. The router prompt (`request_router.py:28-75`) and the persona prompt already carry most of the behaviour, and the misses above have prompt-level fixes (negation rule, "feeling ≠ task" examples, a weather example) | Every example costs context tokens and latency. With 4,096 context on the router, prompt growth is bounded. Small models follow long prompts poorly | Low | **High. Do first** |
| **B** | Dataset-driven intent and dialogue-act classifier | Fast (< 10 ms on CPU), measurable, cannot hallucinate tools. A natural gate before the LLM: *chat / action / follow-up / correction / answer-to-question / interruption / unclear-speech*. The embedding model (MiniLM ONNX) is already shipped | Needs 3k to 6k labelled utterances. Covers a fixed label set only; open tool arguments still need the LLM | Low to medium | **High** |
| **C** | Full supervised fine-tuning | Best possible fit to the data | 4B full fine-tuning needs about 60+ GB of GPU memory (weights + gradients + Adam states). **Not possible locally.** High risk of forgetting (Telugu/Hindi, general knowledge) with ~1k examples | High | **No** |
| **D** | LoRA (16-bit base) | Small adapters, can be undone, less forgetting than full fine-tuning | A 4B model at bf16 is about 8 GB of weights, more than the 8 GB card once the desktop takes its share. Works locally only for models of 1.5B or less; 3B is marginal | Medium | Only for ≤ 1.5B models |
| **E** | QLoRA (4-bit base) | Fits 3B to 4B on an 8 GB card with gradient checkpointing, sequence ≤ 1,024, batch 1 | All Nikki GPU models must be stopped while it trains. Quality is slightly below LoRA. The **export path** depends on the target runtime (§7) | Medium | **Yes, for the router**; later maybe for chat |
| **F** | Separate lightweight conversation-understanding model | Fixes the real failure class (dialogue state). Small, CPU, isolated, easy to evaluate. Can be a fine-tuned MiniLM or DeBERTa-small exported to ONNX | Another component to maintain. Needs the B dataset. Does not generate replies | Medium | **Yes**, as part of G |
| **G** | Hybrid: Gemma for replies + rules for safety + memory for facts + classifier for dialogue acts + (later) a trained small router | Each part does what it is measurably good at. Matches the current code shape (registry, router, references, threads already exist). Every part has its own metric | Needs a clear contract between parts and an end-to-end benchmark to catch conflicts between them | Medium | **Recommended** |

---

## 4. Dataset availability and estimated size

### 4.1 What exists

| Source | Size | Labels | Use |
|---|---|---|---|
| `tests/fixtures/ai_routing_cases.jsonl` | 217 (dev / holdout / fresh splits; 24 multi-step) | expected intents | **Evaluation only. Never train on it** |
| `tests/fixtures/routing_cases.jsonl` | 73 | expected route | Evaluation only |
| `core/intent_examples.py` | 284 phrases, 263 intents | intent | Training seed (one or two phrases per intent, which is thin) |
| `data/routing_review.tsv` | 167 real utterances | stage / intent | Training, after review |
| `data/journal/*.jsonl` (14 days) | 9,210 events, of which **307 user_said (279 unique)**, 400 nikki_said, 582 context, 112 feeling | turn type, app context | Real multi-turn source, the best for follow-up and context |
| `data/history/history.txt` | 4,360 lines, **about 1,000 unique**, polluted with test phrases ("ask nikki ...", "blah blah unknown") | none | Mine, after removing test phrases |
| `data/history/history_dated.jsonl` | 136 | none | Real, dated |
| `data/conversation.jsonl` | 41 turns | role | Real multi-turn |
| Test suites (§1.5) | about 250 scenario tests | asserted behaviour | Convert to evaluation items |
| `data/interviews.json` | 19 sessions | domain Q&A | Not conversation understanding |
| Audio recordings | **none kept** | – | No acoustic or correction pairs exist |
| STT n-best and confidence logs | **not kept**; the `stt` debug log records only counts | – | Must be captured going forward (opt-in) |

**Realistic total of real, unique, usable user utterances: about 600 to 1,000.** That is too few for supervised fine-tuning of a chat model. It is enough to seed generated data and to anchor an unseen evaluation set.

Indian English and Hinglish markers ("yaar", "bro", "bhai", "theek") appear in only about 20 of the unique history lines. That is real but sparse.

### 4.2 Datasets to create (targets)

"Real" means mined from the journal and history and then reviewed by hand. "Generated" means written by a larger model from templates, then filtered and spot-checked.

| # | Category | Train target | Real anchor | How to generate |
|---|---|---|---|---|
| 1 | Casual conversation | 600 | 150 | Persona-conditioned dialogues; label: chat |
| 2 | Context understanding | 400 dialogues | 60 | Two to six turn dialogues where the last turn only makes sense with history |
| 3 | Ambiguous sentences | 300 | 40 | One sentence with 2+ readings; label: *clarify* plus the readings |
| 4 | Incomplete sentences | 300 | 40 | Cut real utterances mid-phrase ("open the", "remind me to") |
| 5 | Speech recognition mistakes | 1,000 | from n-best capture | Phonetic swaps (chat/chart, Nikki/Nicky/Nikhil, Allu/Alu), dropped words, homophones; pair the noisy text with the intended text |
| 6 | Indian English accents | 400 | 40 | Hinglish code-mixing, Indian word order and fillers ("do one thing", "prepone", "only" as emphasis), Telugu/Hindi names |
| 7 | Follow-up questions | 400 dialogues | 50 | Built from `references.py` patterns: ordinals, pronouns, "the same", "what about X" |
| 8 | Topic switching | 300 dialogues | 30 | Splice two dialogues; label the switch turn |
| 9 | Emotional conversations | 400 | 40 | Feelings that look like tasks ("i don't feel like working"); distress handled by rules, not training |
| 10 | Interruptions | 200 | 20 | "stop", "wait", "no no", a barge-in mid-reply, half-finished commands |
| 11 | Unexpected behaviour | 300 | 30 | Insults, nonsense, testing Nikki, meta questions ("are you mad", "what can you do") |
| 12 | Long conversations | 50 dialogues of 20 to 40 turns | 10 | For evaluation mostly: context retention and memory recall |
| 13 | Intent confusion | 600 | 60 | Near-miss pairs: mentions vs requests, negations, weather vs search, note vs reminder vs todo |
| 14 | Conversation recovery | 300 dialogues | 20 | The user corrects Nikki ("no, I said chat"); the next turn must repair |
| 15 | Desktop action requests | 1,500 | 200 | 5 to 10 paraphrases per intent across 263 intents, plus multi-step requests |

**Rough totals:**
- **Classifier (B/F):** about 5,000 to 7,000 labelled utterances, about 1,800 of them in multi-turn form.
- **Router QLoRA (E):** 2,000 to 4,000 examples of (history, message) → tool calls or CHAT. The 2026-12-16 audit's gate still holds: at least 500 of them reviewed real examples before training.
- **Chat SFT, if ever:** 1,500 to 3,000 multi-turn dialogues in Nikki's voice. Do not start before the rest is done.

### 4.3 Preparation work

1. Strip test phrases from history (exact-match list plus the "ask nikki" prefix) and remove duplicates ignoring case and punctuation.
2. Remove personal data: owner name, contacts, project names, file paths. The journal includes app and project context.
3. Use one JSONL schema for everything: `{id, source: real|generated, category, history: [...], text, label, tools: [...], split, author_template}`.
4. Review by hand: every real item, and a 10% sample of each generated batch. Estimate about 15 to 25 hours of review for the first 5k items.
5. Generator. A cloud model is far better for generation, but it means sending templates (not real logs) out of the machine; the owner must decide. The local alternative is `qwen2.5:14b-instruct`, already installed, slow on 8 GB (partial offload) but usable overnight.

### 4.4 Splits that detect memorisation

- **Train:** generated data plus about 70% of reviewed real data.
- **Validation:** 10% to 15%, from the same distribution, for early stopping and model selection.
- **Unseen evaluation:**
  - the existing `ai_routing_cases` holdout and fresh splits;
  - all real conversations collected **after** the dataset freeze date;
  - a set written by hand by someone other than the generator, using templates never used in training.

  Split by *template and dialogue*, not by line, so paraphrases of one template never straddle the train/eval boundary.
- **Memorisation checks:**
  - an n-gram overlap report between train and evaluation (reject items above 0.8 similarity);
  - paraphrase-pair accuracy (the same intent in unseen wording must not drop more than 3 points versus seen wording);
  - a few canary strings in train, checked for at generation time.

---

## 5. Hardware feasibility

### 5.1 Measured today

| Item | Value |
|---|---|
| GPU | RTX 4060 Laptop, **8,188 MiB**, driver 617.71; 4,754 MiB in use with `qwen2.5:7b-instruct` loaded |
| CPU | Intel i7-13650HX (14 cores / 20 threads) |
| RAM | 31.7 GB |
| Disk C: free | **39.5 GB**. This is the tightest constraint for training (see §5.3) |
| Python | 3.11.15 in `.venv`; no torch (removed in the weight diet) |

### 5.2 What fits

These are planning estimates. Step 4 in §10 measures them before anything is committed to.

| Job | VRAM need | Fits? | Time estimate |
|---|---|---|---|
| Full fine-tuning, 4B | about 60 to 70 GB | **No** | – |
| LoRA bf16, 4B | about 10 to 12 GB | **No** | – |
| LoRA bf16, 1.5B (`qwen2.5:1.5b`) | about 5 to 6 GB | Yes, with Nikki's GPU models stopped | 3k examples × 3 epochs: about 1 to 2 h |
| QLoRA 4-bit, 3B (`qwen2.5:3b`), seq 1,024, batch 1, gradient checkpointing | about 4.5 to 6 GB | Yes, with Nikki's GPU models stopped | 3k × 3 epochs: about 2 to 4 h |
| QLoRA 4-bit, Gemma 4 E2B or Gemma 3 4B | about 5.5 to 7.5 GB | Marginal (Windows keeps VRAM for the desktop) | 3k × 3 epochs: about 3 to 6 h; first run may run out of memory |
| Classifier: MiniLM / DeBERTa-small fine-tune | under 2 GB, or CPU | Yes, even with Nikki running | Minutes (GPU), under 1 h (CPU) |
| Embeddings + logistic regression head | CPU only | Yes | Seconds |
| CPU-only LLM fine-tuning | – | Not practical (days per epoch for 3B) | – |

**Rented GPU alternative.** A 24 GB cloud GPU (L4, A10 or 4090 class) runs any of the above in under an hour, typically for a few dollars per run at today's hourly rates (verify current prices before relying on this). It removes the "stop Nikki to train" problem. It also means uploading the training set; templates and generated data are fine, but real logs are the owner's call.

### 5.3 Storage

| Item | Size |
|---|---|
| Separate training environment (WSL2 or own venv: torch, peft, trl, bitsandbytes, or Unsloth) | 6 to 10 GB |
| Base model in Hugging Face format (3B / 4B, bf16) | 6 to 9 GB |
| Merged checkpoint (bf16) | 6 to 9 GB |
| GGUF Q4_K_M or `.litertlm` export | 2 to 6.5 GB |
| Checkpoints during training (adapters only) | under 1 GB |
| **Total** | **about 20 to 35 GB**. Fits in the 39.5 GB free only barely |

Unused models already on disk could be removed: `qwen2.5:14b-instruct` 9 GB, `mistral:7b-instruct` 4.4 GB, `gemma4-e4b` 5.5 GB if unused. **That is the owner's decision; this audit removed nothing.**

### 5.4 Inference impact

- **Classifier:** under 10 ms on CPU, about 100 MB RAM. No VRAM.
- **Router replaced by a fine-tuned 3B model:** VRAM drops from 4.7 GB to about 2 to 2.3 GB. The 2026-12-16 audit found only about 450 MB spare with everything loaded, so this is the hardware win. Expected latency is the same or lower (0.5 to 0.6 s median, matching the 3B measurement).
- **A fine-tuned Gemma chat model** costs the same at run time as the base model, provided the export path holds (§7).

---

## 6. Speech recognition investigation

### 6.1 What Nikki uses

`SpeechRecognition.recognize_google` calls the **free Google Web Speech endpoint** with a built-in key. This is not Google Cloud Speech-to-Text. It has no documented quota or SLA, and it can be rate-limited or withdrawn.

It returns an n-best list with a confidence for the top result. Nikki already does three things with that list:
- requests `en-IN` when an Indian language is also listed (`stt.py:251-263`);
- keeps the top 4 alternatives;
- when confidence is below 0.9, picks the alternative that shares the most words with the live topic plus a fixed vocabulary list (`stt.py:379-395`).

There is a clarification path for low confidence (`test_stt_clarification.py`), and the router prompt tells the model that a word out of place next to the topic was probably misheard.

### 6.2 Does Google support contextual correction?

| Capability | Free Web Speech (current) | Google Cloud Speech-to-Text v2 (paid) |
|---|---|---|
| en-IN locale | Yes | Yes, plus Chirp models |
| N-best list + confidence | Yes | Yes, plus per-word confidence and timing |
| Phrase hints / boost (contextual vocabulary) | **No** | Yes (speech adaptation: phrase sets, boost values, custom classes such as app or contact names) |
| Per-request context (pass the live topic's words) | **No** | Yes (inline phrase set per request) |
| Train the acoustic model on your voice | No | Not generally; model adaptation is the supported lever (check current Chirp customisation status before planning on it) |
| Cost | Free, unofficial | Billed per minute of audio (check current pricing); needs a GCP project, key and billing |

**Conclusion.** With the current backend, **Nikki cannot change what Google hears; it can only choose among and correct what Google returns.** Real acoustic-level contextual biasing needs Cloud STT v2 speech adaptation. Whisper's `initial_prompt` (already wired, `stt.whisper_prompt()`) is the free local equivalent, but Whisper is the slower path on this machine.

### 6.3 Acoustic recognition versus downstream correction

| | Acoustic improvement | Downstream transcript correction |
|---|---|---|
| What changes | What the recogniser hears | The text after recognition |
| Levers | Cloud STT phrase sets and boost; Whisper prompt; mic gain and VAD tuning; a better mic | Choosing among the n-best list using context; correction by the LLM router with history; lexicon fixes (Nicky/Niki/Nikhil → Nikki); clarifying when confidence is low |
| Can Nikki do it today? | Only via Whisper prompt or a paid switch | **Yes.** Partly built |
| Example fixed | "chart" heard when "chat" was said, if "chat" were boosted | "can we do normal chart" → with history showing small talk, rank "normal chat" first, or ask "chat or chart?" |

### 6.4 Is a separate correction model worthwhile?

**Not now.** A seq2seq corrector needs pairs of (what was heard, what was meant), and none exist: no audio, no n-best logs, no corrections. Better order:

1. **Capture, opt-in:** n-best list, confidence, the chosen text, and the user's next turn. A correction ("no, I said ...") or a repeated request labels a mishearing for free. Keep audio only if the owner agrees.
2. **Rule and lexicon layer:** wake-word variants, app and contact names from the registry and memory, common Indian English mishearings. Build it from the captured data.
3. **Rank by context:** extend `_context_words` to include the last 2 turns and the current open thread's expected answers, not only the topic and the fixed vocabulary list.
4. **Let the router see the n-best list:** pass the top 2 or 3 alternatives to `request_router.decide` when confidence is below 0.9. The LLM already reasons about mishearings; it currently sees only one string.
5. **Clarify as a safety net:** when the top alternatives disagree on *action vs chat*, ask instead of acting.
6. Revisit a trained corrector only once 1,000+ labelled pairs exist.

**Indian English problems to target:**
- retroflex and dental consonant confusions;
- v/w and z/j swaps;
- vowel length;
- Telugu and Hindi names spelled in English (Allu Arjun, Arijit);
- code-mixed fillers ("yaar", "na", "only", "itself");
- word order ("you are coming?").

The `en-IN` locale handles most accent issues. Names and code-mixing are where errors remain, and context ranking plus a lexicon fixes those best.

---

## 7. Deployment compatibility

| Target | Training workflow | Export path | Risk |
|---|---|---|---|
| **Router on Ollama** (qwen2.5:3b / 1.5b) | HF base (`Qwen/Qwen2.5-3B-Instruct`) → QLoRA (peft/trl or Unsloth) → merge adapter into bf16 | llama.cpp `convert_hf_to_gguf.py` → `llama-quantize` Q4_K_M → Ollama `Modelfile` (`FROM ./model.gguf` plus the Qwen chat template, tools enabled) → `ollama create nikki-router` | **Low.** Well-trodden path. Nikki already picks the router by name (`NIKKI_ROUTER_MODEL`) |
| **Chat on Ollama** (gemma3:4b fallback) | HF `google/gemma-3-4b-it` → QLoRA → merge | GGUF as above. Vision projector must be kept or dropped deliberately | Medium. Gemma 3 has no tool calling in Ollama, which is fine for chat only |
| **Chat on LiteRT-LM** (Gemma 4 E2B, the current primary brain) | HF Gemma 4 E2B checkpoint → QLoRA → merge | Convert the merged checkpoint to `.litertlm` (LiteRT / ai-edge-torch conversion; `litert-lm-builder` is installed). **Not proven on this machine for a fine-tuned Gemma 4**; per-layer embeddings and the audio and vision parts make conversion the risky step | **High** until a spike converts and loads a merged checkpoint end to end |
| **Classifier** | sentence-transformers / HF fine-tune | ONNX export → onnxruntime, already a dependency | **Low** |

**Ollama cannot fine-tune.** It only runs GGUF models, optionally with a GGUF LoRA `ADAPTER` for supported architectures. All training happens outside it, in a separate environment. Nikki's own venv is deliberately light (no torch) and must not get training packages.

---

## 8. Estimated costs and time

| Step | Engineering | Compute | Cash |
|---|---|---|---|
| Benchmark + unseen set + capture hooks | 3 to 5 days | – | 0 |
| Prompt fixes + n-best to router + lexicon | 2 to 4 days | – | 0 |
| Dataset: 5k to 7k labelled (generation + review) | 5 to 8 days (15 to 25 h of that is review) | Overnight generation on local 14B, or about an hour via a cloud model | 0 locally; small if a cloud generator is approved |
| Dialogue-act classifier | 2 to 3 days | Minutes | 0 |
| Router QLoRA spike + training + export + evaluation | 4 to 6 days | 2 to 4 h per run locally, Nikki's GPU models stopped; under 1 h on a rented 24 GB GPU | 0 locally; a few dollars per rented run |
| Gemma chat SFT (optional, last) | 6 to 10 days, including the LiteRT export spike | 3 to 6 h per run, out-of-memory risk locally | as above |
| Cloud STT v2 with speech adaptation (optional) | 2 days | – | Billed per audio minute (check pricing); needs a GCP account |

---

## 9. Risks and limitations

| # | Risk | Mitigation |
|---|---|---|
| R1 | Training on the evaluation set (the 290 routing cases) inflates scores | Freeze evaluation files; hash check in the training pipeline; template-level splits |
| R2 | Synthetic data teaches generator style, not real speech | At least 30% real anchors in the evaluation set; score real and generated items separately |
| R3 | Chat SFT on ~1k examples causes forgetting (Telugu/Hindi replies, general knowledge, JSON envelope) | Do not do chat SFT first; low rank, few epochs; regression set for te/hi and envelope validity |
| R4 | LiteRT export of a fine-tuned Gemma 4 fails or degrades | Spike before investing; keep the base `.litertlm` as fallback |
| R5 | Training on the laptop requires stopping Nikki's GPU models; out-of-memory errors under Windows | Train in WSL2 or a separate venv with Nikki closed, or rent a GPU |
| R6 | 39.5 GB free disk | Free space first (owner's choice), or keep artefacts on another drive |
| R7 | Free Google Web Speech is unofficial (quota or removal) | Whisper fallback exists; Cloud STT v2 is the supported upgrade |
| R8 | Privacy: journal and history contain personal and project data | Remove personal data before any data leaves the machine; real logs stay local by default |
| R9 | A trained router makes new false actions | Keep `verify_choice` and the risk tiers; 0 false actions on chat is a hard gate |
| R10 | Components disagree (classifier vs router vs threads) | One decision order, documented; the end-to-end benchmark scores the whole pipeline, not parts |

---

## 10. Recommended architecture and implementation sequence

### 10.1 Target architecture (hybrid)

```
Google STT (n-best + confidence)  ──► Transcript layer: lexicon + context ranking (history, topic, open thread)
                                         │  low confidence and action/chat disagreement ─► clarify
                                         ▼
                          Dialogue-act classifier (ONNX, CPU, < 10 ms)
              {answer-to-question, follow-up, correction, interruption, chat, action, unclear}
                │ safety words ─► keyword fast path (unchanged)
                │ answer / follow-up ─► threads.py / references.py (rules, as today)
                │ action ─► router (qwen2.5:7b today → fine-tuned ≤3B later) + verify_choice + risk tiers
                │ chat   ─► Gemma 4 E2B with memory, preferences and context (prompt-tuned, not fine-tuned)
```

### 10.2 Sequence (each step gated by the benchmark)

1. **Benchmark first.** Extend `scripts/ai_route_eval.py` into a conversation benchmark (§11). Build the unseen set. Add opt-in capture of STT n-best, confidence and corrections. Run a baseline. *Gate: baseline numbers recorded.*
2. **Existing-model improvements.**
   - Router prompt fixes for the known misses.
   - Pass the n-best list to the router.
   - Lexicon and wider context ranking in `stt._pick_alternative`.
   - Clarify when the top alternatives disagree between action and chat.
   - Measure Gemma 4 E2B vs E4B vs gemma3:4b (the missing B1.2).

   *Gate: no regression; false actions stay at 0.*
3. **Datasets.** Build §4.2 with template-level splits. Review all real items. *Gate: at least 500 reviewed real examples, evaluation files frozen.*
4. **Dialogue-act classifier.** Train, export to ONNX, measure. Run it in shadow mode first (log only), then switch it on. *Gate: at least 95% on unseen; follow-up and correction recall at least 90%.*
5. **Training environment spike** (WSL2 or separate venv). QLoRA on about 100 examples, export to GGUF, load in Ollama. Measure peak VRAM. *Gate: one complete round trip.*
6. **Router QLoRA on qwen2.5:3b (or 1.5b).** *Gate: at least 95% on the holdout and fresh splits, **0 false actions**, VRAM ≤ 2.5 GB, p90 ≤ 1.1 s.* Then retire the 7B router.
7. **Optional: Gemma chat SFT.** Only if the benchmark shows relevance, tone or recovery gaps that prompts cannot close. Start with a LiteRT export spike.
8. **Optional: Cloud STT v2 with speech adaptation.** Only if the captured data shows acoustic errors that ranking among the n-best list cannot fix.

---

## 11. Evaluation benchmark design

One runner, one JSONL evaluation format, results written to `docs/` like `ROUTING_MEASUREMENTS.md`. It runs against the real pipeline, with the OS action layer stubbed as `test_every_intent.py` already does.

| Metric | Definition | Data | Target |
|---|---|---|---|
| Intent accuracy | Top tool or intent within the accepted set | Routing holdout/fresh + unseen set | ≥ 95% |
| False action rate | Any tool on an item labelled chat, negation or mention | Chat, emotional and intent-confusion items | **0** (hard gate) |
| Semantic ability selection | Correct `use_skill` or tool *and* key arguments | Desktop action items | ≥ 90% with arguments |
| Context retention | Correct use of a fact from turns 2 to 20 back | Long conversations (12) | ≥ 85% |
| Follow-up understanding | Pronoun, ordinal or ellipsis resolved to the right referent | Follow-up and context items | ≥ 90% |
| Topic-switch detection | Switch turn recognised; no stale topic in the reply | Topic-switch items | ≥ 85% |
| Recovery from misunderstanding | After a correction, the next action or reply is the corrected one | Recovery items | ≥ 90% |
| Conversation relevance | Reply on topic, in persona, no support-bot phrasing | Casual and emotional items | ≥ 4/5 from an LLM judge, with a human spot-check of 10% |
| Speech accuracy | WER on captured audio (if kept); otherwise the rate of corrected mishearings and intent accuracy on noisy text | STT-mistake items + captured n-best | Intent accuracy on noisy text within 5 points of clean |
| Clarification rate | Asked instead of acting when ambiguous (good) vs asked when clear (bad) | Ambiguous + clear items | ≥ 80% and ≤ 5% respectively |
| Response latency | Speech end → decision, and → first audio; median and p90 | All | Decision p90 ≤ 1.1 s, first audio p90 ≤ 2.0 s |
| Memory usage | Peak VRAM and process RAM during the run | All | VRAM headroom ≥ 1 GB |
| Memorisation | Seen vs unseen-paraphrase accuracy gap; n-gram overlap report | Paired sets | Gap ≤ 3 points |

Report real and generated items separately. Every run lists every miss with history, as `ROUTING_MEASUREMENTS.md` does today.

---

## 12. Final recommendation

| Option | Verdict |
|---|---|
| Existing model improvements only | Necessary first step, not sufficient. It leaves dialogue state and the VRAM pressure from the 7B router unsolved |
| Fine-tuned Gemma | **Not now.** No data, unproven LiteRT export, and the failures are not in reply generation |
| Separate specialised model | Yes, as the dialogue-act classifier, and later the small trained router |
| **Hybrid** | **Recommended:** prompts and context first, then the classifier, then the router QLoRA, with Gemma fine-tuning held back until the benchmark asks for it |

### Owner decisions needed before any of it starts

1. May generated (non-real) training templates be sent to a cloud model, or local generation only?
2. May Nikki keep opt-in STT n-best lists and corrections, and optionally audio?
3. Which unused models (if any) may be removed to free disk?
4. Is a rented GPU acceptable for training runs, or local only?
5. Is Google Cloud STT v2 (paid) on the table, or does the free endpoint stay?
