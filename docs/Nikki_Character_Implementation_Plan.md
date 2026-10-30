# Nikki Character 2.0 — Implementation Plan

## 1. Purpose

This plan evolves Nikki from a collection of capable desktop-pet systems into a coherent, emotionally consistent character.

The current implementation already includes personality traits, moods, needs, state priorities, affection, habit memory, body language, reactions, OmniVoice, LLM fallback, games, camera features, desktop awareness, system controls, reminders, daily rhythm, and Interview Buddy.

The next phase should **not primarily add more features**. The priority is to make the existing systems behave as one character.

> **Target:** Nikki should feel like a living desktop companion with her own personality, emotional state, memory, routines, goals, and recognizable behaviors.

---

# 2. Current Foundation

The existing Nikki design provides:

- 10 personality traits
- 12 moods
- 7 internal needs
- 5 behavior priority tiers
- persisted affection / relationship score
- rolling habit memory
- body-language-driven listening/thinking/idle behavior
- declarative reactions
- persistent OmniVoice identity
- deterministic local command handling with optional LLM fallback
- multiple avatars
- mini-games
- opt-in camera and gesture features
- desktop/system awareness
- reminders and daily rhythm
- special-day behavior
- Interview Buddy
- safe calculator and system controls

These systems should remain the foundation rather than being replaced.

---

# 3. Character 2.0 Architecture

## Target architecture

```text
                    USER
                     |
          +----------+----------+
          |                     |
       User Input          Environment
          |                     |
 voice / click / drag      apps / music / time
 gesture / game            notifications / weather
          |                     |
          +----------+----------+
                     |
               CONTEXT ENGINE
                     |
              CHARACTER BRAIN
                     |
       +-------------+-------------+
       |             |             |
     Needs          Mood       Relationship
       |             |             |
       +-------------+-------------+
                     |
                  Memory
                     |
                Current Goal
                     |
              Behavior Planner
                     |
       +-------------+-------------+
       |             |             |
    Movement     Animation       Speech
       |             |             |
       +-------------+-------------+
                     |
                   NIKKI
```

## Core principle

Individual systems should provide **signals**, not independently decide the entire character response.

The Character Brain should determine:

1. Should Nikki react?
2. What does she want to do?
3. How strongly should she react?
4. Should she speak?
5. What emotional state should influence the response?
6. How important is the event?
7. Should the action be delayed because the user is busy?

The existing deterministic animation/state systems should remain responsible for executing the selected behavior.

---

# 4. Phase 0 — Baseline and Safety

## Goal

Protect the current working behavior before changing the character architecture.

### Tasks

- [ ] Create a baseline branch/tag for the current Nikki behavior.
- [ ] Document all existing state transitions.
- [ ] Document current mood and need ranges.
- [ ] Document current affection thresholds.
- [ ] Document reaction cooldowns.
- [ ] Document existing environment/context signals.
- [ ] Add debug logging for:
  - [ ] mood changes
  - [ ] need changes
  - [ ] affection changes
  - [ ] state transitions
  - [ ] reaction selection
  - [ ] memory writes
  - [ ] speech decisions
- [ ] Add a developer/debug mode that can display Nikki's internal state.
- [ ] Add regression tests around existing voice commands and priority behavior.

### Exit criteria

The existing Nikki behavior can be compared before and after each character-system change.

---

# 5. Phase 1 — Character Identity

## Goal

Define who Nikki is beyond numeric personality modifiers.

### New concept

Create a persistent `CharacterIdentity`.

Suggested structure:

```text
CharacterIdentity
├── name
├── core_values
├── likes
├── dislikes
├── quirks
├── signature_phrases
├── favorite_behaviors
├── social_style
└── boundaries
```

### Example

```text
Core values:
- helpful
- playful
- curious
- protective of the user's focus

Likes:
- games
- music
- discovering new things
- being interacted with

Dislikes:
- repetitive teasing
- being ignored for very long periods
- unnecessary interruption of focused work

Quirks:
- head tilt when curious
- dramatic reaction to surprises
- occasional desktop peeking
```

### Implementation

Create:

```text
nikki/character.py
```

Responsibilities:

- load character identity
- expose immutable core character configuration
- expose personality-specific preferences
- provide character-level rules to the Character Brain

### Important rule

Do not turn every character attribute into another random number.

Some characteristics should be stable and recognizable.

### Exit criteria

