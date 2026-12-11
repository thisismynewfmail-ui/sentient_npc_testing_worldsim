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
   * `situation.update` reads their situation (shut in? held? among others dressed alike? cornered?) - see
     "Situation and captivity" below;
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

### A dangerous animal about: the alarm, shelter, the fight

A dangerous animal in view (`Creature.hostile`: a rad hound, a night stalker, a raider, a wolf hunting a person) is
feared by how near it is and how brave the person is (`appraise_sight`, which `approach`es a level rather than piling
fear up). A rat or a scorpion on its own is vermin - shooed off with a boot (`is_vermin`) - but three or more running
together are a pack (`_perceive` marks them `pack`) and count as a danger like any other.

* **The alarm.** Whoever sees one within 20 blocks (30 when it is coming for someone, or is a raider) cries out
  ("Rad hounds! Get inside!", `NPCManager.raise_alarm`, a noise of kind `alarm`, once in 20 s per person). Everyone
  who hears it learns where it was (`lkp`), takes fright and reconsiders at once (`_heard_alarm`); a raid rings the
  town's bell (`town_alarm`): everyone in the town knows, for as long as the raid lasts. `beast_near(n)` is the
  nearest danger a person knows of - seen, or cried out about.
* **The weak get indoors** (`actions.Shelter`): home if it is near, else work, else the nearest shop, hall or temple
  (`shelter_spot`, never past the beast), to a spot a few steps in from the door so the door shuts behind them
  (`shut_doors` makes sure, and again if someone leaves it open); they bind their bites in there and stay in until
  nobody has seen it or cried out for a while. Those indoors already stay in (`Shelter(stay=True)`: no stepping out to
  the well while the raid lasts). Bitten in the street, they make for the door (`_feel`: pain from an animal) rather
  than run off anywhere; `Flee` is what is left when there is no door near (or out in the wild).
* **Guards, soldiers, hunters and the brave** (courage above 0.7, with a weapon if they have one; above 0.85 even
  without) go for it (`Fight`, which draws their weapon); guards who only heard the alarm or the bell go to where it
  was (`Investigate`). A fighter who loses heart (fear past courage) gets indoors with the rest.
* Sleepers sleep on behind their doors: nothing bites through a wall, a closed door or a window
  (`WildMind._reach_clear`), and wild animals keep out of towns (wildlife.md).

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

