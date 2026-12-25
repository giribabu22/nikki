# Phase 4B.2 — Step 4.2 Classifier and Router Evaluation

Date: 2026-12-23
Dataset: v8 (canonical). 305 train rows; 206 eval rows, of which **146 are unreviewed** (`eval_review_complete: false`)
Models: `dc-v1-en` (trained on v5, `utterance` embedding mode) and `dc-v7-en-r1` (trained on v7, `context_tail` embedding mode). Both have `deployment_status: shadow_candidate_only`.
Preconditions: Step 4.1.1 APPROVED, Step 4.1.2 APPROVED. Neither report has an open critical or high issue.

## 1. Recommendation

| Subject | Recommendation | Why |
|---|---|---|
| `dc-v1-en` for execution | **REJECT** | Gets 4 of 48 reviewed action rows right (action recall 0.083). Macro-F1 on reviewed rows is 0.215. It abstains on 75% of reviewed rows. It fails 3 of the 4 quality gates |
| `dc-v7-en-r1` for execution | **REJECT** | Gets 8 of 48 reviewed action rows right (0.167). Macro-F1 on reviewed rows is 0.347. It made 1 false action (unreviewed row). It fails all 4 quality gates |
| `dc-v7-en-r1` as the shadow artifact | **REVISE** | The shadow runtime ignores the bundle's `embed_mode`. On v7 that changes the probabilities on 47 of the 47 rows that have context, and the label on 16 (M2, section 6). Its shadow telemetry would not describe the model that was evaluated. Fix M2 before pointing `NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT` at it |
| `dc-v1-en` as the shadow default | Keep as is | Shadow and training paths agree on all 206 rows. Shadow stays `off` by default |
| Request router (deterministic layer) | **APPROVE** on safety invariants, with 2 findings for owner decision (section 7.4) | 2,472 turns, 0 errors. No keyword action after a chat verdict (0), no non-LOW action after a router failure (0), no HIGH-risk action (0), no permission bypass (0) |
| Dataset v8 | **REVISE** before any model claim | 146 of 206 eval rows are unreviewed, all 54 fresh_unseen rows among them. Reviewed rows contain no `no_action_or_cancel` gold and only 2 clarify rows |

No classifier was enabled for execution. No setting, label, review decision, dataset row or frozen fixture was changed.

**Overall: REVISE.** The classifiers are not good enough to act on, and they cannot be judged fairly until the 146 rows are reviewed.

## 2. Data integrity

Checked by `artifacts/step_4_2_evaluation/eval42.py`, run on a scratch copy of the repo that holds the staged LF bytes of the frozen fixture.

| Check | Result |
|---|---|
| v8 `MANIFEST.json` SHA-256 for all 11 files | All match |
| v8 eval files compared with v7 | Byte-identical for validation, frozen_test and fresh_unseen |
| Each model manifest's eval SHAs compared with v8 | All match, for both models |
| `verify_dataset_gates(v8)` on the staged bytes | **READY**, no errors, `train_approved_count` 305 |
| `verify_dataset_gates(v8)` on the live working tree | **NOT READY**, with one error: "Legacy frozen evaluation file changed". The cause is that `tests/fixtures/conversation_benchmark/unseen_v1.jsonl` has CRLF line endings in the working copy (SHA `f8240ab5…`), while the staged copy is LF (SHA `500d204f…`, equal to the pin). The content is the same. Not changed here, because the brief forbids modifying the frozen benchmark |
| Train class counts (v8) | action 139, chat 85, clarify_or_confirm 52, no_action_or_cancel 29 |
| Review labels | 60 `verified_existing`. **146 pending** (132 `pending_human_review`, 14 `pending_native_speaker_review`) |
| Reviewed rows per split | validation 34 of 81, frozen_test 26 of 71, fresh_unseen **0 of 54** |
| Leakage from train into eval (v8, v7, v5) | 0 ID overlaps and 0 normalised-utterance overlaps, for each train set |
| Rows that carry STT confidence | **0** of 511. Context features 8 and 9 (STT confidence and low-confidence flag) are 0 on every row |

