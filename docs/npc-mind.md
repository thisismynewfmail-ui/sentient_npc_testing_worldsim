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
   system). Percepts land in `n.percepts`; `appraise_sight` turns them into feelings. `_watched` works out
   how watched they feel (see "Being watched" below) and the self-awareness check turns being seen
   underdressed into shame. Then:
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
the current action is not interruptible or the best is not clearly better. "Clearly" has hysteresis, so people
don't dither:

* the margin is 0.25, plus up to 0.5 more for an action started less than 8 s ago (commitment - two needs
  pulling against each other, like the cold and shame, take turns slowly instead of every second);
* an action whose candidate isn't offered this round keeps 75 % of the score it was chosen with
  (`Brain.cur_score0`) instead of counting as zero;
* candidate generators must not flip a coin per think - choose by time spells or stick with what is running
  (see `NPCManager._counter_spell`: shopkeepers used to shuttle between counter and bench every second);
* an interrupt (a scream, a gunshot, a blow) forces a fresh decision, but only something urgent (1.5+) replaces
  an action that can't be dropped, and only something clearly better replaces one that can.

`tests/test_npc_awareness.py` counts quick A-B-A switches over a town-hour; keep it low when adding behaviours.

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

## Feelings (`life/mind.py`)

Emotions are numbers 0..1 in `Mind.emotions`, each contribution remembered with its source and reason
(`Mind.sources`, so a person can say why they feel something). Five rules keep them believable and in
keeping with who the person is:

* **Temperament** - `Mind.set_persona(temper, tags, values)` (called when the NPC is built) sets a
  reactivity per emotion (`Mind.react`: good feelings scale with extraversion, bad ones with neuroticism,
  shame and embarrassment with modesty and shyness, anger with aggression...) and a few resting levels
  (`Mind.baseline`: a calm or cheerful person drifts back to a little contentment, an anxious one keeps a
  little worry). The same event moves a shy, modest person far more than a bold one.
* **Saturation** - `feel(emo, amount)` adds `amount * (1 - current)^1.3`: the stronger a feeling already is,
  the less more of the same adds.
* **Habituation, for good things only** - joy, affection, pride, surprise... from the same cause (emotion and
  reason) wear off when they keep coming: each dose is divided by how much of it arrived in the last minute
  or so (`Mind._habit`, on the mind's own clock). Bad feelings do not habituate: a gun that stays pointed
  keeps someone afraid, days alone keep deepening loneliness.
* **Opposites** - `OPPOSE` lists what each feeling pushes down (shame -> joy, pride, contentment, affection;
  fear -> joy, contentment, curiosity; joy -> sadness, loneliness, boredom...). A new feeling damps its
  opposites at once, and in `Mind.decay` every feeling above 0.15 keeps pressing on its opposites for as
  long as it lasts - shame that won't go away keeps joy and affection down until the person changes
  something (gets dressed, gets away, is comforted).
* **Balance** - `Mind._balance`: the strongest good feeling can't exceed `1 - 0.75 x` the strongest bad one
  (and bad ones are capped more gently by good ones; grief is never trimmed). Nobody is mortified and
  delighted at the same moment.

Use `feel()` for events (something happened) and `Mind.approach(emo, level, rate)` for feelings that belong to
a situation: they rise toward the level the situation calls for (times the person's reactivity) and no
further, then fade by decay once things change. Shame and embarrassment at being seen underdressed work this
way: the level comes from how bare they are, how many eyes are on them and their modesty.

## Being watched (`NPCManager._watched`)

Every NPC keeps `n.d["aware"]` - how aware they are of each person and creature around (built up by their own
sight checks, lost when out of range). `_watched` turns everybody else's awareness **of this person** into
`n.watched` (0..1): each pair of eyes counts by how aware its owner is of them, how close they are, and
whether the person has noticed being looked at (they can see the watcher, or the watcher is right beside
them). The player counts the same way, from the player's own view cone and line of sight (`n.p_seen`).
`n.watched_str` counts only outsiders (not family or a partner) - what matters at home - and
`n.watched_by` lists the strongest watchers.

Modesty runs on it: shame and embarrassment rise with `watched` (anyone looking, NPC or player),
`shame_pressure` sends people to `Hide` when they are seen underdressed, and `Hide` moves on if someone keeps
staring at the hiding place. Unobserved, an underdressed person feels only a little uneasy. The F10 overlay
shows it as `AWARE nn% seen by ...` (and `SEES YOU` for their awareness of the player).

## Hiding, getting dressed, and ignoring the player

* `PutOn` - underdressed with clothes in their pockets: they put them on where they stand, before anything
  else (it outranks hiding and warming up).
* `Hide` (shame) - goes home to get dressed if their wardrobe has clothes (`dress_spot`), else to a bath or
  bedroom no outsider can see, else the nearest spot out of everybody's sight (`safe_spot`). Found again
  (watched for over a second) they move on to somewhere new - never a spot they were found in - and with
  nowhere left to hide they run from the eyes on them (`flee_spot`). It ends when they are dressed, when the
  feeling has passed, or when a body need outweighs it (`Hide.pressing`: the brain doesn't start hiding just
  before the point where hiding gives up, so the two can't alternate). Body needs also lower the hide score
  gradually, so a freezing person warms up first.
* `cover_up` / `change_outfit` only tell clients about a look when the outfit really changed - every
  `npc_look` rebuilds the model in the browser (a stream of identical ones made people shake in place).
* Underdressed and minding it (`exposed` in `Brain.candidates`: exposure above 0.25 and modesty above 0.25),
  people keep away from others even when nobody happens to be looking: no chats, no looking for company or
  calling out, no visits, outings, trips or investigating noises.
* The player comes second to fear, shame, fleeing, fighting and pressing needs: `wont_stop_for_player(n)`.
  Then pressing E gets a brush-off line ("Don't look at me!") instead of the 15 s stop-and-face, chat gets a
  word over the shoulder, a conversation already under way releases them, and they don't start small talk
  with anyone (nor do other people start it with them).

## Capsules and being dazed

In creative mode the player can catch a person in a capsule (`NPCManager.capture`): they leave the world with
index state `"capsule"` - not activated, not simulated in the background, no time passing for them - and are
listed in `player.capsules`. Set down again (`release_capsule`) they come out `Disoriented`: a hand to the head
(`dizzy`), a few unsteady steps (never off a ledge), a long look around, surprise and a little fear, and an
`uncanny` memory of being pulled into the dark. `check_capsules` keeps the canister and the index in step on
join.

## Pausing an NPC's meters (admin)

The admin panel's **Pause meters** box (next to God mode) sets `n.d["paused"]`: `NPCManager._hold_meters`
then stops time wearing that person's meters down - hunger, thirst, bladder, energy, hygiene, the
psychological needs, the company meter - while still letting them get better (eating, drinking, sleep, a good
talk). It is not God mode: no protection, no healing, no feelings about it (they don't know).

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