Sight (`_perceive`): the view cone follows where the **head** is turned (`_view_yaw`: at someone, at a noise,
or just looking about - never more than ~80 degrees off the body), and every check is a full line of sight
(`perception.raycast_visibility`, which reports "blocked" when the ray can't reach): nobody sees through a
wall or behind their back. In open ground the player and animals are seen up to `SIGHT_FAR` (90 m) in good
light, other people to `SIGHT_NEAR` (48 m). What they saw or heard last is kept in `n.d["lkp"]`
(`known_pos(n, id, max_age)`: the live position only while in view or within arm's reach, else where they
were last seen or heard), and `n.seen_last` keeps when each person was last *seen* (hearing them doesn't
count) - anyone within 2.2 m is felt and glimpsed whichever way the person faces. Gazes, pursuits, fights and
flight all aim at the known position, not the true one.

Being underdressed: `clothing.modesty_state` counts the private regions covered by nothing but underwear
(briefs, or a bra or chest wrap alone) as mostly bare, so someone in their underwear in the street is "not
properly dressed" (about 0.5) or "practically naked" (0.7) - an undershirt over trousers is ordinary dress.
Onlookers react through `appraise_exposed` (surprise, embarrassment, disgust or anger by persona, worry from
the kind, a laugh from the cheeky; `ReactTo`, `OfferClothes`, a report from sticklers), and the underdressed
look for clothes anywhere they know of (`clothes_source`: lying about, a friend right there, a clothier, home)
- a clothier sells them what actually covers them, a top and trousers in one visit if need be. Whatever the way
(lent, found, carried, bought), only clothes right for them go on: their sex and their age (`clothing.wearable`, the
shop's rule - no grown-up or flirtatious clothes on a child), and `pocket_clothes`, `cover_up`, `clothes_source`
and `spare_garment` all use that one test (`NPCManager._fits_on`), so `PutOn` never starts with nothing it may put on.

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
* `cover_up` / `change_outfit` / `outgrow` tell clients about a look whenever, and only when, the outfit really
  changed (every kind of change: work, everyday, nightwear, the winter layer) - `app_v` goes up, which is what makes
  the browser fetch the look again, and every `npc_look` rebuilds the model there (a stream of identical ones made
  people shake in place).
* Dressing never loses or doubles a garment. The wardrobe keeps a person's own clothes (its sets: work, casual,
  sleep, extra - `_own_seeds`, by garment seed); anything else they have (given, bought, found) is carried: worn,
  or in their pockets. `_put_on` dresses them in a set: what they had on that is not their own goes into their
  pockets (at their feet if those are full - `_stow`), and a garment of the set they were carrying comes out of the
  pockets as it goes on. A garment handed to someone (`spare_garment`, `give_clothes`, to a person or the player)
  leaves the giver's wardrobe for good (`_drop_from_wardrobe`), so it is never put on or handed over again; a
  receiver with full pockets puts it straight on. Their own clothes taken off them go back to the wardrobe when they
  tidy their pockets (`put_in_storage`).
* Bed and morning: everyone going to bed for the night - in the dark, or once their own bedtime has come
  (`nightwear_time`) - changes into their nightwear (`Sleep.on_arrive` -> `change_outfit("sleep")`; the day clothes
  are put away in `wardrobe["_day"]`, given or found ones into their pockets); a nap by day is taken in day clothes,
  and a nap that runs on into the night changes then (`Sleep.perform` looks every 5 s). Getting up when it is a time
  to be dressed - their own day, or the morning before their hour with the sun already up (`dress_time`) - they go
  straight back into the day's clothes (`Sleep.perform` ends with `get_dressed`: work clothes in working hours, else
  everyday ones); up in the dark of their night, they stay as they are. The two rules never both say "change" while
  someone dozes in and out of bed, so nightwear never flickers on and off. Anyone up and about in nightwear by day
  anyway (woken in the night, back from a reload) gets a `ChangeClothes` that comes before ordinary errands
  (`outfit_mismatch`); in a home with no wardrobe they change by the bed (`ChangeClothes(spot=...)`, from `dress_spot`).
* The winter layer (`wardrobe["extra"]`) goes on only where it fits the kit rules (`clothing.layer_fits`: never a
  puffer or a cap over a kimono) - both in `outfit_mismatch` and in `change_outfit("warm")`, so nobody keeps walking
  to the wardrobe for a layer they will not put on.
