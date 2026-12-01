"""Animation registry / audit (Phase 12 of the Character 2.0 plan).

The plan is explicit that this phase should come *last*, after the
behavior model is stable: "only after the behavior model is stable should
the animation library be expanded." It's also explicit that the goal is
"animations correspond to character decisions rather than being randomly
selected decorations" -- which, after Phases 3/4/7/9, is already
substantially true: goals (goals.py), the Character Brain
(character_brain.py), the director (director.py), and signature
behaviors (signature_behaviors.py) all reuse *existing* sprite clips tied
to specific decisions, not random cosmetic picks.

What this module adds is the missing piece: one declarative catalog
mapping the plan's own four animation groups (Emotion/Social/Physical/
Environment) onto whichever mechanism actually realizes each example name
today -- a real clip constant (sprites.py), a non-sprite mechanism (a
drawn overlay, a wander behavior, a disappear/reappear), or, honestly,
"not yet implemented". Drawing new sprite art is a visual-asset task, not
a code change this pass can responsibly make blind -- so gaps are
recorded, not silently papered over. A test asserts every entry marked
IMPLEMENTED actually resolves to a real, non-empty mechanism right now, so
this catalog can't silently drift out of sync with sprites.py (e.g. if a
skin swap or an asset-manifest change ever drops a clip this module claims
exists).
"""
from __future__ import annotations

from dataclasses import dataclass

IMPLEMENTED = "implemented"
NOT_IMPLEMENTED = "not_implemented"

ONE_SHOT_GESTURE_ACTIONS: tuple[str, ...] = (
    "turn", "sit_down", "stand_up", "bow", "sad", "thank_you", "tease", "apology", "stretch",
)

ONE_SHOT_BODY_ACTIONS: tuple[str, ...] = ONE_SHOT_GESTURE_ACTIONS + ("cheer", "wave")


@dataclass(frozen=True)
class AnimationEntry:
    name: str
    group: str
    status: str
    mechanism: str
    note: str = ""


