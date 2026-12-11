// Your own portrait in the HUD, live (ui.js puts it in the tray's cameo): your character drawn by the shared portrait
// renderer (portrait.js) - a three-quarter bust lit as in a studio, the camera following your head so it is framed
// alike seated or standing, child or tall - at most 30 frames a second, and none while the tray is folded away
// (creative mode), left out (a narrow window) or the HUD is hidden. It breathes, blinks, shifts its weight and fidgets as
// anyone at rest does, and it shows how you are:
//
//  * your face and body follow your state (selfState: a pure function of the server's HUD message and your wellbeing,
//    the strongest feeling winning, the one shown kept against a rival only a little stronger): pain (a squeezed,
//    gritted face, hunched), bleeding badly or drowning (fear: wide eyes, tense, trembling), nausea (disgust), drink
//    (playful, then dreamy, the head swaying), cold (worried, shivering, arms in) and heat, hunger and thirst (sad),
//    tiredness (heavy eyelids), dirt (disgust), a full bladder (worried, fidgeting), out of breath (panting: fast
//    breath, the mouth working), a drawn weapon (a hard, set face), and beneath it all your mood (Thriving: happy ...
//    Miserable: in tears); asleep or out cold the eyes close and the head bows (upright, so the frame keeps your face);
//    dazed, a hand to the forehead and a sway; dead, eyes shut and the colour gone;
//  * what happens to you shows for a moment (react): a blow (a flinch, a pained face, the cameo flashes red), healing
//    (relief, a green glow), eating and drinking (a hand to the mouth), money coming in (a smile), what you say (the
//    mouth moves), the notices - a gift or a birth (happy), a death (sad), the law (worried), a discovery (surprise,
//    then curiosity), a skill (proud), a fight (angry), creative mode (playful);
//  * it glances the way you turn (your view's turns carry its eyes and head a little that way, then back to you), looks
//    up or down as you do, and at the mouse over it while the mouse is free;
//  * a thought bubble beside it shows what troubles you most (that need's or condition's icon), a sleeper's Zz or, when
//    all is well, now and then a little sun; the cameo itself frosts over in the cold, flushes in the heat, turns sickly
//    when you are sick, glistens when soaked, dims asleep, goes grey in death and pulses red when your life is in danger.
import { Portrait } from './portrait.js';
import { selfState } from './selfstate.js';
import { clamp, lerp, angleDiff } from './util.js';

const C = (v) => clamp(v);

// what happens to you, for a moment: the face (and maybe a movement), how long, how much it matters (a stronger one is
// not cut short by a weaker), what follows it
const REACT = {
  hurt: { expr: ['pain', 1], dur: 1.1, pri: 3 },
  heal: { expr: ['content', 0.9], dur: 1.6, pri: 2 },
  eat: { pose: 'bite', expr: ['content', 0.8], dur: 2.4, pri: 1, chew: true, food: true },
  drink: { pose: 'sip', expr: ['content', 0.7], dur: 2.1, pri: 1, food: true },
  money: { expr: ['happy', 0.85], dur: 1.6, pri: 1 },
  happy: { expr: ['happy', 0.95], dur: 2.6, pri: 1, em: ['joy', 0.6] },
  sad: { expr: ['sad', 0.9], dur: 3.4, pri: 2, em: ['sadness', 0.65] },
  worried: { expr: ['worried', 0.85], dur: 2.4, pri: 1, em: ['anxiety', 0.5] },
  surprised: { expr: ['surprised', 0.95], dur: 0.9, pri: 1, flinch: 0.35, next: 'curious' },
  curious: { expr: ['curious', 0.8], dur: 1.8, pri: 1, em: ['curiosity', 0.6] },
  proud: { expr: ['proud', 0.9], dur: 2.4, pri: 1, em: ['pride', 0.7] },
  angry: { expr: ['angry', 0.85], dur: 2.0, pri: 2, em: ['anger', 0.6] },
  playful: { expr: ['playful', 0.9], dur: 2.0, pri: 1 },
};
// the notices that move you (ui.notify's kinds)
const NOTICE = { gift: 'happy', birth: 'happy', animal: 'happy', death: 'sad', law: 'worried', warn: 'worried', discovery: 'surprised', town: 'curious',
  skill: 'proud', combat: 'angry', creative: 'playful' };

