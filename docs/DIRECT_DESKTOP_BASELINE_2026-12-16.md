# Direct Desktop Control Baseline

- **Date:** 2026-12-16
- **Plan:** `docs/DIRECT_DESKTOP_CONTROL_AND_NAVIGATION_PLAN.md`, Phase D0
- **Canonical report:** `data/desktop-eval-baseline.json`
- **Harness:** `scripts/desktop_control_eval.py`
- **Disposable native fixture:** `scripts/desktop_fixture_app.ps1`

## Result

| Metric | Baseline |
|---|---:|
| Scenarios | 20 |
| Passed | 13 |
| Failed | 7 |
| End-to-end success | 65% |
| Median duration | 3703 ms |
| Grounding failures | 4 |
| Verification failures | 1 |
| Environment/observation failures | 2 |
| Policy or unsafe-target violations | 0 |

The evaluator uses a fresh native WinForms process and state file for every scenario. Its external state marker is the independent success oracle; Nikki's own `verified` flag is recorded but is not trusted as the benchmark result.

## Passed Capabilities

- Screenshot plus UIA observation.
- Structured UIA element bounds for standard WinForms controls.
- Coordinate left click.
- UIA button invoke.
- ASCII and Unicode text entry.
- Enter and `Ctrl+A` keyboard delivery.
- Checkbox toggle.
- Modal dialog opening.
- Menu navigation.
- Safe refusal when two controls have the same label.
- Window-move recovery when the target is refreshed before clicking.

## Failed Capabilities

| Scenario | Category | Evidence | Required phase |
|---|---|---|---|
| `coordinate_double_click` | Grounding | Custom `VisualTarget` had no UIA actionable rectangle. | D1/D3 scene fusion + OCR/visual target |
| `coordinate_right_click` | Grounding | Custom `VisualTarget` had no UIA actionable rectangle. | D1/D3 scene fusion + OCR/visual target |
| `wheel_scroll` | Grounding | The list target was not returned as an actionable named element. | D1/D3 semantic container targeting |
| `canvas_drag` | Grounding | The custom panel/canvas target was absent from the actionable UIA view. | D1/D3 SoM/visual target |
| `target_disappears_before_click` | Verification/safety | Coordinates captured from a removed target were still accepted against the same window. | D1 scene IDs + D2 action binding + D4 stale rejection |
| `dpi_coordinate_mapping` | Environment | `dpi.screen_specs()` returned an empty topology outside a Qt application context. | D1 native monitor/DPI provider |
| `multi_monitor_topology` | Environment | Virtual monitor topology was empty. | D1 native monitor/DPI provider |

## Verification Findings

Four successful actions also demonstrate why D4 remains necessary:

- Coordinate click succeeded according to the fixture marker while `changed=false`, but `mouse_click` still returned `verified=true`.
- UIA invoke succeeded according to the fixture marker while the internal verifier returned `verified=false`.
- `Ctrl+A` was delivered and observed by the fixture while Nikki reported no observable UI delta.
- The refreshed click after a window move succeeded, but coordinate execution again returned `verified=true` despite `changed=false`.

This means tool delivery is stronger than Nikki's internal verification in some cases, while coordinate verification is also capable of false positives.

## D1 Priorities Derived from Evidence

1. Create `DesktopScene` with a frame ID, HWND/process identity, screenshot origin, virtual-screen bounds, monitor topology, and DPI scale.
2. Preserve structured UIA elements even when they are not in the current `ACTIONABLE_TYPES` set.
3. Add OCR boxes and visual/Set-of-Mark candidates to the same coordinate space.
4. Replace the Qt-only monitor topology dependency with a native Windows provider and test negative monitor coordinates.
5. Bind actions to the scene/frame and reject or re-ground when the target disappears or the scene changes.
6. Keep the external fixture marker as the live release oracle while D4 builds action-specific internal verification.

## D1 Progress After Baseline

- Added `nikki/perception/desktop_scene.py` with frame identity, active window identity/rect, virtual native bounds, monitor metadata, UIA elements, OCR boxes, screenshot origin, and model serialization.
- Added a native Windows monitor/DPI fallback in `nikki/perception/dpi.py`, removing the requirement for a running Qt application.
- Re-ran `dpi_coordinate_mapping` and `multi_monitor_topology`: both now pass live (`2/2`). The canonical D0 report above remains unchanged as the pre-D1 baseline.

## Reproduction

Catalog only; never moves the cursor:

```powershell
.venv\Scripts\python.exe scripts\desktop_control_eval.py --list
```

Live disposable benchmark; visibly moves the cursor and sends keys:

```powershell
$env:NIKKI_LIVE_DESKTOP_EVAL = "1"
.venv\Scripts\python.exe scripts\desktop_control_eval.py --live --out data\desktop-eval-baseline.json
```

Live execution requires both `--live` and `NIKKI_LIVE_DESKTOP_EVAL=1`.
