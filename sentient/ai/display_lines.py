"""Every line a person held in an NPC Display Stand's field - or someone who sees them - says: (plain, mature) pairs.

LINES[key] is a list of (plain, mature) pairs, or a dict {category: [pairs]} for lines that depend on who is speaking.
pick() chooses one: the speaker's category (category(): afraid, angry, calm, curious, shy - from their personality and
how they feel right now), the mature variant when the player accepted the 18+ notice and Strong language is on
(ai/rating.py: rougher words and rawer distress, 75 % of the time), formatted with names ({name}, {full}, {rel},
{captor}, {job} - a missing one never raises).

The rules every line here keeps: nothing sexual, ever - the field is a restraint for an unwilling captive and the
lines are fear, anger, pleading, defiance, despair, curiosity about an alien device, and the humiliation of being
put on show and stared at; no words about the shape of the body or how the cuffs hold it (the lines also reach the
conversation memory the LLM persona reads); mature means strong language (damn, hell, bastard, bloody, goddamn, for
god's sake) and rawer distress - never slurs; plain speech (no *actions*).  Only the stand's own people use these
tables (the held person, witnesses of a held person, rescuers and onlookers of the device): no other NPC system reads
them.
"""
import random

from . import rating as R

LINES = {
    # ---------------------------------------------------------------- the held person: going in, realising
    "enter": {
        "afraid": [("What- what is this?! Where am I?!", "What the hell is this?! Where am I?!"),
                   ("I can't move! Why can't I move?!", "I can't move - oh god, I can't move!"),
                   ("Please... somebody... what's happening?", "Please, please - what the hell is happening to me?"),
                   ("No, no, no - let me go! Let me go!", "No, no, no - let me go, for god's sake!")],
        "angry": [("Get me out of this thing!", "Get me out of this damned thing!"),
                  ("Who did this? Show yourself!", "Who did this? Show yourself, you coward!"),
                  ("Let go of me! Let go!", "Let go of me, you bastard!"),
                  ("You'll pay for this, whoever you are!", "Whoever did this is going to bloody pay!")],
        "calm": [("A field of light... and I'm floating in it.", "Floating. In light. This is insane."),
                 ("Stay calm. Think. What is holding me?", "Stay calm. Think, damn it. What is holding me?"),
                 ("Breathe. Just breathe. Work out where you are.", "Breathe. Work out where the hell you are.")],
        "curious": [("What kind of device is this?", "What the hell kind of device is this?"),
                    ("These cuffs... they're made of light.", "These cuffs are made of light. Light!"),
                    ("I'm floating... there's nothing under me but light.", "There's nothing holding me up but light - how?!")],
        "shy": [("No, no... not in front of everyone...", "No, no, no - not like this, not in front of everyone..."),
                ("Please don't look at me...", "Please, don't look at me... god..."),
                ("Everyone can see me up here...", "Everyone can see me up here - oh god...")]},
    "realise": [("I'm a prisoner... on display like some kind of trophy!", "I'm a prisoner - on display like a goddamn trophy!"),
                ("Somebody put me in here. Somebody did this to me!", "Somebody did this to me. Somebody is going to pay!"),
                ("I can't get out... I can't get out of this light!", "I can't get out - I can't get out of this hell!"),
                ("They've hung me up here for everyone to see...", "They've hung me up here like a damned exhibit...")],
    "sheath": [("The light... it's wrapped round me like cloth.", "The light's wrapped round me like cloth - what IS this?"),
               ("The light's closed round me... at least it covers me.", "The light's closed round me. At least it covers me.")],
    # ---------------------------------------------------------------- the held person: modes
    "struggle": [("Come on... come ON!", "Come on, you damned thing - come ON!"), ("Let... me... go!", "Let me GO, damn it!"),
                 ("Ngh- it won't give!", "Ngh- it won't bloody give!"), ("I'll break these cuffs if it kills me!", "I'll rip these cuffs off if it kills me!"),
                 ("Give, give, GIVE!", "Give, you bastard thing, GIVE!"), ("It has to break sometime!", "It has to break sometime - it has to!")],
    "panic": [("HELP! HELP ME!", "HELP! SOMEBODY, FOR GOD'S SAKE!"), ("Get me out! Get me OUT!", "Get me out! Get me the hell OUT!"),
              ("I can't breathe- I can't-", "I can't breathe - oh god, I can't-"), ("No no no no no!", "No, no, no - please, no!"),
              ("Somebody, please! Please!", "Somebody, please - for the love of god!")],
    "plead_beg": [("Please... please let me down.", "Please. I'm begging you. Let me down."),
                  ("I'll do anything, just turn it off!", "I'll do anything - anything - just turn it off!"),
                  ("Why are you doing this to me?", "Why are you doing this to me? What did I ever do to you?"),
                  ("I won't tell anyone. I swear. Just let me go.", "I won't tell a soul, I swear to god. Just let me go.")],
    "plead_demand": [("Let me down. Now.", "Let me down. Now, you bastard."), ("You'll pay for this!", "You'll pay for this - I swear it!"),
                     ("Turn this thing off!", "Turn this damned thing off!"), ("Who do you think you are?!", "Who the hell do you think you are?!")],
    "plead_bargain": [("I have money. Let me go and it's yours.", "I've got money - all of it's yours, just let me go!"),
                      ("Let me down and I'll forget all this.", "Let me down and I'll forget this ever happened. I swear."),
                      ("What do you want? Just tell me!", "What the hell do you want from me? Tell me!"),
                      ("Name your price. Anything.", "Name your price, damn it. Anything!")],
    "plead_reason": [("This isn't right, and you know it.", "This is wrong. You know it's wrong."),
                     ("People will come looking for me.", "People will come looking for me - you won't get away with this."),
                     ("Let me down and we'll talk.", "Let me down and we'll talk. Like people. Please."),
                     ("Whatever you want from this, there's a better way.", "Whatever the hell you want, there's a better way than this.")],
    "call": [("Help! Can anyone hear me?!", "Help! Can anyone hear me?! For god's sake!"),
             ("Somebody! I'm trapped in this light!", "Somebody! I'm trapped in this damned light!"),
             ("Over here! Please, help!", "Over here! Please - somebody help me!"), ("Is anyone there?!", "Is anyone out there?! Anyone?!"),
             ("Get the guard! Somebody get the guard!", "Get the guard! Somebody get the damned guard!")],
    "defiant": [("Go on, stare. I'm not afraid of you.", "Go on, stare. I'm not afraid of you, you coward."),
                ("You think this breaks me? It doesn't.", "You think this breaks me? It doesn't. Not even close."),
                ("When I get out of here...", "When I get out of here, you'd better be far away."),
                ("I won't beg. Not to you.", "I won't beg. Not to you. Never."),
                ("Is this all you've got?", "Is this all you've got? Pathetic.")],
    "endure": [("Breathe... just breathe...", "Breathe. Just breathe. Don't give them anything."),
               ("It'll end. It has to end.", "It'll end. It has to bloody end."),
               ("I can bear this.", "I can bear this. I can bear this..."),
               ("One breath at a time...", "One breath at a time. Don't you break.")],
    "watch": [("These cuffs aren't metal... they're light.", "These cuffs aren't even metal. They're light. How?"),
              ("It hums... like it's alive.", "It hums like it's alive. Like it's watching me."),
              ("Those symbols on the plate - no language I know.", "Those symbols on the plate... nothing human made this."),
              ("How is it holding me up? There's nothing there.", "How the hell is it holding me up? There's nothing there!"),
              ("The light moves when I move...", "The damned light moves when I move...")],
    "talk_visitor": [("Please, you have to help me!", "Please, you have to help me - get me down!"),
                     ("Get the guard! Please!", "Get the guard - get anyone!"),
                     ("Don't just stand there!", "Don't just stand there gawking!"),
                     ("Tell my family where I am.", "Tell my family where I am. Please."),
                     ("You can see me, can't you? Help me!", "You can see me - for god's sake, help me!")],
    "talk_kin": [("{rel}! {rel}, help me!", "{rel}! Oh god, {rel}, help me!"), ("It's me! Get me out of here!", "It's me - get me the hell out of here!"),
                 ("Don't look, {rel}... just get help.", "Don't look at me like this, {rel}... just get help."),
                 ("{rel}, please - get someone!", "{rel}, please - get someone, anyone!")],
    "ashamed": [("Stop staring at me... please, stop staring!", "Stop staring at me - stop it, please!"),
                ("Don't gawp at me like I'm some exhibit...", "Don't gawp at me like I'm some damned exhibit..."),
                ("Turn around. Please.", "Turn around! Just turn the hell around!"),
                ("I'm not a thing to look at...", "I'm not some thing on a shelf for you to stare at...")],
    "sag": [("...", "..."), ("So tired of this...", "So damned tired of this..."), ("Just... let it be over.", "Just let it be over..."),
            ("I can't fight it any more...", "I can't fight it any more. God help me...")],
    "despair": [("Nobody's coming...", "Nobody's coming. Nobody's ever coming."), ("I'll be in here forever.", "I'm going to rot in here forever."),
                ("Why me...?", "Why me? Why the hell me?"), ("I'm never getting home...", "I'm never getting home. Never...")],
    "dizzy": [("Make it stop spinning...", "Make it stop spinning - I'm going to be sick..."), ("Everything's turning...", "Everything's turning... oh god..."),
              ("Stop turning me... please.", "Stop turning me, damn you!"), ("My head... the world won't stand still...", "My head - the world won't stand still...")],
    "doze": [("Mm... home...", "Mm... home..."), ("...not real... not real...", "...not real... not real..."), ("...let me sleep...", "...let me sleep...")],
    "flinch": [("Aagh!", "Aagh!"), ("You- you hit me!", "You hit me, you coward! I can't even move!"),
               ("Stop! I can't even defend myself!", "Stop it! I can't even fight back, you coward!"),
               ("Ow! Stop it!", "Ow - stop it, you bastard!")],
    # ---------------------------------------------------------------- the held person: the settings changed
    "strain_up": [("Aaah! Stop - you're pulling my arms out!", "Aaah! Stop - you'll tear my arms off!"), ("It hurts! It hurts!", "It hurts - god, it hurts!"),
                  ("No - not tighter!", "Not tighter - you monster!"), ("Stop it! It's tearing at me!", "Stop it! It's tearing at me - stop, damn you!")],
    "strain_down_thanks": [("...Thank you.", "...Thank you. I hate that I'm thanking you."), ("That's... better.", "That's better. God, that's better.")],
    "strain_down_bitter": [("Don't expect gratitude.", "Don't you dare expect gratitude."), ("That's better. Bastard.", "That's better. Bastard.")],
    "spin_up": [("Stop - stop turning me!", "Stop spinning me, damn it!"), ("The room - it's whirling!", "Everything's whirling - stop it!")],
    "spin_stop": [("It stopped... oh, thank goodness.", "It stopped. Thank god."), ("Finally... the world is still.", "Finally. The world's still.")],
    "height_up": [("No - not higher! Put me down!", "Not higher - put me down, for god's sake!"), ("If this stops I'll fall...", "If this thing fails I'll break my neck!")],
    "height_down": [("Lower... lower is better.", "Lower. Thank god..."), ("Closer to the ground... good.", "Closer to the ground. Good. Good.")],
    "color_warm": [("Red... why red? What does red mean?", "Red. Why red? What the hell does red mean?"), ("That colour - it looks like a warning.", "That colour looks like a damned warning.")],
    "color_cool": [("Blue... that's almost calming.", "Blue. Almost calming. Almost.")],
    "color_other": [("The light changed...", "The light changed. What now?"), ("What's it doing now?", "What the hell is it doing now?")],
    "glow_up": [("Too bright - I can't see!", "Too bright - you're blinding me!")],
    "veil_up_relief": [("At least they can't stare at me now...", "At least nobody can gawp at me now...")],
    "veil_up_anxious": [("I can't see out! What's out there?!", "I can't see a damn thing! What's out there?!")],
    "veil_down": [("No - they can all see me again...", "No - they're all staring at me again...")],
    "pulse_up": [("That throbbing... it's in my head...", "That throbbing - it's splitting my skull!")],
    "waist_on": [("Something's tightening round my middle!", "Something's crushing my middle!")],
    "slack_up": [("I can move a little... not enough.", "I can move a little. Not nearly enough.")],
    "settings_seen": [("What are you doing to it?", "What the hell are you doing to it?"), ("Stop touching that thing!", "Keep your hands off that thing!")],
    "controls": [("What are you doing to it? Don't touch that!", "What the hell are you doing to it? Don't touch that!"),
                 ("Please... don't make it worse.", "Please - don't make it any worse.")],
    # ---------------------------------------------------------------- the held person: people about
    "captor_near": {"afraid": [("Stay back... please stay back.", "Stay back - please, stay the hell back."),
                               ("Don't come any closer...", "Don't you come any closer...")],
                    "angry": [("Come closer. I dare you.", "Come closer, I dare you, you bastard."),
                              ("Look me in the eye, coward.", "Look me in the eye, you coward.")],
                    "calm": [("So. You came back to look at me.", "So. Come back to look at your handiwork?")]},
    "captor_leaves": {"afraid": [("Wait! Don't leave me here!", "Don't leave me here! Come back!")],
                      "angry": [("Good. Go.", "Good riddance."), ("Run along, then.", "That's right - run, coward.")],
                      "calm": [("...And now I wait.", "...And now I wait. Again.")]},
    "kin_seen": [("{rel}! {rel}, I'm here!", "{rel}! Oh god, {rel}, I'm here!"), ("{name}! Get me out of here!", "{name}! Get me out of this hell!"),
                 ("{rel}, up here! It's me!", "{rel}, up here - it's me, for god's sake!")],
    "visitor_seen": [("You! Please - help me!", "You there! Please, for god's sake, help me!"), ("Get a guard! Please!", "Get a guard - please!"),
                     ("Hey! Over here! Help!", "Hey! Over here, damn it! Help me!")],
    "fellow_seen": [("You too...? They got you too?", "They got you too? God..."), ("Can you hear me? Are you all right?", "Can you hear me? Are you hurt?")],
    "return": [("You came back...", "You came back. Of course you did."), ("How long has it been? How long?!", "How long have I been hanging here?!"),
               ("I thought everyone forgot me...", "I thought I'd been left here to rot...")],
    "rescue_hope": [("Yes - get me out!", "Yes! Get me out of here!"), ("Hurry! Please hurry!", "Hurry, for god's sake!"),
                    ("It's working - keep going!", "It's working - keep going, don't stop!")],
    "bystander_left": [("...They just walked away.", "...They just walked away. Like I'm nothing."), ("Come back! Please!", "Come back - don't just leave me!")],
    "intercede_thanks": [("Thank you, {name}... thank you for trying.", "Thank you, {name}. God, thank you for trying.")],
    # ---------------------------------------------------------------- the held person: let go
    "release": [("I- I'm out... I'm out of it.", "I'm out... I'm out of that damned thing.")],
    "release_flee": [("Get away from me!", "Get the hell away from me!"), ("Don't come near me ever again!", "Don't you ever come near me again!")],
    "release_rage": [("You'll answer for this!", "You'll pay for every minute of that!"), ("Never again. Do you hear me? Never!", "Never again, you hear me? NEVER!")],
    "release_relief": [("It's over... it's really over...", "It's over. Oh god, it's over..."), ("Thank you... I just want to go home.", "I just want to go home. Please.")],
    "release_cold": [("...We're done.", "...We're done."), ("I won't forget this.", "I won't forget this. Not ever.")],
    "release_shaken": [("I can't... I can't stand...", "I can't stand... I can't even stand..."), ("Is it really over?", "Is it really over? Is it?")],
    "rescued_thanks": [("You saved me... thank you, {name}!", "You saved me - oh god, thank you, {name}!"),
                       ("{name}... you got me out. Thank you.", "{name}, you got me out of that hell. Thank you.")],
    # ---------------------------------------------------------------- the held person: talking with the player
    "greet": {"afraid": [("Please... are you here to let me go?", "Please - tell me you're here to let me go."),
                         ("Please... get me down from here.", "Please... get me down from this damned thing.")],
              "angry": [("Oh, it's you. Come to gloat?", "Come to gloat, have you?"), ("What do you want now?", "What the hell do you want now?")],
              "calm": [("If you're not here to let me out, what do you want?", "If you're not here to let me out, what the hell do you want?")],
              "despair": [("...Are you going to leave me here forever?", "...Are you going to leave me hanging here forever?")],
              "curious": [("What is this thing? Who made it? Let me down and tell me.", "What the hell is this thing? Let me down and tell me.")],
              "shy": [("Please... don't look at me like that. Just let me down.", "Please, just... stop looking and let me down.")]},
    "reply_name": [("I'm {full}. A person - not a thing on a shelf.", "I'm {full}. A person, damn you - not a thing on a shelf.")],
    "reply_job": [("I was a {job}. Before this.", "I was a {job}. Before you did this.")],
    "reply_cant": [("I can't move! Look at me!", "I can't bloody move! Look at me!"), ("Follow you? I can't even lift a finger.", "Follow you? I can't lift a damned finger!")],
    "reply_trade": [("Trade? I can't even move my hands.", "Trade? I can't even move my hands!")],
    "reply_flirt": [("Are you serious? Let me DOWN.", "Are you out of your mind? Let me down!"), ("Not a chance. Let me go.", "Not a chance in hell. Let me go.")],
    "reply_insult": [("Says the one keeping a person in a cage.", "Says the coward keeping a person in a cage.")],
    "reply_compliment": [("Compliments? From you? Let me down.", "Spare me. Just let me down.")],
    "reply_thanks": [("For what? I'm the one hanging here.", "For what? I'm the one hanging here!")],
    "reply_bye": [("Don't leave me here!", "Don't you dare leave me here!"), ("Wait - you can't just go!", "Wait - you can't just bloody go!")],
    "reply_chat": [("I can't think about anything but this light.", "I can't think about anything but this damned light."),
                   ("Please. Just let me down.", "Please. Just let me down."), ("Why are you talking to me like this is normal?", "Why the hell are you talking like this is normal?")],
    "reply_hope": [("Then do it! Please!", "Then do it! Please, do it now!"), ("You mean it? Then let me down - now!", "You mean it? Then let me down - now, damn it!")],
    "reply_lied": [("You said you'd let me go. You lied.", "You said you'd let me go. You lied to me.")],
    # ---------------------------------------------------------------- others: witnesses, rescuers, onlookers
    "witness": {
        "close": [("{rel}! What have they done to you?!", "{rel}! What the hell have they done to you?!"), ("Let {name} go!", "Let {name} go, you monster!"),
                  ("Hold on, {rel}! I'll get help!", "Hold on, {rel} - I'll get help!")],
        "close_child": [("{rel}! {rel}!", "{rel}! {rel}!"), ("Let my {rel} go! Let them go!", "Let my {rel} go! Let them go!"),
                        ("I want my {rel}!", "I want my {rel}!")],
        "brave": [("Let them go!", "Let them go, you monster!"), ("Someone get the guard!", "Somebody get the damned guard!"), ("This is a crime!", "This is a crime!")],
        "afraid": [("Oh no... oh no...", "Oh god... oh no..."), ("What is that thing?", "What the hell is that thing?"), ("Dear me...", "Dear god...")],
        "curious": [("A field of light... how does it hold them?", "How in the world does that thing hold them up?"), ("Is that... alien?", "Is that thing even from this world?")],
        "pious": [("Unnatural... this is unnatural.", "This is an abomination."), ("Gods preserve them...", "Gods preserve them...")],
        "shy": [("I shouldn't look...", "I shouldn't look... I shouldn't...")],
        "child": [("Why is that person floating?", "Why is that person floating?"), ("Is that a ghost?", "Is that a ghost?")]},
    "witness_reply_help": [("Hold on - I'll get help!", "Hold on - I'll get you help!"), ("I'll find a guard!", "I'll find a guard, I swear!")],
    "witness_reply_afraid": [("I- I'm sorry, I can't...", "I'm sorry - I can't, I can't..."), ("I don't know how to stop it!", "I don't know how to stop the damned thing!")],
    "intercede": [("Please, let {name} go. Please.", "Please, let {name} go - I'm begging you."), ("{name} hasn't done anything to you!", "{name} never did a thing to you!"),
                  ("You can't keep {name} like this!", "You can't keep {name} like some animal!")],
    "free_start": [("Hold on! I'll get you out!", "Hold on - I'll get you out of that thing!"), ("I'm coming - stay still!", "I'm coming, damn it - hold on!")],
    "free_work": [("Come on... come on, you strange thing...", "Come on, you damned thing - let go of them!"), ("Almost... I think it's giving!", "Almost - it's giving, I swear!")],
    "free_giveup": [("I- I'm sorry!", "I'm sorry - I'm so sorry!")],
    "flashback": [("Stay away from me!", "Stay the hell away from me!"), ("Not you... not again...", "Not you. Not again. Never again.")],
    "device_curious": [("What is this thing?", "What the hell is this thing?"), ("Strange plate... it hums.", "Strange plate. It hums. I don't like it."),
                       ("Never seen anything like it.", "Never seen anything like it in my life.")],
    "device_wary": [("I don't like the look of that.", "I don't like the look of that thing."), ("Best leave that alone.", "Best leave that damned thing alone.")],
}