ANIMATION_REGISTRY: tuple[AnimationEntry, ...] = (
    AnimationEntry("happy", "emotion", IMPLEMENTED, "sprites.HAPPY", "moods.BASE_CLIP['happy']; row 17, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet"),
    AnimationEntry("sad", "emotion", IMPLEMENTED, "sprites.SAD", "Phase 12 gap-fill: kept as a one-shot gesture (not a 13th mood -- see ANIMATION_ART_SPEC.md), reused by the 'ignored' reaction's sulk animation in place of the plain bow; generated skins only"),
    AnimationEntry("grumpy", "emotion", IMPLEMENTED, "sprites.GRUMPY", "generated skins only; degrades to idle (+ the mood-mouth overlay's frown) on the built-in sheet"),
    AnimationEntry("curious", "emotion", IMPLEMENTED, "sprites.CURIOUS", "moods.BASE_CLIP['curious']; row 18, generated skins only; falls back to sprites.IDLE on the built-in sheet"),
    AnimationEntry("excited", "emotion", IMPLEMENTED, "sprites.WALK", "moods.BASE_CLIP['excited'] -- paces in place"),
    AnimationEntry("sleepy", "emotion", IMPLEMENTED, "sprites.SLEEPY", "moods.BASE_CLIP['sleepy']"),
    AnimationEntry("proud", "emotion", IMPLEMENTED, "sprites.PROUD", "moods.BASE_CLIP['proud']; row 22, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet"),
    AnimationEntry("shocked", "emotion", IMPLEMENTED, "sprites.SHOCKED", "moods.BASE_CLIP['shocked']; row 24, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet; the 'die'/'surprised' reaction bounce also reads as shock"),
    AnimationEntry("playful", "emotion", IMPLEMENTED, "sprites.PLAYFUL", "moods.BASE_CLIP['playful']; row 19, generated skins only; falls back to sprites.IDLE on the built-in sheet"),
    AnimationEntry("silly", "emotion", IMPLEMENTED, "sprites.SILLY", "moods.BASE_CLIP['silly']; row 20, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet"),
    AnimationEntry("nervous", "emotion", IMPLEMENTED, "sprites.NERVOUS", "moods.BASE_CLIP['nervous']; row 21, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet"),
    AnimationEntry("grateful", "emotion", IMPLEMENTED, "sprites.GRATEFUL", "moods.BASE_CLIP['grateful']; row 23, generated skins only; falls back to sprites.IDLE + the mood-mouth overlay on the built-in sheet"),
    AnimationEntry("greet", "social", IMPLEMENTED, "bounce flourish", "welcomed_back/proximity/presence reactions"),
    AnimationEntry("goodbye", "social", IMPLEMENTED, "sprites.WAVE / sprites.BOW", "_quit_with_farewell"),
    AnimationEntry("thank_you", "social", IMPLEMENTED, "sprites.THANK_YOU", "Phase 12 gap-fill: _on_praise, a gesture layered onto emotion_rules.py's existing 'praise' mood bias; generated skins only"),
    AnimationEntry("tease", "social", IMPLEMENTED, "sprites.TEASE", "Phase 12 gap-fill: _on_chase_caught, a mischievous-trait-gated chance layered onto the chase_caught pounce; generated skins only"),
    AnimationEntry("apology", "social", IMPLEMENTED, "sprites.APOLOGY", "Phase 12 gap-fill: _maybe_fire_apology -- a grumpy mood resolving shortly after 'teased' fires an implicit apology beat (new trigger state, not just new art); generated skins only"),
    AnimationEntry("celebrate", "social", IMPLEMENTED, "sprites.CHEER", "game_win reaction"),
    AnimationEntry("walk", "physical", IMPLEMENTED, "sprites.WALK_RIGHT / WALK_LEFT", "wander system"),
    AnimationEntry("run", "physical", IMPLEMENTED, "sprites.WALK_RIGHT / WALK_LEFT", "Phase 12 gap-fill: chase mode -- same walk frames, cycled at a faster _ACTION_FRAME_MS instead of a distinct run clip"),
    AnimationEntry("jump", "physical", IMPLEMENTED, "bounce flourish", "click/petted/game reactions"),
    AnimationEntry("fall", "physical", IMPLEMENTED, "bounce flourish + gravity step", "dropped off the wander band"),
    AnimationEntry("stretch", "physical", IMPLEMENTED, "sprites.STRETCH", "Phase 12 gap-fill: the stretch idle antic (_IDLE_ANTICS) now plays a real reach-and-arch pose instead of the generic bow-after-quip flourish; generated skins only"),
    AnimationEntry("sleep", "physical", IMPLEMENTED, "sprites.SLEEPY", "OS-idle nap / sleepy mood"),
    AnimationEntry("wake", "physical", IMPLEMENTED, "sprites.IDLE", "welcomed_back reaction on OS-idle return"),
    AnimationEntry("look_at_window", "environment", IMPLEMENTED, "pupil tracking", "Phase 12 gap-fill: same pupil-offset mechanism as look_at_cursor, pointed at the active window's center while pursuing OBSERVE -- drawn-face-fallback only, no sprite-sheet equivalent (no independently-movable eyes on the real art)"),
    AnimationEntry("peek_at_app", "environment", IMPLEMENTED, "context.reaction_for + bounce", "app-focus commentary, via character_brain.decide_app_focus"),
    AnimationEntry("look_at_cursor", "environment", IMPLEMENTED, "pupil tracking", "ui_animation.py's fallback drawn face, idle-only"),
    AnimationEntry("desktop_peek", "environment", IMPLEMENTED, "icon-peek wander target", "icon_targets.py"),
    AnimationEntry("hide", "environment", IMPLEMENTED, "setVisible(False)", "hide-and-seek game"),
    AnimationEntry("explore", "environment", IMPLEMENTED, "wander system", "goals.EXPLORE (Phase 3 gap-fill: nudges the next wander target toward monitor-jump/icon-peek picks and starts it immediately)"),
)

_BY_NAME: dict[str, AnimationEntry] = {e.name: e for e in ANIMATION_REGISTRY}


def entry_for(name: str) -> AnimationEntry | None:
    return _BY_NAME.get(name)


def by_group(group: str) -> list[AnimationEntry]:
    return [e for e in ANIMATION_REGISTRY if e.group == group]


def implemented() -> list[AnimationEntry]:
    return [e for e in ANIMATION_REGISTRY if e.status == IMPLEMENTED]


def gaps() -> list[AnimationEntry]:
    """Entries the plan names but this codebase doesn't yet realize --
    genuine future work (new sprite art or a new behavior), not a silent
    gap."""
    return [e for e in ANIMATION_REGISTRY if e.status == NOT_IMPLEMENTED]
