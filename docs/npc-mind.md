# How a person thinks

Files: `sentient/life/npc.py` (the person), `life/body.py`, `life/mind.py`, `life/memory.py`, `life/persona.py`,
`life/genome.py`, `ai/perception.py`, `ai/brain.py`, `ai/actions.py`, `ai/society.py`, `sim/npcs.py`.

## The loop for one active person (`NPCManager._update_npc`)

1. **Body** - `body.tick` with the weather at their spot (temperature, rain, shelter), their outfit's warmth,
   a blanket or a fire nearby, and how hard they are working (see body.md). Death and fainting come from here.
2. **Mind upkeep** - emotions decay (`Mind.decay`), psychological needs every 5 s (`Mind.tick_needs`),
   intentions fade (`Intentions.tick`).
3. **Senses** every 0.35 s - `_perceive`: vision (view cone, light, line of sight, awareness that builds up),
   hearing (`noises`: footsteps, voices, shouts, screams, call-outs, gunshots...), touch (from the nervous
   system). Percepts land in `n.percepts`; `appraise_sight` turns them into feelings. Then:
   * `_unstick` frees a body found inside a block;
   * `society.update_company` runs the company meter;
   * every 2.5 s `society.observe` updates the map of places and where people were last seen.
4. **Brain** - every 1.2-2.5 s (or at once after an interrupt: attacked, a scream, a gunshot) `Brain.decide`
   scores candidate actions and switches if something is clearly better; every tick `Brain.step` runs the
   current action.

## The brain (`ai/brain.py`)

`Brain.candidates(ctx)` builds a list with `add(score, ActionClass, reason, **kwargs)`. Sections, roughly in
priority: emergencies (threats, vermin, bleeding, protectors chasing beasts), body needs (sleep, food, drink,
warmth and shelter, toilet, washing), feelings that must come out (emotes), work, building projects,
clothes, company (solitude / looking for people / calling out), intentions from memory (report, pursue,
answer a call, visit), social and leisure, stealing (weighed morally), party following, travel, wander/idle.

`Brain.decide` multiplies each score by the habit network's prediction for that action's group (`GROUPS`,
learned from how good each choice turned out), a little noise, and a cooldown penalty; then switches unless
the current action is not interruptible or the best is not clearly (by 0.25) better.

When an action ends, `Brain.finish(ctx, ok=...)` tells the habit network how it went and calls
`ctx.on_action_end(npc, action, ok)` so the map of places learns from it (see memory.md).

### Adding a behaviour

1. Write the action in `ai/actions.py` (below). Its `group` should be one of `brain.GROUPS` so habits learn.
2. Add a candidate in `Brain.candidates` with a score that compares sensibly with the others (needs are
   ~0.2-1.3, emergencies 1.4-2.5). Scale it by persona tags (`n.tags`) so people differ.
3. If it needs the world (where is X?), add a helper to `NPCManager` (the `ctx`) rather than reaching into
   other modules from the action.
4. Run `tests/test_npc_life.py` and watch the activity mix in a long run (see testing.md).

## Actions (`ai/actions.py`)

Every action subclasses `Action` and is decorated with `@register`.

```python
@register
class Stretch(Action):
    name = "stretch"; label = "stretching"; group = "leisure"
    def start(self, npc, ctx):            # return False if it can't start
        self.phase = "do"; return True
    def step(self, npc, ctx, dt):         # return "run", "done" or "fail"
        self.t += dt; npc.anim = "idle"; npc.pose = "stretch"
        return "done" if self.t > 6 else "run"
```

* Moving somewhere: call `self.go(npc, ctx, cell, near=..., run=..., max_nodes=...)` in `start` and
  `self.move(npc, ctx, dt)` each step (returns `"moving"`, `"arrived"` or `"stuck"`). Searches run over several
  ticks; the person keeps walking the old route while a new one is planned.
* Using a thing: subclass `AtAnchor` and pass `anchor={"k": kind, "p": block, "s": stand cell}`; it walks to the
  stand cell, checks they are really beside the block, then calls `on_arrive` and `perform`.
* Cleanup: override `stop(npc, ctx)` and call `super().stop(...)` (resets pose, held item, sitting, sleeping).
* Anything held (food taken out of the pocket) must be given back in `stop` if the action is cut short.
* `interruptible = False` for short actions that must finish (eating, binding a wound); emergencies still
  interrupt them through `Brain.interrupt`.

## Persona tags

`life/persona.py` `derive_tags` turns temperament genes, culture, wealth and profession into ~60 tag weights
(`outgoing`, `shy`, `loner`, `gothic`, `kind`, `lawful`, `impulsive`, `curious`...). Use them to scale scores
and choices. New tags only appear for newly created people; code must treat a missing tag as 0
(`n.tags.get("x", 0)`).

## Company and personal space (`ai/society.py`)

* `sociability(n)` (0.08-1) from tags: how much company someone enjoys.
* `Mind.company` - a social battery. Company drains it (faster for loners, for crowds of strangers; much less
  at work or at home), being alone recharges it (faster for introverts). `crowded(n)` > 0 makes people seek
  solitude (`SeekSolitude`), feel bored of company and anxious in crowds.
* `Mind.alone_t` - time without company. Past `lonely_after(n)` (a few game hours for the sociable, a day or
  more for loners) people feel lonely, look for company (`SeekCompany`: a friend's usual haunt, the tavern, the
  square), and the loud ones call out (`CallOut`, a `callout` noise other people may answer). Long loneliness
  brings sadness and, eventually, crying.
* `separate()` runs after all NPC updates: standing bodies are pushed apart to `PERSONAL` (0.78 m), people in
  conversation keep `TALKING` (1 m); two people on the move squeeze past each other (doorways, stairs).

## Emotional body language

Feelings show in the body two ways:

* every snapshot carries the strongest raw feeling (`em`), cold stress and pain; `person.js`
  `_emotionLayer` adds posture on top of whatever they are doing (slumped and head down when sad, hunched and
  trembling when afraid, fists when angry, chest out when proud, shivering when cold...);
* strong feelings become an `Emote` action (cheer, cry, despair - down on the knees, then onto all fours -
  rage, sulk), scaled by how expressive the persona is, with a cooldown.

To add an emote: add a kind to `Emote.KINDS`, a candidate in `Brain.candidates`, an animation case in
`person.js` (activity switch) and, if wanted, a face in `NPCManager._update_npc` (`face = {...}`).