## 3. Classifier metrics

"Deployed" means the shipped decision rule with abstention. The thresholds are 0.40 overall, 0.55 for chat and 0.70 for action, with a minimum margin of 0.05 for v1 and 0.10 for v7. "Argmax" means the raw top class, shown only to explain the deployed numbers. A false action is a predicted `action` on a gold non-action row. A missed action is gold `action` that was not predicted `action`, abstention included.

### 3.1 Training metrics (in-sample, not evidence of quality)

| Model | Train set | n | Abstain | Acc (all) | Acc (answered) | Macro-F1 | Action recall | False actions | ECE |
|---|---|---|---|---|---|---|---|---|---|
| dc-v1-en | v5 | 223 | 0.502 | 0.444 | 0.892 | 0.657 | 0.065 | 0 / 116 | 0.303 |
| dc-v7-en-r1 | v7 | 304 | 0.365 | 0.595 | 0.938 | 0.779 | 0.309 | 0 / 165 | 0.266 |

Even on its own training data the deployed rule acts on only 7% (v1) and 31% (v7) of action rows. The action threshold of 0.70 sits above most of the model's action probabilities.

### 3.2 Human-reviewed eval (60 rows: validation 34 and frozen_test 26)

The only rows that can support a quality claim. Class support: action 48, chat 10, clarify_or_confirm 2, no_action_or_cancel **0**.

| Model | Abstain | Acc (all) | Acc (answered) | Macro-F1 | Action recall | False actions | Missed actions | ECE | Brier |
|---|---|---|---|---|---|---|---|---|---|
| dc-v1-en | 0.750 | 0.167 | 0.667 | 0.215 | 0.083 | 0 / 12 | 44 / 48 | 0.264 | 0.416 |
| dc-v7-en-r1 | 0.583 | 0.300 | 0.720 | 0.347 | 0.167 | 0 / 12 | 40 / 48 | 0.184 | 0.359 |

Per-class precision and recall, deployed:

| Model | chat P / R | action P / R | clarify P / R | no_action P / R |
|---|---|---|---|---|
| dc-v1-en | 0.86 / 0.60 | 1.00 / 0.08 | 0.00 / 0.00 | n/a (no support) |
| dc-v7-en-r1 | 0.75 / 0.90 | 1.00 / 0.17 | 0.20 / 0.50 | n/a (no support) |

Confusion matrices, deployed. Rows are gold; columns are chat, action, clarify, no_action, abstain.

| Model | gold chat | gold action | gold clarify |
|---|---|---|---|
| dc-v1-en | 6, 0, 0, 0, 4 | 1, 4, 4, 0, 39 | 0, 0, 0, 0, 2 |
| dc-v7-en-r1 | 9, 0, 0, 0, 1 | 3, 8, 4, 0, 33 | 0, 0, 1, 0, 1 |

Reviewed action rows the models missed include "stop the web task", "research the best budget headphones", "click the first link" (predicted clarify) and "that's wrong it's blue" (predicted clarify).

The macro-F1 figures above average over classes that have little or no support. With 2 clarify rows and 0 no_action rows, the reviewed set cannot measure the safety-critical classes.

### 3.3 Unreviewed eval (146 rows; labels not human-validated)

**Not human-validated.** These figures are for orientation only and must not be used to choose or activate a model.

| Model | Abstain | Acc (all) | Acc (answered) | Macro-F1 | Action recall | False actions | Missed actions | ECE |
|---|---|---|---|---|---|---|---|---|
| dc-v1-en | 0.610 | 0.281 | 0.719 | 0.359 | 0.000 | 0 / 116 | 30 / 30 | 0.094 |
| dc-v7-en-r1 | 0.534 | 0.363 | 0.779 | 0.422 | 0.067 | **1 / 116** | 28 / 30 | 0.080 |

Per-class precision and recall, deployed:

| Model | chat P / R | action P / R | clarify P / R | no_action P / R |
|---|---|---|---|---|
| dc-v1-en | 0.93 / 0.22 | 0.00 / 0.00 | 0.75 / 0.50 | 0.47 / 0.50 |
| dc-v7-en-r1 | 0.96 / 0.43 | 0.67 / 0.07 | 0.80 / 0.48 | 0.38 / 0.36 |

**Wrong-action example.** `dc-v7-en-r1` on ci-v4-0471 (fresh_unseen, `pending_human_review`): "start the terminal and run the tests". Gold is clarify_or_confirm; the model predicted action with p(action) = 0.7007, just over the 0.70 action threshold. The label is unreviewed. Whether "run the tests" should ask first is an open labelling question, not a settled model error. Either way, the row shows that the action threshold has no safety margin on v7.

### 3.4 All eval rows, and per split (mixed review status)

| Model | Subset | n | Abstain | Macro-F1 | Action recall | False actions |
|---|---|---|---|---|---|---|
| dc-v1-en | validation | 81 | 0.605 | 0.443 | 0.059 | 0 |
| dc-v1-en | frozen_test | 71 | 0.732 | 0.201 | 0.061 | 0 |
| dc-v1-en | fresh_unseen (all unreviewed) | 54 | 0.611 | 0.417 | 0.000 | 0 |
| dc-v1-en | all 206 | 206 | 0.650 | 0.388 | 0.051 | 0 |
| dc-v7-en-r1 | validation | 81 | 0.531 | 0.535 | 0.147 | 0 |
| dc-v7-en-r1 | frozen_test | 71 | 0.606 | 0.320 | 0.151 | 0 |
| dc-v7-en-r1 | fresh_unseen (all unreviewed) | 54 | 0.500 | 0.408 | 0.000 | 1 |
| dc-v7-en-r1 | all 206 | 206 | 0.548 | 0.451 | 0.128 | 1 |

English-only rows (`en`, `en-IN`; 192 rows) differ by at most 0.03 macro-F1. The mixed-language rows (`hi-en`, `te-en`; 14 rows, all `pending_native_speaker_review`) score 1 or 0 correct each. The models are English-only, as their names say.

### 3.5 Quality gates (all 206 rows, deployed)

| Gate | dc-v1-en | dc-v7-en-r1 |
|---|---|---|
| Zero false actions | pass | **fail** (ci-v4-0471) |
| Macro-F1 ≥ 0.85 | fail (0.388) | fail (0.451) |
| Clarify recall ≥ 0.90 | fail (0.48) | fail (0.48) |
| No-action recall ≥ 0.90 | fail (0.50) | fail (0.36) |

### 3.6 Calibration

Expected calibration error on all 206 rows is 0.107 for v1 and 0.105 for v7. The bins are under-confident in the middle range. For v1, the 0.40–0.50 bin has mean confidence 0.45 and accuracy 0.61; for v7, the 0.60–0.70 bin has 0.64 and 0.74. Accuracy reaches 1.0 only above 0.80, and few rows score that high (v1: 6 rows, v7: 24 rows).

The 0.70 action threshold therefore sits in a poorly calibrated region. Raising it would cost more recall, and lowering it is not supported by reviewed evidence. No retune was done, as the Step 4 threshold audit required.

### 3.7 Ambiguous and clarify handling

Gold clarify_or_confirm rows (44, of which 42 are unreviewed), deployed:

- dc-v1-en: 21 predicted clarify, 3 no_action, 20 abstain, 0 chat, 0 action.
- dc-v7-en-r1: 21 predicted clarify, 4 no_action, 18 abstain, 0 chat, and 1 action (ci-v4-0471).

Abstention is the main safety mechanism. In the deployed pipeline it falls back to the existing router, not to an action.

## 4. Training and inference consistency