Two sessions of Nikki should feel like the same character even when mood and environment change.

---

# 6. Phase 2 — Emotional Cause and Effect

## Goal

Make emotions feel caused by events instead of randomly selected.

The current needs system should remain the underlying state model.

Add an event-to-emotion layer.

```text
Event
  |
  v
Need changes
  |
  v
Mood influence
  |
  v
Behavior tendency
```

## Example

```text
User compliments Nikki
        |
        +--> confidence +8
        +--> playfulness +3
        +--> affection +3
        |
        v
     happy/proud
        |
        v
 smile + special response
```

## Event examples

### Positive

- user interaction
- compliment
- game win
- successful help
- user returns
- favorite music starts

### Negative

- repeated dragging
- long-term neglect
- failed game
- interrupted reaction
- stressful environment

### Neutral/contextual

- new app opens
- music starts
- user becomes idle
- meeting starts
- weather changes

## Implementation

Create:

```text
nikki/emotional_events.py
nikki/emotion_rules.py
```

Each rule should declaratively define:

```text
event
need_delta
mood_bias
affection_delta
behavior_bias
cooldown
```

### Exit criteria

Every major emotional change can be explained by a recent event or gradual need drift.

---

# 7. Phase 3 — Nikki Daily Life

## Goal

Make Nikki feel alive even when the user is not directly interacting with her.

Add a lightweight daily-life scheduler.

```text
Wake
  ↓
Explore
  ↓
Observe
  ↓
Play
  ↓
Rest
  ↓
Nap
  ↓
Interact
  ↓
Repeat
```

This is not a rigid schedule.

It is a set of possible autonomous goals influenced by:

- time
- mood
- energy
- sleepiness
- curiosity
- environment
- relationship
- recent interaction

## Example goals

```text
EXPLORE
OBSERVE
REST
NAP
PLAY
GET_ATTENTION
STAY_NEAR_USER
PEEK_AT_WINDOW
DANCE
WANDER
```

### Implementation

Create:

```text
nikki/goals.py
nikki/daily_life.py
```

Each goal should have:

```text
priority
duration
eligibility condition
completion condition
cooldown
```

### Exit criteria

Nikki can remain visually interesting for a long session without repeatedly speaking or interrupting the user.

---

# 8. Phase 4 — Character Brain

## Goal

Create the central decision layer.

Create:

```text
nikki/character_brain.py
```

## Inputs

```text
Context
Mood
Needs
Affection
Memory
Personality
Current state
Recent events
Current goal
User activity
```

## Outputs

```text
BehaviorDecision
├── action
├── intensity
├── speech_required
├── animation_hint
├── target
├── duration
├── priority
└── reason
```

## Example

```text
Context:
coding

Needs:
energy = 55
curiosity = 72
sleepiness = 30

Relationship:
friend

Recent event:
user has been coding for 120 minutes

Decision:
observe → approach → sit

Speech:
optional

Intensity:
subtle
```

## Decision pipeline

```text
1. Collect signals
2. Check state priority
3. Check user availability
4. Check cooldowns
5. Evaluate emotional state
6. Evaluate relationship
7. Evaluate current goal
8. Select behavior
9. Decide whether speech is appropriate
10. Execute
```

### Critical rule

The Character Brain should **not directly manipulate sprites**.

It selects intent/behavior. Existing state and animation systems execute it.

### Exit criteria

Major autonomous reactions pass through one understandable decision pipeline.

---

# 9. Phase 5 — Relationship 2.0

## Goal

Make the relationship progression visibly meaningful.

Keep the current five relationship tiers:

```text
Stranger
Acquaintance
Friend
Close Friend
Best Friend
```

Add behavioral differences.

## Stranger

- formal greetings
- limited personal references
- low teasing
- conservative interaction

## Acquaintance

- recognizes returning user
- remembers simple habits
- occasional playful comments

## Friend

- personalized greetings
- light teasing
- remembers recent activities
- more games

## Close Friend

- stronger emotional reactions
- inside jokes
- personal callbacks
- more playful behavior

## Best Friend

- nickname
- deeper callbacks
- concern when user behavior changes
- stronger celebration/reunion behavior

### Relationship milestones

Store important events:

```text
first_meeting
first_game
first_win
first_long_conversation
first_compliment
first_nickname
first_shared_routine
```

### Implementation

Extend:

```text
nikki/affection.py
```

and add:

```text
nikki/relationship_memory.py
```

### Exit criteria

