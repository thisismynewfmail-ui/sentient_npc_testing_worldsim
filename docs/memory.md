# Memory

File: `sentient/life/memory.py` (used through `Mind` in `life/mind.py`). Everything is saved in the person's
record and older saves (which only had a plain list of memories) load unchanged.

## Episodes - `MemoryStore`

A memory is a dict:

```text
id, t (clock seconds), kind, text (first person), who, about, where [x,y,z], place (building key or town),
tags [..], v (valence -1..1), imp (importance 0..1), src ("self" or "told:<id>"), conf (how sure, 0..1),
s (strength), n (times experienced), rt (last rehearsed), told [ids it was passed on to], core (as retold)
```

Each memory also gets a **sketch**: its tokens (kind, tags, people, place, content words) feature-hashed into
512 signed buckets and normalised - a sparse vector of ~10-25 entries. `search(text, who, kind, tags, place)`
gathers candidates from an inverted index (people, places, tags, kinds), scores them by cosine similarity
plus bonuses for the right person or kind, times importance, emotional weight and current strength, and
returns the best. Recall rehearses: recalled memories get stronger.

Strength follows a forgetting curve: it fades over game days, slower for important memories and ones lived
through several times. Experiencing the same thing again (same kind, people, place and text within a game
hour) strengthens the existing memory instead of adding a copy. When the store is full (`CAP`) the weakest,
least important memories go first.

### Using it

```python
m = npc.mind.remember(now, "witness", "I saw Tom steal bread", who=tom_id, where=pos,
                      valence=-0.6, importance=0.75, tags=["crime", "theft"], about=victim_id, place=bkey)
npc.mind.recall(who=tom_id, n=5)                      # newest first (cheap, no rehearsal)
npc.mind.recall_relevant("bread bakery", who=None, k=5, now=now)   # most relevant, rehearses
npc.mind.mem.tellable(now, listener_id)               # news worth telling this listener
```

Guidelines: write `text` in the first person, short, so it can be spoken or put in a prompt as is; put the
people in `who`/`about` (ids, not names) so recall by person works; use `tags` for anything you will search
for. Kinds in `mind.PRIVATE_KINDS` (and anything tagged `private`) are never passed on.

Big personal news (|valence| >= 0.45 and importance >= 0.45) automatically becomes an intention to tell
someone.

## Places - `PlaceMap`

`npc.mind.places` maps `kind@x,y,z` to `{k, p, s (stand cell), b (building), town, w (weight), ok, fail, t, src}`.
Kinds in use: `water`, `food`, `drink`, `clothes`, `shop:<store>`, `pantry`, `bed`, `warm`, `work`, `seat`,
`guard`, `company`, `danger`.

* People know their own town's landmarks quietly the first time they look around (`society.observe`), and
  notice new ones (a new shop becomes a `discovered` memory and maybe a `visit` intention).
* Every errand that ends teaches them: success adds weight, failure (shop empty, no way in) takes it away
  (`society.on_action_end`). Unused knowledge fades over about a week.
* Lookups prefer what they know: `find_water`, `find_vendor` call `society.known_place` first and only search
  the town when nothing they know is good enough.

Adding a place kind: learn it somewhere (in `society.landmarks` for things in towns, or in `ACT_PLACE` /
`on_action_end` for errands), then look it up with `society.known_place(mgr, npc, "kind")`.

## Intentions - `Intentions`

`npc.mind.intents` holds up to 12 `{kind, w (weight), target, about (memory id), data, t, exp}`. Weights halve
over half a game day; `add` merges the same kind and target (keeping the higher weight). Kinds in use:

| kind | made by | acted on by |
|---|---|---|
| `report` | witnessing a crime (`society.witnessed`), scaled by duty (lawful, community, kind, courage; less for friends of the culprit) | `ReportCrime` (walk to a guard, call at the guardhouse, or telephone) |
| `pursue` | a guard told of a crime (`deliver_report`, `apply_share`) | `Pursue` |
| `tell` | big personal news (`Mind.remember`) | conversations (`share` topic) |
| `visit` | noticing a new shop | `Visit` |
| `answer` | hearing someone call out | `SeekCompany` toward the voice |

Adding one: create it where the cause happens (`npc.mind.intents.add(kind, weight, now, target=..., about=...,
data=...)`), add a candidate in `Brain.candidates` that reads `m.intents.top(kind)`, and drop it
(`m.intents.drop(it)`) when done.

## Distraction

Whether something new interrupts what a person is doing follows from the brain: a new event only changes the
plan if it adds a candidate that beats the current action by a clear margin, or raises an interrupt (being
attacked, a scream, a gunshot). A cat walking by adds nothing, so someone on an errand carries on; a scream
nearby makes a guard drop everything (`Investigate` at 1.45) while a shopper only feels uneasy.