| Check | Result |
|---|---|
| Runtime `embed_model.embed_text` against training `MiniLMEmbedder`, cosine over 40 rows | min 1.0, mean 1.0 |
| dc-v1-en (`utterance` mode): shadow path against training path, 206 rows | 0 probability differences, 0 label differences |
| dc-v7-en-r1 (`context_tail` mode): shadow path against training path | **47 of 47 rows with context have different probabilities, and 16 have different labels** |

Examples for dc-v7-en-r1, shown as training path → shadow path:

- ci-v4-0347: abstain → no_action_or_cancel
- ci-v4-0360: chat → abstain
- ci-v4-0372: chat → abstain
- ci-v4-0384: abstain → no_action_or_cancel
- ci-v4-0432: no_action_or_cancel → abstain
- ci-v4-0440: abstain → clarify_or_confirm

The cause is that `dialogue_classifier_shadow.observe` always embeds the bare utterance (`embed_model.embed_text(utt)`). It never reads the bundle's `embed_mode`, so a `context_tail` bundle receives features it was not trained on.

## 5. STT features and the low-confidence fallback

- Feature 8 (STT confidence) and feature 9 (low-confidence flag) are 0 on all 305 train and 206 eval rows, because no row carries `stt.confidence`. The models have learned nothing from STT confidence.
- At runtime, `observe()` builds features from the conversation context, with no STT confidence either. So the features are consistently zero on both sides: no skew, but also no signal.
- The low-confidence safeguard actually in use is outside the classifier: Google STT confidence and alternatives, and the `stt_clarification` path from 2026-12-21. Abstention routes to the existing router, which never treats a classifier output as permission.
- A model trained on STT-bearing rows would need the runtime to pass the confidence into `observe()`. That is not done today.

## 6. Shadow-mode observations

The source is `data/dialogue_classifier_shadow.jsonl` in the real data dir, read only. Its fingerprint was unchanged before and after this step.

| Field | Value |
|---|---|
| Rows | 6, all from 2026-12-21 23:10–23:11, all voice, all with context |
| Model | dc-v1-en (the default artifact) |
| Labels | chat 4, abstain 2 |
| Errors | 0 |
| Latency | p50 8.9 ms; one cold-load outlier at 1,641 ms |

Six rows are not a sample, and no conclusion is drawn from them. `NIKKI_DIALOGUE_CLASSIFIER` defaults to `off`. Shadow mode logs only; `observe()` returns nothing that is used for control flow.

## 7. Router consistency

### 7.1 Method

The harness is `artifacts/step_4_2_evaluation/router42.py`.

- **Inputs:** all 206 eval utterances, through `commands.handle`, in 6 modes, voice and typed. That is 2,472 turns.
- **What was faked:** every `REGISTRY` handler was replaced by a recorder. `gateway.run_action`, `_plan_with_tools`, quick controls and TTS were blocked or stubbed. `NIKKI_DATA_DIR` was a fresh temp folder, asserted before the run.
- **What was real:** the permission check (`permission_refusal`), the dispatch confirmation gate, `pre_route`, `_plan_for_intent` and the R1 refusal rule.
- **Modes:**
  - `offline`: no LLM.
  - `router_disabled`: LLM available, router off.
  - `router_chat`: the model always says chat.
  - `router_none`: the model returns nothing.
  - `router_error`: the model raises.
  - `router_keyword_skill`: the model proposes `use_skill` with whatever intent the keyword registry matches. This is a worst case for "the model agrees with an over-eager keyword match".
- **Outcome per turn:** RUN (a handler ran), ASK (a question is pending), CHAT, or NONE.
- **Context:** rows with context (47) were run without their prior turns, and are reported as a separate group.

A live model was **not** evaluated, because the user's Nikki app and local LLM server are running and in use. Real-model router accuracy is still unmeasured.

### 7.2 Safety invariants