# a mode's thought (on a mode change, 60 % of the time)
MODE_THOUGHT = {"struggle": "If I pull hard enough, maybe it'll give.", "panic": "I can't breathe, I can't-",
                "plead": "Maybe they'll listen.", "call": "Someone has to hear me.", "defiant": "I won't give them the satisfaction.",
                "endure": "Breathe. It has to end.", "watch": "How does it even work?", "talk": "They can help me - they have to.",
                "ashamed": "They're all staring at me like I'm a thing.", "sag": "I can't fight it any more.", "despair": "Nobody is coming.",
                "dizzy": "Make it stop turning.", "doze": "Just... close my eyes..."}
FALLBACK = [("...", None)]
CATEGORIES = ("afraid", "angry", "calm", "curious", "shy")


class _Names(dict):
    """format_map's names: a missing key never raises (it reads as a plain word instead)."""
    def __missing__(self, k):
        return {"name": "you", "rel": "you", "captor": "you", "full": "someone", "job": "nobody special"}.get(k, "")


def category(n):
    """The speaker's temper for a line split by category: afraid, angry, calm, curious or shy - the strongest of
    their personality and how they feel right now."""
    if n is None:
        return "afraid"
    t, v, s = n.tags, n.values, n.stats
    e = n.mind.emotions
    sc = {"afraid": (1.0 - s.get("courage", 0.5)) * 0.6 + t.get("anxious", 0) * 0.5 + e.get("fear", 0.0) * 0.5,
          "angry": t.get("aggressive", 0) * 0.5 + t.get("proud", 0) * 0.4 + t.get("rebellious", 0) * 0.4 + e.get("anger", 0.0) * 0.5,
          "calm": t.get("calm", 0) * 0.6 + t.get("disciplined", 0) * 0.4 + s.get("willpower", 0.5) * 0.3,
          "curious": t.get("curious", 0) * 0.6 + t.get("intellectual", 0) * 0.5,
          "shy": t.get("shy", 0) * 0.7 + v.get("modesty", 0.5) * 0.3}
    return max(sc, key=sc.get)


def _mature(mgr):
    try:
        return R.mature(mgr)
    except Exception:
        return False


def pick(mgr, key, n=None, rng=None, cat=None, **fmt):
    """A line for this situation: the person's category when the key is split by one, the mature variant when the
    player accepted the 18+ notice and Strong language is on (rating.mature), formatted with names."""
    rng = rng or random
    lst = LINES.get(key) or FALLBACK
    if isinstance(lst, dict):
        lst = lst.get(cat or category(n)) or lst.get("afraid") or next(iter(lst.values()))
    line = R.choose(rng, rng.choice(lst), _mature(mgr)) or "..."
    if "{" not in line:
        return line
    names = _Names(fmt)
    if n is not None:
        names.setdefault("full", n.name)
        names.setdefault("job", (n.profession or "").replace("_", " ") or "nobody special")
    try:
        out = line.format_map(names)
    except (IndexError, ValueError, AttributeError, KeyError):
        return line
    return out[:1].upper() + out[1:] if out[:1].islower() else out      # ("love! ..." -> "Love! ...")
