# Step 4 threshold audit — dc-v7-en-r1 (2026-12-21)

Scope: the abstention gate `predict_with_abstention` (trainer copy in `scripts/dialogue_classifier.py`, runtime copy in `nikki/ai/dialogue_classifier_shadow.py`), the validation threshold tuner, and the shipped v7 artifact. No threshold value was changed.

The classifier runs only when `NIKKI_DIALOGUE_CLASSIFIER=shadow`, and then it only logs. It cannot trigger an action, and it does not touch the permission and approval checks on `TERMINAL_EXECUTE` and script execution.

## Shipped thresholds

`threshold 0.40 · chat_threshold 0.55 · action_threshold 0.70 · min_margin 0.10`

## action_threshold sweep (v7 splits, other thresholds fixed)

| action_threshold | validation FA / action recall / abstain | frozen_test FA / recall / abstain | fresh_unseen FA / recall / abstain |
|---|---|---|---|
| 0.50 | 7 / 0.47 / 0.31 | 4 / 0.42 / 0.42 | 3 / 0.27 / 0.41 |
| 0.60 | 2 / 0.26 / 0.46 | 4 / 0.33 / 0.47 | 2 / 0.18 / 0.44 |
| **0.70 (shipped)** | **0 / 0.15 / 0.53** | **0 / 0.15 / 0.61** | **1 / 0.00 / 0.50** |
| 0.75 | 0 / 0.12 / 0.54 | 0 / 0.12 / 0.62 | 0 / 0.00 / 0.52 |
| 0.80 | 0 / 0.12 / 0.54 | 0 / 0.09 / 0.63 | 0 / 0.00 / 0.52 |
| 0.85–0.95 | 0 / 0.00 / 0.59 | 0 / ≤0.03 / ≥0.66 | 0 / 0.00 / 0.52 |

FA = a non-action row predicted as `action`.

## Findings

1. **The shipped floor sits just above validation's worst case.** The highest p(action) on a non-action validation row is 0.682, and the tuner picked 0.70, the next grid step. On fresh_unseen, `ci-v4-0471` "start the terminal and run the tests" (`TERMINAL_EXECUTE`, gold `clarify_or_confirm`) scores p(action) = 0.7007 and gets through. Raising the floor removes that row, but only by dropping action recall to 0–12%. The model separates action from non-action poorly. A higher threshold does not fix that.
2. **The probabilities are not calibrated.** "hi" scores p(action) = 0.61 and "how do earthquakes get measured" scores 0.68. Answers in the 0.3–0.7 confidence bins are right 33–88% of the time, and Brier scores are 0.45–0.51. A fixed probability floor means little until the model is calibrated (for example with isotonic or temperature scaling, fitted on verified rows only).
3. **Every false action and near-miss is an unverified label** (`pending_human_review`). Validation has 34/81 verified rows, frozen_test 26/71 and fresh_unseen 0/54. The tuner's zero-false-action choice is only as good as those labels.
4. **Gate gaps, now fixed in both copies and kept in step:**
   - When an artifact had no `action_threshold`, action fell back to the base 0.40, the weakest floor. Action now abstains when no floor is set.
   - NaN thresholds turned the gate off, and string or bool thresholds crashed it. Any threshold that is not a finite number in [0, 1] now makes the gate abstain.
   - A tie with `min_margin = 0` was settled by class order and could pick `action`. Ties now abstain.
   - Rows that are not probabilities (a value over 1, or a sum away from 1) were accepted. They now abstain.

   The v7 sweep output is identical before and after the fix.

## Tests

`tests/test_dialogue_classifier_thresholds.py` covers, for both copies of the gate:
- the action floor at its boundary
- a missing floor
- the margin and tie rules
- invalid configs and rows that fail closed
- raising `action_threshold` only ever turning actions into abstains
- every action answer meeting the floor and the margin
- trainer and shadow copies agreeing on every case
- shipped artifacts declaring a valid action floor

## Follow-up: safety-gap tuner (built, no artifact shipped)

`scripts/dialogue_classifier.py` training changes:
- Each candidate gets a safety reference: the highest p(action) on any non-action row, taken from validation and from 5-fold out-of-fold predictions on `train_approved`, whichever is higher.
- The action floor must be at least that reference + `ACTION_SAFETY_GAP` (0.05). The grid now runs 0.50–0.95.
- If no grid value clears the floor, `action_threshold` is `None` and `action_disabled` is true. The gate then never answers `action`.
- Every split's evaluation now includes a `calibration` block: a reliability table plus ECE.
- The safety reference is written into the manifest, the evaluation report and each ranked candidate.

Dry run on v7 (scratchpad only; the shipped `dc-v7-en-r1` and the registry are untouched):

| | shipped dc-v7-en-r1 (floor 0.70) | new tuner (floor 0.80) |
|---|---|---|
| validation FA / action recall / abstain | 0 / 0.15 / 0.53 | 0 / 0.06 / 0.57 |
| frozen_test | 0 / 0.15 / 0.61 | 0 / 0.06 / 0.63 |
| fresh_unseen | **1** / 0.00 / 0.50 | **0** / 0.00 / 0.57 |
| ECE (val / frozen / fresh) | not reported | 0.10 / 0.09 / 0.16 |

The out-of-fold reference was 0.723, from `ci-v4-0248` "start the timer" (ask_clarification: no duration given). Validation alone gave 0.685. The new tuner removes the terminal-command false action. In exchange, the classifier almost never answers `action`, which confirms that model quality, not the threshold, is the bottleneck.

## Recommendations (not applied)

- Keep 0.70 until the 146 evaluation rows are reviewed. Then retune, and re-check whether any non-action row still scores 0.65 or more.
- Make the tuner require a safety gap, for example action_threshold ≥ the highest non-action p(action) + 0.05, picked by cross-validation and not from one validation pass.
- Calibrate before trusting any floor, and report a reliability table for each split.
- Keep the rule that a classifier `action` can never skip Nikki's permission and approval checks, so that `TERMINAL_EXECUTE` and scripts always go through confirmation, whatever the score.
