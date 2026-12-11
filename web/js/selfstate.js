// How you are, as your live portrait shows it (selfview.js): a pure function of the server's HUD message and your
// wellbeing - the face, the body's feeling and posture, the eyelids and the breath, what troubles you most, the cameo's
// looks, the mood in a word. No page, no picture: tests/test_hud.py runs it in Node.
import { clamp } from './util.js';

const C = (v) => clamp(v);

// beneath it all, your mood (wellbeing as the tray reckons it): [from, word, face, strength, body's feeling, strength]
const MOOD = [[0.85, 'Thriving', 'happy', 0.5, 'joy', 0.3], [0.68, 'Content', 'content', 0.6, 'contentment', 0.25], [0.5, 'Getting by', 'neutral', 0.3, null, 0],
  [0.32, 'Uneasy', 'uneasy', 0.55, 'anxiety', 0.25], [0.16, 'Struggling', 'sad', 0.65, 'sadness', 0.45], [-1, 'Miserable', 'crying', 0.8, 'sadness', 0.75]];

// how you are, from the HUD message u and your wellbeing wb: { s: the portrait's state, why: [[icon, word, how much]...]
// what troubles you (most first), fx: the cameo's looks, mood: a word, out: asleep, out cold or dead }. prev: the face
// shown until now (kept unless another is clearly stronger - no flicker between two close feelings)
export function selfState(u, wb = 1, prev = null) {
  u = u || {};
  const s = { anim: 'idle', expr: ['content', 0.45], em: null, lids: 1, cold: 0, pain: 0, breath: null, sit: !!u.sitting, speech: 0, pose: null, held: null };
  const why = [], fx = {};
  const health = u.health ?? 1, pain = u.pain || 0, bleed = u.bleed || 0, breath = u.breath ?? 1, nausea = u.nausea || 0, bac = u.bac || 0;
  const temp = u.temp ?? 37, energy = u.energy ?? 1, hunger = u.hunger ?? 1, thirst = u.thirst ?? 1, hygiene = u.hygiene ?? 1;
  const bladder = u.bladder || 0, stamina = u.stamina ?? 1, wet = u.wet || 0, conscious = u.conscious ?? 1;
  const mood = MOOD.find((m) => wb >= m[0]);
  if (u.alive === false) {
    s.lids = 0; s.expr = ['neutral', 0]; s.anim = 'look_down'; s.breath = [0.3, 0]; fx.dead = true;
    return { s, why, fx, mood: 'Dead', out: true, drunk: 0 };
  }
  // what troubles you, and how much
  const add = (ic, word, k) => { if (k > 0.04) why.push([ic, word, C(k)]); };
  const cold = C((36.4 - temp) / 1.6), hot = C((temp - 37.7) / 1.3);
  add('pain', pain > 0.6 ? 'in great pain' : 'in pain', pain > 0.08 ? 0.25 + pain * 0.75 : 0);
  add('bleeding', bleed > 0.6 ? 'bleeding badly' : 'bleeding', bleed > 0.05 ? 0.4 + bleed * 0.6 : 0);
  add('air', 'out of air', breath < 0.85 ? (1 - breath) * 1.25 : 0);
  add('nausea', 'sick', nausea > 0.15 ? nausea : 0);
  add('food', hunger < 0.1 ? 'starving' : 'hungry', hunger < 0.35 ? (0.35 - hunger) / 0.35 : 0);
  add('water', thirst < 0.1 ? 'parched' : 'thirsty', thirst < 0.35 ? (0.35 - thirst) / 0.35 * 1.05 : 0);
  add('energy', energy < 0.1 ? 'exhausted' : 'tired', energy < 0.3 ? (0.3 - energy) / 0.3 : 0);
  add('cold', cold > 0.6 ? 'freezing' : 'cold', cold);
  add('hot', hot > 0.6 ? 'overheating' : 'hot', hot);
  add('bladder', 'needing the toilet', bladder > 0.7 ? (bladder - 0.7) / 0.3 : 0);
  add('hygiene', 'dirty', hygiene < 0.25 ? (0.25 - hygiene) / 0.25 * 0.8 : 0);
  add('stamina', 'out of breath', stamina < 0.2 ? (0.2 - stamina) / 0.2 * 0.7 : 0);
  add('alcohol', bac > 0.12 ? 'drunk' : 'tipsy', bac > 0.03 ? Math.min(1, bac * 5) * 0.7 : 0);
  add('wet', 'soaked', wet > 0.5 && temp < 37 ? (wet - 0.5) * 1.2 : 0);
  add('spark', 'dazed', conscious < 0.8 ? (0.8 - conscious) * 2.2 : 0);
  why.sort((a, b) => b[2] - a[2]);
  // the cameo's looks
  if (cold > 0.3) fx.cold = true;
  if (hot > 0.3) fx.hot = true;
  if (nausea > 0.35) fx.sick = true;
  if (wet > 0.5) fx.wet = true;
  if (health < 0.3) fx.danger = true;
  // asleep, out cold: the eyes shut, the head bowed, the breath slow (or shallow) - upright, the face in the frame
  if (u.sleeping || conscious < 0.3) {
    s.lids = 0; s.anim = 'look_down'; s.expr = [pain > 0.5 ? 'pain' : 'sleepy', 1];
    s.breath = u.sleeping ? [1.05, 0.024] : [1.4, 0.01];
    fx.sleep = true;
    why.unshift(u.sleeping ? ['sleep', 'asleep', 1] : ['spark', 'out cold', 1]);
    return { s, why, fx, mood: u.sleeping ? 'Asleep' : 'Out cold', out: true, drunk: 0 };
  }
  // the feelings your state brings, each [face, how strong, the body's feeling, how strong]
  const feel = [];
  if (pain > 0.12) feel.push(['pain', 0.35 + pain * 0.65, null, 0]);
  if (bleed > 0.2 || breath < 0.6) feel.push(['scared', Math.max(0.4 + bleed * 0.6, (1 - breath) * 1.2), 'fear', Math.max(bleed, 1 - breath) * 0.8]);
  if (nausea > 0.25) feel.push(['disgusted', 0.3 + nausea * 0.7, 'disgust', nausea * 0.6]);
  if (cold > 0.15) feel.push(['worried', 0.35 + cold * 0.5, null, 0]);
  if (hot > 0.2) feel.push(['uneasy', 0.3 + hot * 0.5, null, 0]);
  if (energy < 0.25) feel.push(['sleepy', 0.5 + (0.25 - energy) * 2, null, 0]);
  if (hunger < 0.2 || thirst < 0.2) feel.push(['sad', 0.45 + (0.2 - Math.min(hunger, thirst)) * 2.5, 'sadness', 0.3]);
  if (bladder > 0.85) feel.push(['worried', 0.55 + (bladder - 0.85) * 3, 'anxiety', 0.4]);
  if (hygiene < 0.12) feel.push(['disgusted', 0.42, null, 0]);
  if (bac > 0.04) feel.push([bac > 0.13 ? 'dreamy' : 'playful', 0.45 + Math.min(0.5, bac * 3), 'joy', Math.min(0.6, bac * 4)]);
  if (stamina < 0.2) feel.push(['uneasy', 0.4 + (0.2 - stamina) * 2, null, 0]);
  if (u.drawn) feel.push(['angry', 0.44, 'anger', 0.3]);
  if (conscious < 0.8) feel.push(['uneasy', 0.55 + (0.8 - conscious), 'anxiety', 0.3]);
  // the strongest wins (the one shown until now by a margin), else the mood beneath
  let best = null, bestK = 0;
  for (const f of feel) {
    const k = f[1] + (prev && f[0] === prev ? 0.08 : 0);
    if (k > bestK) { best = f; bestK = k; }
  }
  if (best && bestK >= 0.42) {
    s.expr = [best[0], C(best[1])];
    s.em = best[2] ? [best[2], C(best[3])] : mood[4] ? [mood[4], mood[5]] : null;
  } else {
    s.expr = [mood[2], mood[3]];
    s.em = mood[4] ? [mood[4], mood[5]] : null;
  }
  // the body: hunched in pain, shivering in the cold, panting when winded, unsteady when dazed
  s.pain = pain;
  s.cold = cold;
  if (stamina < 0.25) { s.breath = [3.6 + (0.25 - stamina) * 8, 0.028]; s.speech = 1; }
  if (conscious < 0.8) { s.anim = 'dizzy'; s.lids = 0.45 + conscious * 0.4; }
  else if (energy < 0.25) s.lids = 0.42 + energy * 1.6;
  else if (bac > 0.13) s.lids = 0.7;
  return { s, why, fx, mood: mood[1], out: false, drunk: C((bac - 0.04) * 6) };
}