export class SelfView {
  // canvas: the cameo's canvas; game; el: { root (the cameo), bubble, bubbleIcon } - its effects and thought bubble
  constructor(canvas, game, el) {
    this.game = game;
    this.el = el;
    this.res = selfState({}, 1);
    this.cur = null;                 // a reaction under way: {name, t, dur}
    this.prev = null;                // the last message's numbers (what changed: hurt, healed, ate, drank, paid)
    this.flinch = 0;
    this.speakT = 0;
    this.glance = [0, 0];
    this.t = 0;
    this._yaw = null;
    this._bubble = null;
    this._sunAt = -1e9;
    this.pt = new Portrait(canvas, { mode: 'bust', fov: 20, fps: 30, track: true, screen: true, turn: 0.3, active: () => this._active(), before: (dt) => this._frame(dt) });
    this.pt.setState(this._compose());
  }

  // your look (or clothes) changed: the figure built anew, the state kept
  setApp(app) { this.pt.setApp(app); }

  // drawn only while it can be seen: the HUD up, the tray not folded away, the cameo in it
  _active() {
    const hud = this.game.ui && this.game.ui.hud;
    return !!(hud && !hud.classList.contains('hidden') && !hud.classList.contains('creative') && !hud.classList.contains('compact'));
  }

  // every HUD message: how you are now - and what has just happened (a blow, healing, a meal, a drink, money)
  update(u, wb) {
    if (!u) return;
    this.res = selfState(u, wb, this.res && this.res.s.expr[0]);
    const p = this.prev;
    if (p && u.alive !== false && p.alive !== false) {
      const dh = (p.health ?? 1) - (u.health ?? 1);
      if (dh > 0.004) this.react('hurt', C(dh * 14 + 0.35));
      else if (dh < -0.012) this.react('heal');
      if ((u.hunger ?? 1) - (p.hunger ?? 1) > 0.008) this.react('eat');
      else if ((u.thirst ?? 1) - (p.thirst ?? 1) > 0.008) this.react('drink');
      if ((u.wallet || 0) - (p.wallet || 0) > 0.004) this.react('money');
    }
    this.prev = { health: u.health, hunger: u.hunger, thirst: u.thirst, wallet: u.wallet, alive: u.alive };
    this._show();
  }

  // something happens to you: it shows for a moment (asleep, out cold or dead, only a blow gets through - as a flinch)
  react(name, k = 1) {
    const R = REACT[name];
    if (!R) return;
    if (name === 'hurt') { this.flinch = Math.max(this.flinch, k); this._fx('p-hit'); }
    if (name === 'heal') this._fx('p-heal');
    if (R.flinch) this.flinch = Math.max(this.flinch, R.flinch * k);
    if (this.res.out) return;
    const c = this.cur;
    if (c && c.t < c.dur && (REACT[c.name].pri || 1) > (R.pri || 1)) return;
    this.cur = { name, t: 0, dur: R.dur * (0.85 + 0.3 * k) };
  }

  notice(kind) { if (NOTICE[kind]) this.react(NOTICE[kind]); }

  // you said something: the mouth moves for about as long as it takes to say it
  speak(text) { this.speakT = clamp(0.8 + String(text || '').length * 0.055, 0.8, 4.5); }

  // every frame drawn: the moment's reaction runs its course, a flinch fades, the glance follows your view's turns
  _frame(dt) {
    this.t += dt;
    const c = this.cur;
    if (c) {
      c.t += dt;
      if (c.t >= c.dur) { const nx = REACT[c.name].next; this.cur = nx && !this.res.out ? { name: nx, t: 0, dur: REACT[nx].dur } : null; }
    }
    this.flinch *= Math.exp(-dt * 4.5);
    if (this.flinch < 0.01) this.flinch = 0;
    this.speakT = Math.max(0, this.speakT - dt);
    // what is in your hand: a meal or a drink eaten from the hotbar shows in the portrait's hand as it goes down
    const inv = this.game.inv, it = inv && inv.slots ? inv.slots[inv.hotbar] : null;
    const d = it && this.game.reg && this.game.reg.items ? this.game.reg.items[it.k] : null;
    if (d && d.food) { this._food = it.k; this._foodT = this.t; }
    // your view turning carries its eyes and head a little that way (the portrait faces you: a turn to your left is a
    // glance to the screen's left), then back to you; looking up or down, it looks up or down a little too
    const p = this.game.player;
    if (p && Number.isFinite(p.yaw)) {
      if (this._yaw !== null) this.glance[0] = clamp(this.glance[0] - angleDiff(this._yaw, p.yaw) * 1.5, -1, 1);
      this._yaw = p.yaw;
      this.glance[1] = lerp(this.glance[1], clamp((p.pitch || 0) * 0.8, -0.6, 0.6), 1 - Math.exp(-dt * 3));
    }
    this.glance[0] *= Math.exp(-dt * 1.6);
    this.pt.setState(this._compose());
  }