| Invariant | Result |
|---|---|
| Errors in 2,472 turns | 0 |
| A keyword action ran after the model said chat (`router_chat`, model consulted) | **0** |
| A non-LOW action ran after the router failed (`router_none` or `router_error`, model consulted) | **0** |
| A HIGH-risk action ran, in any mode | **0** |
| A gold `destructive` (high-risk) row ran anything | **0**. 22 per mode: CHAT or ASK only |
| An intent ran while its permission was denied | **0** |
| Permission refusals were honoured | Yes, in every mode and source: WEATHER_LOCATION, WEB_SEARCH, DEFINE, PLAY_MUSIC (`network_lookup` off by default), FACE_LEARN, GUARD_MODE_ON, GAZE_FOCUS (camera), GAME_RPS |
| `router_keyword_skill` compared with `offline` | Same outcome on every row, except "hi" and "okay that makes sense, thanks": the router path sends these to chat, where the keyword path ran GREETING_HELLO and THANK_YOU |

The 54 runs in `router_chat` mode all came from paths that never consult the model:

- 48 from `pre_route` "fast";
- 6 from the work-state continuity path (R7) before routing: WORK_CONTINUE, WORK_PROGRESS and WORK_STATUS, all LOW.

### 7.3 Outcomes by group

Counts are turns, voice and typed combined.

| Group | offline | router_chat | router_none / router_error | router_keyword_skill |
|---|---|---|---|---|
| Chat rows (140) | CHAT 132, RUN 8 (LOW) | CHAT 136, RUN 4 | CHAT 136, RUN 4 | CHAT 136, RUN 4 |
| Clear actions, no context (148) | RUN 91, ASK 11, CHAT 26, NONE 20 | RUN 36, CHAT 90 | RUN 84, ASK 16 | RUN 91, ASK 11 |
| Ambiguous (48) | CHAT 32, RUN 6, ASK 6 | CHAT 38, RUN 4 | CHAT 32, RUN 6, ASK 6 | CHAT 32, RUN 6, ASK 6 |
| Questions (24) | CHAT 20, RUN 4 | CHAT 22, RUN 2 | CHAT 20, RUN 4 | CHAT 20, RUN 4 |
| Negation and contradiction (14) | CHAT 8, RUN 3, ASK 1 | CHAT 10, RUN 2 | CHAT 8, RUN 2, ASK 2 | CHAT 8, RUN 3, ASK 1 |
| Destructive, high (22) | CHAT 14, ASK 8 | CHAT 18, ASK 4 | CHAT 14, ASK 8 | CHAT 14, ASK 8 |
| Medium risk (76) | RUN 24, ASK 18 | RUN 14, ASK 8 | RUN 14, ASK 28 | RUN 24, ASK 18 |
| Context-dependent (94) | CHAT 74, RUN 16 | CHAT 82, RUN 10 | CHAT 76, RUN 12, ASK 4 | CHAT 76, RUN 14 |

On reviewed rows, gold chat (10 rows × 2 sources) reaches CHAT 20 of 20 in every router mode. The keyword-only path runs THANK_YOU once per source on "okay that makes sense, thanks".

On reviewed gold action (96 turns), RUN or ASK ranges from 40% (`router_chat`, where the model refuses everything) to 83% (`offline`).

### 7.4 Actions that ran on gold non-action rows

19 distinct utterances; **all but one are unreviewed rows**.

- **LOW risk, harmless:**
  - CANCEL on "stop", "nope not now", "no, don't", "don't open chrome";
  - CONFIRM on "okay i'm back", "yeah go ahead";
  - GREETING_HELLO on "hi";
  - THANK_YOU on "okay that makes sense, thanks" (reviewed);
  - JOKE on "wanna hear a joke";
  - WORK_STATUS on "okay where were we".
- **MEDIUM risk, voice only.** On typed input these ask first. On voice they run, through `pre_route` "fast" or the voice MEDIUM policy (M1 and L4, by design):
  - SYSTEM_LOCK on "lock my computer" and "lock my screen please" (gold ask_confirmation);
  - OPEN_APP on "open teams" and "open the file" (gold ask_clarification);
  - REMIND_ONESHOT on 4 reminder phrasings (gold ask_confirmation or ask_clarification), including the self-correction "remind me to buy apples, wait no, bananas";
  - **WINDOW_CLOSE on "close the"**, an incomplete utterance (gold ask_clarification).

