# Developer documentation

How the simulation is put together and how to extend it without breaking what is there. Start with
the architecture page, then read the page for the system you want to change.

| Page | What it covers |
|------|----------------|
| [architecture.md](architecture.md) | Processes and threads, the 20 Hz game tick, the lock, subsystems and their hooks, how the browser is fed |
| [npc-mind.md](npc-mind.md) | How a person thinks: senses, needs, emotions, the brain, actions, company and personal space, emotional body language; captivity, the collar, the NPC Display Stand (a person held in its field, the people who see them, its safety rules), trauma and the 18+ rating |
| [memory.md](memory.md) | Episodic memory (sketch vectors), the map of places, intentions; adding memory kinds and using recall |
| [society.md](society.md) | Conversations, news and gossip, trade between people, crime reporting and guards, player chat and the LLM |
| [body.md](body.md) | The body model: heat balance, hunger and thirst, wounds and bleeding, consciousness, death |
| [navigation.md](navigation.md) | Walkable cells, the incremental path search and its budget, the mover (doors, hops, drops), rules for new block shapes |
| [worldgen.md](worldgen.md) | World generation: generation versions, the world map (rivers, biomes, sites), the history (lost age, hidden people, peoples, trade, stances, naming), chunks, buildings; the world options of the New World screen (terrain types and sliders, eras, settlements and sites, sizes up to 32768 and their dormant towns) |
| [wildlife.md](wildlife.md) | The species catalogue, herds, packs and flocks, senses, hunts, rest, water, safe ground, seasons, regional populations, folding far animals away, saving |
| [explorers.md](explorers.md) | Routes over the world map, seeing the land (landmarks, ore, caves, water), the explorers' guilds and their expeditions, follow-ups |
| [travel.md](travel.md) | Fast travel between visited towns: the journey's plan and time, refusals, the world living through the hours on the road, arrival, explorers on the map |
| [content.md](content.md) | Adding blocks, items, recipes, clothing, profession stations and stores, buildings |
| [building.md](building.md) | How towns decide what to build, choose a design, and how their people raise it: the construction order, reach, scaffolding, materials and substitutes, crews, the debug view |
| [client.md](client.md) | The browser: entity interpolation, the person model and skin, faces, animations and poses, lighting, debug views; the Display Stand's field, pose and panel, the 18+ notice |
| [weather.md](weather.md) | The weather and what it leaves on the ground (snow, wet ground, ice), its save; sky, clouds, haze, biome colours, snow cover, ambient particles and lamp glow |
| [persistence.md](persistence.md) | Save layout, the background save writer, keeping old saves loading |
| [testing.md](testing.md) | The test suite, what each test proves, and how to write a new one |

## Golden rules

1. **Everything in the world goes through the game thread.** HTTP handlers and WebSocket messages either
   hold `session.lock` or post to `session.inbox`. Never touch NPCs, the world or the economy from another
   thread without the lock (see architecture.md).
2. **Nothing is scripted.** People only know what they saw, heard or were told. A guard learns of a crime by
   seeing it, being told in person, or a telephone call from someone who carries one. When you add a
   behaviour, give it a physical cause (a percept, a memory, a need) and a physical effect (an action the
   body carries out).
3. **Old saves must keep loading.** New fields get defaults on load (`d.get("x", default)`), never assume a
   key exists in saved data. See persistence.md.
4. **Keep the tick cheap.** The whole world gets 50 ms per tick. Long work (path searches) is spread over
   ticks with a budget; slow work (LLM calls, chunk generation, file writing) runs on other threads and
   reports back through the inbox. Run `tests/test_npc_life.py` and watch the tick times after big changes.
5. **Client and server agree on collision.** If you add a block shape, update both `sentient/world/blocks.py`
   and `web/js/shapes.js` and run `tests/test_collision.py`.
6. **Run the tests** in testing.md before committing; add a test when you add a system.

## Adding a new page

1. Create `docs/<topic>.md`. Start with one paragraph saying what the system is for, then the files involved,
   then "How it works", then "How to extend it" with a short checklist, then "Pitfalls".
2. Add a row for it in the table above.
3. Link to the code by path (`sentient/ai/society.py`) and name the functions and classes you describe, so the
   page can be checked against the code. Keep examples short and runnable.
4. If the page documents a rule (like the collision parity), point to the test that enforces it.