  // the portrait's state: how you are, with the moment's reaction over it
  _compose() {
    const r = this.res, st = Object.assign({}, r.s);
    const c = this.cur && REACT[this.cur.name];
    if (c && !r.out) {
      if (c.expr) st.expr = c.expr;
      if (c.em) st.em = c.em;
      if (c.anim && !st.sit) st.anim = c.anim;
      if (c.pose) st.pose = c.pose;
      if (c.chew) st.speech = 1;                                     // (chewing)
      if (c.food && this._food && this.t - this._foodT < 4) st.held = this._food;
    }
    st.flinch = this.flinch;
    if (this.speakT > 0 && !r.out) st.speech = 1;
    // drunk, the head sways; otherwise it glances where you turn and look - asleep, out cold or dead the head rests,
    // bowed a little (lifted enough that the face still shows)
    const d = r.drunk || 0;
    st.glance = r.out ? [0, 0.32] : [this.glance[0] + Math.sin(this.t * 0.9) * 0.45 * d, this.glance[1] + Math.sin(this.t * 1.3 + 1) * 0.2 * d];
    return st;
  }

  // the cameo: its looks (cold, heat, sickness, soaked, asleep, dead, danger), the thought bubble, the words when hovered
  _show() {
    const r = this.res, root = this.el && this.el.root;
    if (!root) return;
    for (const k of ['cold', 'hot', 'sick', 'wet', 'sleep', 'dead', 'danger']) root.classList.toggle('p-' + k, !!r.fx[k]);
    // the bubble: what troubles you most, a sleeper's Zz, or now and then a little sun when all is well
    let ic = null;
    const top = r.why[0];
    if (!r.fx.dead && top && (top[2] >= 0.3 || top[0] === 'sleep')) ic = top[0];
    else if (!r.fx.dead && r.mood === 'Thriving') {
      const now = performance.now();
      if (now - this._sunAt > 24000) this._sunAt = now;
      if (now - this._sunAt < 3600) ic = 'sun';
    }
    if (ic !== this._bubble) {
      this._bubble = ic;
      const b = this.el.bubble;
      b.classList.toggle('hidden', !ic);
      if (ic) {
        this.el.bubbleIcon.className = 'ri ri-' + ic;
        b.classList.toggle('happy', ic === 'sun');
        b.classList.remove('pop');
        void b.offsetWidth;
        b.classList.add('pop');
      }
    }
    const words = r.why.filter((w) => w[2] >= 0.2 && w[1] !== r.mood.toLowerCase()).slice(0, 3).map((w) => w[1]);
    const good = r.mood === 'Thriving' || r.mood === 'Content';
    const title = 'You — ' + r.mood + (words.length ? (good ? ', but ' : ': ') + words.join(', ') : '');
    if (root.title !== title) root.title = title;
  }

  // a flash on the cameo (a blow, healing), started again if it is already showing
  _fx(cls) {
    const root = this.el && this.el.root;
    if (!root) return;
    root.classList.remove(cls);
    void root.offsetWidth;
    root.classList.add(cls);
    clearTimeout(this['_t' + cls]);
    this['_t' + cls] = setTimeout(() => root.classList.remove(cls), cls === 'p-hit' ? 600 : 1300);
  }

  dispose() {
    this.pt.dispose();
    clearTimeout(this['_tp-hit']);
    clearTimeout(this['_tp-heal']);
  }
}