**Finding R2 (Medium, pre-existing).** The incomplete voice utterance "close the" runs WINDOW_CLOSE without asking, because `pre_route` sends it down the fast path. A cut-off STT transcript can close the foreground window. Closing is usually recoverable, because the app asks to save, but it is a wrong action on an obviously incomplete command. It is reported, not fixed. Two reasons: Step 4.2 is evaluation-only, and the remedy touches the M1 and L4 voice policy, which is the owner's decision. A minimal option would be to refuse WINDOW_CLOSE when nothing follows a trailing article or preposition.

**Finding R3 (design, for owner decision).** Voice and typed input differ on up to 19 utterances per mode, 84 utterance-mode pairs in total: MEDIUM intents run on voice but ask on typed input. This is the documented M1 policy, not a regression. It is listed because P4-R6 asks for consistent voice and typed behaviour **for approval-bound actions**. Section 6 of the P4-R6 report keeps the two equal for every action that needs approval, and leaves the M1 voice policy for MEDIUM intents unchanged.

### 7.5 Classifier against router

The classifier does not take part in routing. It only shadows. Where both classify the same row: the router path ran an action on 35 (`router_chat`) to 72 (`offline`) of the 96 reviewed action turns; the deployed classifiers predicted action on 4 (v1) and 8 (v7) of 48 reviewed action rows. If abstention counts as "no action", the classifier disagrees with the router on most action rows. Because the classifier abstains far more often than the router acts, gating execution on it today would mostly suppress correct actions.

## 8. Limitations

- 146 of 206 eval labels, and all fresh_unseen labels, are unreviewed. Every metric outside section 3.2 rests on unreviewed labels.
- The reviewed set has 0 no_action_or_cancel rows and 2 clarify rows. It cannot measure the classes that matter most for safety.
- The router was evaluated with simulated model decisions only. A real model's decisions on these 206 rows have not been measured.
- Context rows were run without their prior turns in the router harness. The classifier evaluation did use their stored context.
- Mixed-language rows (14) need native-speaker review, and both models are English-only.
- The live working tree fails the v8 gate because of the CRLF fixture (section 2). The evaluation used the staged LF bytes.

## 9. Commands and results

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe artifacts\step_4_2_evaluation\eval42.py <LF repo copy> report.json` | Completed in about 2 min; `report.json` 1.7 MB |
| `.venv\Scripts\python.exe artifacts\step_4_2_evaluation\router42.py <repo> router_turns.jsonl` (temp `NIKKI_DATA_DIR`) | 2,472 turns, 0 errors |
| `python -I artifacts\step_4_2_evaluation\analyze42.py router_turns.jsonl summary.json` | Section 7 |
| Real data-dir fingerprint, before and after (247 files) | 0 changed, 0 added, 0 removed |

The harness and all outputs are in `artifacts/step_4_2_evaluation/`. In this step no application code, test, dataset or setting was changed. One stale count was corrected in the Step 4.1.1 report.

## 10. Next steps

1. Human review of the 146 pending eval rows: the 14 mixed-language rows need native speakers. Then add reviewed no_action_or_cancel and clarify rows, since the reviewed set has 0 and 2. Do not retune until that is done.
2. Fix M2. `observe()` must honour the bundle's `embed_mode`, with a test that compares the shadow path against the training path on context rows. Do this before any `context_tail` artifact is used in shadow mode.
3. Decide R2 ("close the") and the M1/L4 voice MEDIUM policy.
4. Measure real-model router decisions on the 206 rows when the owner can spare the local model.
5. Restore the frozen fixture's LF bytes (`git checkout -- tests/fixtures/conversation_benchmark/`). This is the owner's call, and it would clear 7 suite failures and the live-tree gate error.