The same interaction produces noticeably different responses depending on relationship level.

---

# 10. Phase 6 — Memory 2.0

## Goal

Turn current habit memory into a broader but controlled memory architecture.

Use four memory categories.

## 1. Semantic memory

Facts Nikki has learned.

```text
User likes X
User works with Y
User prefers Z
```

## 2. Episodic memory

Specific events.

```text
Yesterday we played Quick Draw.
You won three times.
```

## 3. Habit memory

Repeated behavior patterns.

```text
VS Code around 9 AM
YouTube in the evening
```

## 4. Relationship memory

Important milestones.

```text
first interaction
important shared event
relationship progression
```

## Memory safeguards

Every memory should have:

```text
source
confidence
created_at
last_used_at
importance
expiration/retention policy
```

Avoid storing every event forever.

### Implementation

Suggested:

```text
nikki/memory/
├── semantic.py
├── episodic.py
├── habits.py
├── relationship.py
├── retention.py
└── store.py
```

### Exit criteria

Nikki can reference useful past information without becoming repetitive or inventing memories.

---

# 11. Phase 7 — Micro Behaviors

## Goal

Increase perceived life without requiring hundreds of complete animations.

Create a reusable micro-behavior library.

## Examples

```text
blink
look_left
look_right
look_at_cursor
head_tilt
stretch
yawn
scratch_head
tiny_hop
look_around
wave
peek
hide
recover
sit
stand
```

## Composition

Instead of:

```text
IDLE → one animation
```

Use:

```text
IDLE
 ↓
micro behavior
 ↓
observe
 ↓
movement
 ↓
micro behavior
 ↓
interaction
```

### Implementation

Create:

```text
nikki/micro_behaviors.py
```

and allow weighted combinations based on personality and mood.

### Exit criteria

Idle Nikki feels varied without becoming chaotic.

---

# 12. Phase 8 — Context Intelligence 2.0

## Goal

Improve Nikki's social awareness.

Expand context categories:

```text
WORKING
GAMING
WATCHING
MEETING
MUSIC
READING
BROWSING
IDLE
AWAY
FOCUSED
RELAXING
LATE_NIGHT
BUSY
```

Add a simple interaction policy:

```text
User highly focused
    → suppress most interruptions

User mildly focused
    → allow subtle reactions

User idle
    → allow more interaction

User actively interacting
    → high engagement

Meeting/fullscreen
    → remain quiet
```

### Implementation

Extend:

```text
nikki/context.py
```

with an interaction policy layer:

```text
nikki/social_awareness.py
```

### Exit criteria

Nikki becomes more active when the user is available and quieter when the user is busy.

---

# 13. Phase 9 — Signature Character Behaviors

## Goal

Make Nikki recognizable even without dialogue.

Create signature behaviors for:

### Greeting

```text
wave
run toward user
peek
wake and wave
```

### Surprise

```text
freeze
eyes widen
tiny jump
look at user
```

### Thinking

```text
look upward
head tilt
small sway
thought cloud
```

### Goodbye

```text
wave
bow
walk away
sleep
```

### Curiosity

```text
look
approach
peek
retreat
return
```

These should be weighted by personality and mood.

---

# 14. Phase 10 — Voice Personality

The existing OmniVoice persistent voice identity should remain unchanged.

The improvement should be **delivery**, not voice replacement.

Map mood/personality to speech style:

```text
Happy
→ energetic

Sleepy
→ slower

Grumpy
→ short

Excited
→ energetic

Shy
→ softer

Mischievous
→ playful

Proud
→ confident
```

Do not create a different voice for every mood.

Keep one recognizable Nikki voice.

### Exit criteria

The user can recognize Nikki's emotional state from delivery even when the words are simple.

---

# 15. Phase 11 — Dialogue Quality

## Goal

Reduce repetitive dialogue.

Create dialogue metadata:

```text
line
emotion
relationship_min
relationship_max
context
cooldown
frequency
personality_bias
```

Example:

```text
{
  "line": "Still fighting that bug?",
  "context": "coding",
  "relationship_min": "friend",
  "cooldown": 86400
}
```

## Dialogue rules

- Avoid repeating the same line too frequently.
- Prefer callbacks when memory supports them.
- Use shorter lines during focused work.
- Use more playful lines during relaxed periods.
- Never force dialogue when visual behavior communicates enough.

---

# 16. Phase 12 — Animation Upgrade

