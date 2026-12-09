# The body

File: `sentient/life/body.py` (`Body`), used by NPCs (`life/npc.py`) and the player (`sim/player.py`).
`Body.tick(dt, env, game_hours)` runs every tick: `dt` is in clock seconds (scaled by the admin time speed),
`game_hours` is the same span in game hours (50 clock seconds = one game hour). `env` describes the spot:
`temp_c`, `wet`, `raining`, `sheltered`, `warmth` (outfit), `near_fire`, `blanket`, `exertion`, `submerged`.

## Heat balance

Heat in (base metabolism 80 W, exertion, shivering up to 300 W, adrenaline) against heat out
(`(34 - air) * k`, where `k = 24 / (1 + 2 * outfit warmth)`, more when wet), on a body heat capacity of
about 245 kJ per degree. The body defends its core first: narrowing skin vessels cut loss by up to 40%, then
shivering (which tires: it drains energy), sweating when hot. So people feel cold (`cold_stress`, 0-1) long
before the core cools; hypothermia only comes with long, wet, windy exposure or exhaustion. `cold_stress`
drives `WarmUp`, posture (hugging themselves, shivering) and faces.

Outfit warmth is the sum of garment `warmth` values: roughly 1 for summer clothes, 1.8 for winter wear.

## Needs

Per game hour: hunger +0.028, thirst +0.04 (more when hot or working), energy -0.045 awake. Full hunger or
thirst is a warning, not death: harm builds while it lasts (`dehyd` over ~2 days, `starve` over ~8) and heals
once fed. At zero energy a person collapses (`collapsed`: unconscious, energy slowly returns).

Food and drink: `Body.consume(food)` - `nutrition * 0.035` off hunger, `hydration * 0.025` off thirst, alcohol
raises BAC (Widmark), poison raises toxins. Meals in `Eat` take up to three servings.

## Wounds

`Body.hit(part, dmg, dtype, source)` - damage per body part (`PARTS`), bleeding for cuts, piercing, gunshots
and bites, fractures for blunt hits and falls, organ damage by chance. Small wounds clot within a minute or
two; binding them (`TreatWounds`, with a bandage if carried) stops them much sooner. `bleeding()` gives the
current open bleeding. Creature attacks scale with the species (`dmg_scale`) and small animals only reach the
legs (`parts`).

## Death

`_check_death`: brain or heart trauma, blood loss over half, hypoxia, core below 28 C or above 43 C, toxins,
`starve` or `dehyd` at 1, alcohol poisoning. The NPC manager then runs `_death` (belongings to heirs, grief for
the people who loved them).

## God mode for an NPC

`Body.immortal` (the F6 God mode for an NPC; `Body.god` is the player's invulnerability): they are hurt like
anyone - wounds, pain, bleeding - but `_immortal_tick` heals every wound a point a second (blood, organs and
pain recover at a matching pace), `_immortal_floor` keeps every part at 1 point or more, organs, blood, oxygen
and temperature out of danger and consciousness up (no fainting, no knock-outs), and `_check_death` passes
them by.

## Extending

* New effect over time: add a field with a default in `__init__`, update it in `tick`, add it to `to_json`
  (and `from_json` takes any saved field), show it in `vitals()` if the inspector should see it.
* New danger: add the cause in `_check_death` and make sure the brain has a way to avoid it (a candidate
  scored by the new stress), or people will simply die of it.
* Check with a long run (`tests/test_npc_life.py`, and see testing.md for the survival harness).
