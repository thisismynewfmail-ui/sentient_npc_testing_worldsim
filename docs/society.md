# Society: conversations, news, trade, crime and chat

Files: `sentient/ai/society.py`, `ai/social.py` (small talk, LLM prompts), `sim/npcs.py`
(`conversation_turn`, `player_talk`, `_chat_act`, `witness`, `confront`), `ai/actions.py`
(`Socialize`, `ReportCrime`, `Pursue`, `CallOut`, `SeekCompany`, `SeekSolitude`).

## People talking to people

`Socialize` walks up to someone (stopping about a metre and a half away), then calls
`NPCManager.conversation_turn` every few seconds. Each turn the speaker picks a topic:

* **from memory and intentions** - `society.topic_weights(mgr, speaker, listener)`:
  * `report` (the listener is a guard and the speaker means to report something) - very likely;
  * `share` - news from `MemoryStore.tellable` (vivid, recent, not yet told to this listener), more likely for
    outgoing people and listeners who like them;
  * `trade` - the speaker is hungry or thirsty with nothing on them and the listener can spare something;
* **small talk** - `social.choose_topic` (greeting, weather, work, compliment, joke, complaint, flirt between
  willing adults, insult...). The old "gossip" topic now uses a real memory about a third person
  (`third_party_news`) and never invents rumours.

`apply_share` decides whether the listener cares (liking the speaker, shared interests and tags, knowing the
people involved) and believes it (trust). If so the listener stores the memory marked `src: "told:<speaker>"`
with lower confidence and importance, adjusts how they feel about the people in it, and may act: a guard
starts pursuing the culprit, a new shop goes on their map. News travels on from there - each retelling keeps
the original content (`core`), never "X told me Y told me...".

`do_trade` moves a real item from one inventory to the other for real money (or free, from a generous friend).

### Adding a topic

1. Give it a weight in `topic_weights` (only when it makes sense for this pair).
2. Handle it in `conversation_turn` (say a line with `mgr.say`, apply effects, return the listener's reaction).
3. Make the effect physical or remembered: a memory for both sides, a relationship change, an item moved,
   an intention.

## Crime and the law

* `NPCManager.witness(pos, crime, culprit, victim)` - everyone awake within 24 m who can actually see the spot
  (in their view cone and line of sight - or right beside it, within 3.5 m, whichever way they face)
  feels fear or anger and calls `society.witnessed`, which stores the memory and, for people with enough sense
  of duty, a `report` intention. A guard who sees it acts at once (fights the culprit; a player gets a fine).
  The player's reputation in town drops only as far as people actually saw it.
* `ReportCrime` - the witness finds a guard: one in sight, where one was last seen, or the guardhouse (where
  they wait and call "Guard!" - a shout guards hear and come to). With a `smartphone` in their pockets they
  telephone the nearest guard instead. `deliver_report` gives the guard a memory and a `pursue` intention; a
  player culprit gets a fine (scaled by how much the guard trusts the reporter).
* `Pursue` - the guard goes after the culprit and `confront`s them (an arrest and a fight for an NPC, a
  demand to pay the fine for the player).
* Guards also patrol (`Patrol` while on duty), run toward screams and fights, and fight dangerous animals.

* Kidnapping: collaring someone (`collar_on`), leading them about on the chain in sight of others
  (`_saw_collared`: once per person seen, guards act), and - from the victim - being locked in, set down
  somewhere against their will or kept on a chain all become `kidnapping` reports (fine 150; reputation tag
  `kidnapper`). Someone who escapes or is let go means to report it themselves (`situation._freed`,
  `collar_off`). People who hear calls for help (`help` noises) remember who called (`help_heard`); guards
  run toward them like a scream, and the dutiful, kind or brave may break the person out (`Brain._rescue`).
* Public indecency: a stickler (lawful or pious) who sees someone practically naked in public reports it
  (`report_indecency`, fine 10).

There is no spawning and no shortcut: if nobody saw it and nobody told, nobody knows.

## The player's chat

People only stop for the player when nothing more pressing is going on (`NPCManager.wont_stop_for_player`):
someone hiding, fleeing, fighting, afraid, ashamed, bleeding or freezing brushes the player off ("Not now!",
"Don't look at me!") and carries on, and a conversation already under way lets them go the moment something
like that comes up.

`player_talk(n, text, conn)`:

1. The line goes into the LLM history (`n.d["chat_player"]`, last 12) and the chat log shown in the window
   (`n.d["chat_log"]`, last 80, sent with `npc_menu` so the window shows it again when reopened).
2. With an LLM: `social.llm_reply_payload` builds the persona prompt (personality, values, feelings with their
   reasons, what they wear, what the player wears, relationship, the memories most relevant to what was said)
   and asks for the `react` tool: `say`, `emotion`, `action`, `like_change`. Without one, `template_reply`
   answers by intent - and people can be talked round (asking again, "please", the player's speech skill,
   an adventurous or kind nature).
3. `stage_directions` strips `*waves*`, `(smiles)` or `[sighs]` out of the spoken text and turns them into
   actions/feelings.
4. `_chat_act` **does** what was agreed: follow (joins the party and starts following, committed for a while),
   wait here, stop following, leave, go home, give a gift (a real item moves to the player), show their wares,
   hug, shake hands, wave, nod, laugh, cry, dance, sit down, attack, flee.
5. The exchange is remembered (`chat` memory; important ones may be retold).

The chat window (`web/js/panels.js` `NPCMenu`) shows the log and a full-length live view that mirrors the
person's current animation every 100 ms, so whatever they do (waving, crying, walking off) shows there.

### Adding a chat action

1. Add it to the `action` enum in `social.TOOLS` (and, if it can come from stage directions, to `STAGE`).
2. Handle it in `NPCManager._chat_act` (release `engaged` first if the person needs to move).
3. Add a description for the log in `NPCMenu.refresh` (`did = {...}`) in `web/js/panels.js`.
4. If the template engine should be able to do it, add an intent in `social.INTENTS` and a branch in
   `template_reply`.