Only after the behavior model is stable should the animation library be expanded.

## Animation groups

### Emotion

```text
happy
sad
grumpy
curious
excited
sleepy
proud
shocked
```

### Social

```text
greet
goodbye
thank_you
tease
apology
celebrate
```

### Physical

```text
walk
run
jump
fall
stretch
sleep
wake
```

### Environment

```text
look_at_window
peek_at_app
look_at_cursor
desktop_peek
hide
explore
```

### Exit criteria

Animations correspond to character decisions rather than being randomly selected decorations.

---

# 17. Phase 13 — User Experience Controls

The character should remain configurable.

Keep/add controls for:

```text
Interaction frequency
Speech frequency
Autonomous behavior
Follow cursor
Camera features
Notifications
Presence scanning
Voice
Privacy
Quiet mode
```

Add presets:

```text
Quiet Nikki
Balanced Nikki
Playful Nikki
Very Social Nikki
```

Presets should modify behavior weights rather than replace the core character.

---

# 18. Phase 14 — Developer Debug Panel

Create a developer-only panel.

Display:

```text
Current state
Current mood
Needs
Affection
Relationship
Current goal
Current context
Last event
Last decision
Decision reason
Active cooldowns
Recent memories
```

Example:

```text
NIKKI DEBUG

State: AMBIENT
Mood: Curious
Energy: 67
Curiosity: 82
Stress: 18
Affection: 47
Relationship: Friend

Context: Coding
Goal: Observe User

Last Event:
VS Code opened

Decision:
PEEK_AT_WINDOW

Reason:
High curiosity + coding context + low interruption risk
```

This will make character tuning much easier.

---

# 19. Phase 15 — Testing Strategy

## Unit tests

Test:

- mood calculation
- need drift
- emotional event rules
- relationship progression
- memory retention
- goal selection
- context classification
- behavior priority
- cooldowns

## Scenario tests

### Scenario A — User is coding

Expected:

```text
low interruption
subtle observation
occasional personalized comment
```

### Scenario B — User is idle

Expected:

```text
more exploration
more playful behavior
possible greeting
```

### Scenario C — User returns

Expected:

```text
wake
greet
relationship-aware response
```

### Scenario D — Repeated dragging

Expected:

```text
stress increase
grumpy behavior
reduced tolerance
```

### Scenario E — Meeting

Expected:

```text
quiet mode
minimal animation
no unnecessary speech
```

### Scenario F — Long work session

Expected:

```text
subtle break awareness
no spam
relationship-aware reminder
```

---

# 20. Performance Requirements

The character system must remain lightweight.

## Rules

- Do not create high-frequency LLM calls.
- Do not continuously query expensive sensors.
- Keep autonomous decision evaluation on a controlled interval.
- Reuse existing polling infrastructure where possible.
- Avoid unnecessary camera access.
- Keep memory operations local and bounded.
- Preserve existing offline-first behavior.

Recommended:

```text
Fast loop:
input/state changes

Normal loop:
character decision evaluation

Slow loop:
habit analysis
memory maintenance
daily-life evaluation
```

---

# 21. Privacy Requirements

Nikki already has several opt-in camera and system-awareness capabilities.

The new character layer must preserve that principle.

## Rules

- Camera features remain opt-in.
- Presence frames are not persisted.
- Memory should have user-visible controls.
- Personal memories should be deletable.
- LLM usage remains optional.
- Character behavior should continue working without cloud services.
- Clearly distinguish learned memory from inferred temporary context.

Add:

```text
Forget this
Forget today's memories
Clear relationship history
Clear habit history
Clear all Nikki memory
```

---

# 22. Implementation Order

Do not implement all phases simultaneously.

Recommended order:

```text
Phase 0
Baseline + instrumentation
        ↓
Phase 1
Character Identity
        ↓
Phase 2
Emotional Cause/Effect
        ↓
Phase 4
Character Brain
        ↓
Phase 3
Daily Life + Goals
        ↓
Phase 5
Relationship 2.0
        ↓
Phase 6
Memory 2.0
        ↓
Phase 7
Micro Behaviors
        ↓
Phase 8
Context Intelligence
        ↓
Phase 9
Signature Behaviors
        ↓
Phase 10
Voice Personality
        ↓
Phase 11
Dialogue Quality
        ↓
Phase 12
Animation Upgrade
        ↓
Phase 13
User Controls
        ↓
Phase 14
Debug Panel
        ↓
Phase 15
Testing + Tuning
```