* Babies: a newborn wears their people's baby clothes (`clothing.newborn_outfit`: a little top, something over the
  legs and an under layer - decent by `modesty_state`), and at `clothing.BABY_AGE` grows into a small child's
  wardrobe of their people (`NPCManager.outgrow`: on activation, every 5 s of their life, and when the admin panel
  sets an age; also school clothes on someone past their age). What they had on of the old clothes stays with the
  old wardrobe; anything else stays on if it still goes, or goes into their pockets.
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
listed in `player.capsules`; their needs are kept exactly as they were (`capture` writes the real ones into the index, so
the capsule's set-down and a Display Stand give them back unchanged). Set down again (`release_capsule`) they come out `Disoriented`: a hand to the head
(`dizzy`), a few unsteady steps (never off a ledge), a long look around, surprise and a little fear, and an
`uncanny` memory of being pulled into the dark. `check_capsules` keeps the canister and the index in step on
join.

## Situation and captivity (`ai/situation.py`)

Every active person's situation is read with each look around (`situation.update`):

* **Enclosure** - a bounded flood fill (`Situations.start`, a `PathSearch` toward nowhere with `CAP` nodes)
  over the cells the path planner walks, with every door they can open (a locked door is a wall unless
  `has_key`). Running dry before `CAP` means they are shut in: a `Region` with its cells, size, locked doors,
  windows, open sky (a pit) and `breaches` - thin places in its walls that lead somewhere, with the time it
  takes to get through them by hand (`HAND`: glass, earth, wood...) or with a tool they carry (`TOOL_K`).
  Regions are shared by everyone inside and forgotten when a block near them changes
  (`NPCManager._situ_block`, `on_lock`). Fills run from their own per-tick budget (`SITU_BUDGET`), routinely
  every ~45 s and at once after anything that may have changed it (set down, a door rattled, a lock, a wall).
* **Cues** (`_appraise`) - shut in (more for a small space, more again for a locked door), the time it has gone
  on, being set down by someone (`n.d["placed"]`, from a capsule or the admin hand), a collar, a strange place
  far from home, the dark, others in the same boat saying it out loud (`alarm`), and **fellows**: two or more
  strangers right by them, seen lately, dressed exactly as they are (same garments, colours and pattern) or as
  bare - not their family, their household at home or their workmates at work.
* **Belief** `cap["b"]` (in `n.d["captive"]`, saved) rises toward the cues - faster for the anxious and
  suspicious - and fades slowly; `kind` is `captive` (someone to blame: `by`) or `trapped`; being shut in at
  home or at work without a lock counts for little. **Frantic** (belief with fear and nerves, failed tries, a
  small or dark space, against calm and courage) and **hope** (falls with every try that fails and with time)
  follow. While it lasts: fear, anxiety, anger at the captor, sadness as hope goes; a wider eye, keener ears
  and quicker looks (`perceive_mod`); ordinary life on hold (`life_on_hold` scales work, errands, visits and
  leisure down). The moment it dawns on them they say so (`LINES`), remember it and blame the captor; the
  moment they are out (`got_out`) they shout it, feel relief, remember it and mean to report the kidnapping.
* **What they do** (`Brain._captive`): `Escape` (search: try every locked door - pounding, shouting through it -
  look out of the windows, feel along the far walls; away: home, or well away from the captor), `BreakOut`
  (kick a door in, smash a window, pound through a thin wall; several people at one spot add up;
  `block_damage`), `CallForHelp` (heard far off as `help`), `Plead` (beg, demand, bargain or reason, by
  persona: `plead_style`), `Cower` (into the corner farthest from the threat; hugging themselves when there is
  none), despair (`Emote`), and following a fellow who leads (`escape_leader`). Nobody kicks a door in before
  trying it: `BreakOut` is offered once a try has failed (`cap["tries"]`) - after one for the bold, after a
  couple for anyone - and at once only in a panic (frantic above 0.45). What was just tried counts for less for
  a while, so they vary it. Shut in and believing it, they don't hide (the generic fear `Hide` is left out: it
  can't be broken off, and kept them crouched in the cell after a way had opened) - they cower instead. Cornered
  (`st["cornered"]`: danger close and nowhere to run, or a `Flee` that failed) the brave fight and the rest
  cower. Others who hear calls for help (`help_heard`) or see someone shut in come and break them out when duty,
  kindness or courage is enough (`Brain._rescue`, `rescue_target`); whoever is inside and hears them at it pushes
  from their side of the same door or wall (`escape_leader` counts a rescuer outside). A call for help carries as
  far as a scream (`perception.hear`) and each call is felt once (`_fresh_call`: a noise is heard on every look
  round for the seconds it lasts, and calls come every few seconds).

The F10 overlay shows `HELD nn% FRANTIC nn% HOPE nn%`, the size of the space and `LOCKED`, `ALIKE n`,
`CORNERED`; the F6 panel shows the same in a line.

## The NPC Collar and the chain (`NPCManager.collar_*`, `actions.Leashed`)

`collar_toggle` puts it on a grown-up (never under 18) and puts the chain in the player's hand (`p.leash`), or
takes it off (or picks a dropped chain up again). On: `n.d["collar"] = {by, t, prev}` (`prev` is what they were
doing), a memory, fear and anger by temperament, a crime witnessed (`witness`, kidnapping), and the
non-interruptible `Leashed` action. In it their mood (`leash_mood`) - comply, plead, resist, panic, fight -
changes as they tire, as time goes on and with how they feel; past `COLLAR_LEN` the chain drags them along it
(harder for those who come, softer for those who fight it). It runs straight unless something stands in the line
from collar to hand (`nav.segment_clear`: a door jamb, a corner, a fence, a tree - bending over the lip of a terrace
or a drop doesn't count: `Leashed._straight` also tries the line level at the higher end); then, as it tightens, it
pulls them round it by a path (`route`, never a detour the chain couldn't take) - at once, not after they have slid
along the inside of a wall away from the doorway it runs through - and again whenever they are caught on something.
Pulled into a step of up to a block they hop up it as a walker does (`nav.ledge_ahead`, `nav.HOP_V`). A yank
(`collar_tug`) jerks them a step or two toward the player, stumbling - the way the chain runs if it is caught round a
corner, and up a step if one is in the way. Lines by mode (`leash_line`), humiliation when watched, and
onlookers who see someone on a chain take it as a kidnapping (`_saw_collared`; guards act, and family and friends
who come to dislike the holder enough may go for them - a grudge only turns into blows from 14 up: `grudge_target`
in `Brain.candidates`; a younger child's anger comes out as a tantrum instead). `_leash_step`
drops the chain if the two end up far apart (the collar stays on; the chain trails behind them). Off
(`collar_off`): a memory, relief, an intention to report it, and a reaction of their own (`flee`, `rage`,
`relief`, `cold`); the calm ones go back to what they were doing (`_restore_activity`). Everything is saved
(`n.d["collar"]`, `player.leash`) and picked up after a reload.

Fixed to a hook (`collar_hook`): `collar["hook"] = {block, face, at, item}`. The person runs their ordinary brain
(no `Leashed`) and `_tether` holds them within `COLLAR_LEN` of `at` after each update; escapes that hit the chain
count as tries, and `Brain._captive` adds calling for help and despair for the chained. `collar_unhook` gives the
item back (first free slot) and the chain to the hand; a hook whose block is gone drops the item there.

## The NPC Display Stand (`sim/display.py`, `ai/display_mind.py`, `actions.Displayed`)

A shallow alien plate (block `display_stand`, shape `plate`; content.md) that holds one grown-up in a floating stasis
field. In creative mode J aimed at the plate with a capsule chosen puts that capsule's person in
(`DisplayStands.place_from_capsule` -> `enter`): they are activated at the field point and taken out of the canister the
moment that succeeds - never in both, whatever fails after (`_take`: the collar falls away, the sheath, the record) - and
the field refuses a child (age < 18), a stand already holding someone or still recovering, no headroom, anyone (or a
body) on the plate, more than 16 m. The body is the field's, the mind goes on:

* **Holding** (`update_held`, one early hand-off in `_update_npc_inner` after the dead check): no `body.tick` at all, so
  no meter, wound (a cut neither bleeds nor closes), organ, effect timer or age moves; a pregnancy is paused (a `paused`
  stamp; let go, `t0`/`due` move on by exactly the time held, a pregnancy begun while held only by its own span); the
  weather never reaches them. They are pinned at the field point and turned by the field (`rot`, `face`, `sway`), at the
  height and spread the room allows (`_room`: a ceiling lowers them and brings raised arms down until the hands fit, close
  walls draw the limbs in; the limits `lim` go to the panel, the values reached - `cur` - to every browser). A heavy blow
  to the head (`consciousness <= 0.25`) leaves them out cold for 12-30 s (mode `limp`). In the background they are
  `pinned`: no background life, explorer or catch-up moves them, and they come back in place.
* **The brain**: while `n.d["display"]` is set, `Brain.candidates` offers exactly one action, `Displayed` (group `safety`,
  not interruptible, `display_ok`), and `Brain.switch` refuses anything without `display_ok` - the one choke point, so no
  interrupt, scream or switch pulls them out.
* **Modes** (`DM.MODES`, chosen by `DM.mood` every 5-9 s and at once on events - a blow, the captor coming within 6 m or
  opening the stand's panel, kin first seen, a settings change, a conversation starting or ending, coming round):
  `struggle` (against the cuffs: courage, anger, rebelliousness, a new captivity; less as fatigue, hours and failed tries
  mount), `panic` (fear and nerves against calm and self-control), `plead` (the captor or a visitor near), `call` (for
  help: shouts that carry; never with the captor near), `defiant` (pride, honour, anger, willpower), `endure` (discipline,
  calm, willpower, piety), `watch` (curiosity), `talk` (a visitor within 5 m), `ashamed` (hiding their face from the
  stares - only while watched, driven by the eyes on them, never by the body), `sag` (fatigue, low energy, hope gone),
  `despair` (weeping, when hope is low - never twice within 90 s), `dizzy` (the spin), `doze` (at night, exhausted,
  nobody about); `engaged` while the player talks to them, `limp` while out cold. A mode held keeps a small edge, one tried
  lately counts for less, and short-term exertion (`rt["ex"]`) winds a struggle or a panic down. Each mode has its struggle,
  sag and eye targets (`sg`, `sa`, `ey` - the browser poses the body from them), its lines and its gaze; the gaze follows
  people as the field turns them (`aware` really changes with the yaw: `_perceive` sees through the field by `transmit`,
  dimmed by the veil and glare).
* **Feelings** (`DM.tick`, once a second): the strain of the cuffs (`display_cfg.strain` on the values the field holds,
  times the person's body factor `pf`) - discomfort and pain, fear and anxiety when it goes on, and fatigue building;
  dizziness from a spin of about 20 deg/s or more, which habituates; fear of the height by acrophobia; the colour (warm is
  alarming, cool calming for the calm, violet curious), glare, a pulse above 1.5 Hz, a heavy veil (cut off, lonely) and a
  loud hum; the stares (embarrassment by modesty, shyness and pride; anger for the proud); the captor coming close or at
  the controls; loneliness and boredom over long hours; the stasis noticed after hours ("without hunger, thirst or
  sleep"). Every why is in words that never name the body's shape.
* **Settings changes** (`DM.on_cfg_change`, gathered: on a slider's release or 1.2 s at rest): tighter cuffs are a flinch
  (`fl` 1, a burst of `sg`), fear and anger and a `strain_up` line, blamed on the captor when they saw it (and remembered
  when it hurt a lot); eased cuffs are relief (thanks or bitterness by temperament); a faster spin, a raised height for the
  acrophobic, a new colour, glare, a stronger pulse, the waist band, a lifted or lowered veil each have their feeling and
  line. A change nobody was seen making is uncanny ("the light changed by itself").
* **Captivity** (`ai/situation.py`): the field is a cue of its own (0.6 + 0.1 x felt strain, constant while held), the
  time held wears hope down, the strain and spin add to how frantic they are (`n.disp_press`), and the realisation is the
  field's ("I'm a prisoner... on display like some kind of trophy!"; memory "I was imprisoned in a column of light and put
  on show by ..."). Two people held side by side are fellows. Room enclosures are not looked for while held.
* **Others who see them** (`DM.saw_displayed`, from `_perceive` for a percept with `displayed`; at most once per 4 game
  hours per victim): surprise, then by who they are - `close` (kin, partner, friend: anger or fear, sadness), `close_child`
  (a child of the held person: fear for their parent), `child`, `pious`, `curious`, `brave`, `shy`, else `afraid` - and
  less liking and trust for the captor. It is a kidnapping they saw (`SOCIETY.witnessed`: a memory and a report by duty),
  a `scandal` memory once a game day goes round as gossip, a `witness` line, and guards go for the captor (`Fight`, or a
  pursuit if the captor is out of sight) - never for the held person. For 120 s after, `DM.witness_candidates` offers a
  look or looking away (`ReactTo`), pleading with the captor (`Intercede`: kin, friends and the kind walk up to the player
  and beg), and the existing report. `DM.rescue_candidates` (only while someone is held and their own belief is low):
  the kind, brave, dutiful and family come to free them (`FreeFromField`: pry at the plate, sparks, 6-12 s; the field fails
  and recovers for 60 s) - unless the player is within 8 m (guards come anyway); a non-guard may lose their nerve when the
  player comes close. Anyone who comes across a stand - empty or not - within 12 m with a clear line: the curious get a
  nudge to look it over (`Examine`), the cautious, anxious and pious are uneasy, and it becomes town talk (`noticed`).
* **The held person's side**: kin seen bring hope and a line toward them, visitors are spoken to (and answer, `DM.respond`:
  the brave promise help), the captor coming and leaving is noticed. Someone who stood and stared for more than 30 s and
  walked off without helping is liked less and remembered ("... saw me hanging there and just walked away"); someone who
  pleaded is thanked and remembered as a kindness.
* **Let go** (`DisplayStands.release` -> `DM.on_release`): set down awake beside the plate on a standable cell; relief;
  how they take it - `flee`, `rage`, `relief`, `cold` or `shaken` (`n.d["display_off"]`) - and what they do (dazed when the
  field broke or failed; else flee from the captor, rage at them, sink to their knees, or a moment to gather themselves);
  memories ("... held me in a column of light"), a report of the kidnapping, the belief fading, and the trauma it leaves
  (below). Every way out goes through it: the panel's Release, the person's menu, a rescuer, the stand broken or removed by
  any world edit (dazed; the stand item drops once), J on the floating person (back into a capsule, no set-down), the admin
  drag/teleport/making them a child, death (the body falls onto the plate), a damaged record.
* **Talking**: a held person always answers (`wont_stop_for_player` is None); their menu is talk,
  compliment, insult, thoughts, inventory, favourite, Release from the field, Field settings, attack. `social.template_reply`
  hands them to `DM.reply` (they can't follow, sit, dance or hug; a flirt is turned down outright; words of release are a
  promise - broken, it costs trust); the chat actions allowed are none, cry, nod and laugh. The LLM persona gets
  `DM.persona_clause`: where they are and who did it, the strain and the helplessness, "You cannot move your arms or legs,
  leave or reach anything", the only actions possible, and "Never anything sexual".

### The safety rules

The stand is a non-sexual sci-fi stasis/restraint field for unwilling, frightened people, and these rules keep it so:

* **The field never displays an undressed body.** Anyone held underdressed (clothing exposure above 0.25) is covered
  by the field's light as an opaque sheath (`d["sheath"]`, snapshot `disp.sh`; drawn with the body wherever it is), and
  `NPC.modesty_exposure()` reads 0 while held - the one choke point for percepts' `immodest`, shame and hiding, and the
  brain's exposure checks. Nobody's clothes can be changed while held (`toggle_slot` is refused), and nothing can be put in
  their hands (give, hug, flirt, touch, follow are refused by the server whatever the browser sends).
* **The pose envelope** (`display_cfg.envelope`/`leg_eff`, identical in `display_pose.js`): hip bend -20..45 degrees, tilt
  within 20, each leg at most 0.5 rad out and drawn in as the hips bend or the body reclines (`legEff`) - whatever a
  setting, preset, junk message or struggle asks for.
* **Nobody treats a held person as anything but a captive**: no attraction toward a held percept (`appraise_exposed`), no
  indecency report (`report_indecency`), no arrest (`confront` drops a pursuit of a held suspect), no grudge fight
  (`grudge_target`), no NPC conversation (`begin_conversation`), no plague in stasis; onlookers see a kidnapping.
* **Words**: the persona clause describes the restraint, the strain and the helplessness - never the shape of the body
  or which way the legs are held - and no line in `display_lines.py` names the body or anything sexual (tested).
* Adults only: the field refuses a child, and lets go of anyone made a child.

### Trauma (`ai/trauma.py`)

One record per person, `n.d["trauma"] = {"ev": [{k, by, s, t, t0, cue, open}] (8 at most), "fl", "nm", "av", "dv", "tl"}`.
**It is fed by the Display Stand alone**: an open event grows while someone is held (`TR.exposure`, made at 0.05) and is
closed with `TR.add` when they are let go (severity from the time held, the peak strain and the peak fear; events with the
same captor within a game day merge, `1 - (1-a)(1-b)`, never above 0.95; a blow while held adds a little, `TR.bump`). The
API is general (`KINDS` names other captivity forms), but the collar, the chain on a hook, being locked in and the capsule
do not feed it and their speech and behaviour are unchanged. What it does, only above thresholds and only for someone with
a record (from `DisplayStands.step` every 5 s):

* **fading** - a half-life of about three game days (`HALF`), shorter for the resilient (calm, cheerful, strong-willed),
  shorter again with loved ones about; never while still held; time in the background counts;
* **nightmares** (asleep, level above 0.3, 15 % per 5 s, at most once a half game day): a little fear, a private `dream`
  memory (never told), never waking them;
* **flashbacks** at the sight of whoever did it (s above 0.2, at most once per 10 minutes): fear and anxiety, "Not them...
  not again.", a `flashback` line now and then;
* **avoidance** (`TR.candidates` in the brain: s above 0.55 and the one who did it within 6 m): `Flee`;
* **unease near a Display Stand** (`TR.near_device`, within 10 m with a clear line);
* **the persona** (`TR.persona`, above 0.2): "Something terrible happened to you: ... It still haunts you";
* **kindness** from anyone but the one who did it eases it (`TR.kindness`, from a gift).

### The 18+ rating and Strong language (`ai/rating.py`)

The game is for adults for violence, injury and death, captivity and restraint, and psychological distress - never for
sexual content. The start menu's 18+ notice (client.md) is acknowledged once per browser and the browser says so on join
(`{t: 'join', mature}` -> `Session.mature_ack`). `rating.mature(ctx)` is that acknowledgement AND the gameplay setting
`strong_language` (Settings > Gameplay > Strong language, default on), so a player who accepted the notice can still
choose the plain lines. Every line the stand's people say - the held person and the witnesses of a held person - is a
`(plain, mature)` pair in `display_lines.py` (`DL.pick`: the mature variant 75 % of the time when on; formatting with
`{name}`, `{full}`, `{rel}`, `{captor}`, `{job}` never raises); `rating.persona_rule` (strong language, raw fear and
despair - "but never anything sexual") is appended only to a held person's persona. No other NPC system reads it.

## Pausing an NPC's meters (admin)

The admin panel's **Pause meters** box (next to God mode) sets `n.d["paused"]`: `NPCManager._hold_meters`
then stops time wearing that person's meters down - hunger, thirst, bladder, energy, hygiene, the
psychological needs, the company meter - while still letting them get better (eating, drinking, sleep, a good
talk). It is not God mode: no protection, no healing, no feelings about it (they don't know).

The other F6 switches: **God mode** for an NPC (`body.immortal`) - they are hurt like anyone but never faint,
never drop below 1 point in any part, and heal 1 point a second (`Body._immortal_tick`, `_immortal_floor`);
**No hunger/thirst** (`n.d["no_food"]`) - only those two meters are held at nothing, everything else runs; and
for a grown woman **Pregnant** with a stage (`op: pregnancy`: `body.pregnant = {father, t0, due}` set back by
the stage) - `n.preg` 0..1 drives the belly on the model (from about the fourth month), a slower walk late on,
a hand resting on the belly, and the birth at term (with an unknown father, a stranger's genes).

The dead are dead: `_death` takes the brain away, the body stays where it fell (`d["corpse"]`, also in the
index), can't be talked to, greys over `CORPSE_GREY` game days (`rot`, the `uRot` uniform on the client) and is
gone after `CORPSE_GONE`.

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