---

# 23. Suggested Project Structure

```text
nikki/
├── character.py
├── character_brain.py
├── emotional_events.py
├── emotion_rules.py
├── goals.py
├── daily_life.py
├── social_awareness.py
│
├── personality.py
├── moods.py
├── needs.py
├── mood_weighting.py
│
├── memory/
│   ├── store.py
│   ├── semantic.py
│   ├── episodic.py
│   ├── habits.py
│   ├── relationship.py
│   └── retention.py
│
├── relationship/
│   ├── affection.py
│   ├── milestones.py
│   └── dialogue.py
│
├── behavior/
│   ├── planner.py
│   ├── micro_behaviors.py
│   ├── signatures.py
│   └── cooldowns.py
│
├── context.py
├── reactions.py
├── state_machine.py
│
├── ui_animation.py
├── ui_wander.py
├── ui_reactions.py
├── ui_drag.py
│
├── tts.py
├── llm.py
└── ...
```

This is a target structure, not a requirement to immediately move every existing file.

---

# 24. MVP Definition

The first usable Character 2.0 release should include only:

- [ ] Character Identity
- [ ] Emotional event system
- [ ] Character Brain
- [ ] 5–10 autonomous goals
- [ ] Relationship-aware behavior
- [ ] Basic episodic memory
- [ ] Micro behaviors
- [ ] Context-aware interruption policy
- [ ] Developer debug panel

Do **not** wait for the full animation library.

If these systems work with the existing animations, Nikki should already feel substantially more alive.

---

# 25. Version Roadmap

## Nikki 2.0.1 — Character Foundation

```text
Identity
Emotion
Character Brain
Debugging
```

## Nikki 2.0.2 — Living Pet

```text
Daily life
Goals
Micro behaviors
Better idle behavior
```

## Nikki 2.0.3 — Relationship

```text
Relationship progression
Milestones
Personal callbacks
Memory
```

## Nikki 2.0.4 — Social Intelligence

```text
Context
Focus awareness
Interruption policy
Conversation quality
```

## Nikki 2.0.5 — Character Polish

```text
Signature behaviors
Voice delivery
Animation expansion
Dialogue tuning
```

---

# 26. Success Metrics

Nikki 2.0 should be evaluated on character quality, not feature count.

## Character consistency

Can users recognize Nikki's personality after several sessions?

## Responsiveness

Does Nikki react naturally to important events?

## Restraint

Does Nikki know when not to interrupt?

## Memory

Does she remember useful things without becoming repetitive?

## Emotional continuity

Does her mood logically follow recent events?

## Relationship

Does Nikki feel different after spending more time with the user?

## Variety

Does idle behavior avoid obvious repetition?

## Performance

Does the character system remain lightweight?

## Privacy

Can users understand and control what Nikki observes and remembers?

---

# 27. Final Product Vision

The final experience should feel like:

```text
Not:

"AI assistant + animated mascot"

But:

"An actual little character living on my desktop."
```

The user should gradually discover:

```text
She remembers me.
She has preferences.
She has moods.
She notices things.
She reacts differently depending on our relationship.
She knows when I'm busy.
She knows when to leave me alone.
She has little habits.
She has recognizable quirks.
She sometimes surprises me.
```

That is the core objective of Nikki Character 2.0.

---

# 28. First Development Task

Start with the smallest vertical slice.

Implement:

```text
User opens VS Code
        ↓
Context detects coding
        ↓
Character Brain evaluates:
  - relationship
  - mood
  - curiosity
  - user focus
  - recent history
        ↓
Goal = Observe User
        ↓
Behavior = Peek
        ↓
Animation = existing peek animation
        ↓
Optional speech
        ↓
Memory/event recorded
```

Then test the same scenario at different relationship levels and moods.

If the behavior changes naturally, the Character Brain architecture is working.

After that, expand the same pipeline to music, user return, long work sessions, games, notifications, weather, and other existing Nikki capabilities.

---

# 29. Guiding Principle

> **Build Nikki's character before building Nikki's feature count.**

Every future feature should answer:

1. Does this make Nikki more useful?
2. Does this make Nikki more alive?
3. Does this fit her personality?
4. Does this respect the user's attention?
5. Does this create meaningful memory or relationship?
6. Can Nikki explain the behavior through her existing character model?

If the answer is no, the feature should probably remain optional or be postponed.
