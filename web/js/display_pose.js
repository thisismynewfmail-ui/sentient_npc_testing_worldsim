// The NPC Display Stand's pure maths in the browser - no imports, so person.js, display.js, displaymenu.js and Node tests
// can all use it: the settings table and its cleaning rule (identical to sentient/sim/display_cfg.py, the rounding
// rule included, so the panel shows exactly what the server keeps), the strain a setting puts on a body and the comfort
// word for it, the non-sexual pose envelope, the floating body's pose (displayPose), the turn on the server's clock
// (yawAt), the float (bobAt) and the field's throb and recovering flicker.
//
// The stand is a sci-fi stasis/restraint field for unwilling people. Its pose limits are a safety rule, not a style:
// the hip bend stays within -20..45 degrees, the tilt within 20, and the legs never spread wide - they are drawn in as
// the hips bend or the body reclines (legEff) - whatever a setting, a preset, a junk message or a struggle asks for.
//
// Sign conventions of the model (person.js; the model faces -z): shLZ < 0 / shRZ > 0 spread the arms out, hipLZ < 0 /
// hipRZ > 0 spread the legs, hipLX / hipRX > 0 swing the thighs forward, knees < 0 bend, ankles < 0 point the toes,
// spine/chest x > 0 tilt the torso toward the back, headX > 0 bows the head (person.js negates it for the joints).

// ------------------------------------------------------------------------------------------------- the settings
// key: ['f', lo, hi, default, decimals] | ['b', default] | ['c', default] | ['e', choices, default]  (display_cfg.SPEC)
export const SPEC = {
  rot: ['f', -90.0, 90.0, 10.0, 1],         // deg/s; + clockwise seen from above, - counter-clockwise, 0 still
  face: ['f', 0.0, 359.9, 180.0, 1],        // compass deg (0 north/-z, 90 east/+x); wraps: v % 360 before the clamp
  sway: ['f', 0.0, 45.0, 0.0, 1],           // deg, a slow 8 s back-and-forth when not spinning
  height: ['f', 0.30, 2.50, 0.80, 2],       // m, plate top to feet (limited by the room overhead)
  bob: ['f', 0.0, 1.0, 0.40, 2],            // gentle float, visual only
  tilt: ['f', -20.0, 20.0, 0.0, 1],         // deg; + reclines back, - leans forward (the pose envelope)
  arm: ['f', 0.0, 1.0, 0.35, 3],            // shoulder abduction 0.20 + arm * 2.40 rad
  leg: ['f', 0.0, 1.0, 0.25, 3],            // hip abduction legEff * LEG_RAD
  hip: ['f', -20.0, 45.0, 10.0, 1],         // the ankle cuffs' forward/back offset, as the hip bend it causes
  slack: ['f', 0.0, 1.0, 0.40, 2],          // how far the cuffs let limbs move
  waist: ['b', false],                      // an energy band at the waist
  cuffs: ['e', ['ring', 'band'], 'ring'],   // cuff style
  color: ['c', '#63e6ff'],                  // energy colour: cuffs, tethers, rings, plate glow
  field: ['c', '#63e6ff'],                  // field colour: the column and the sheath
  glow: ['f', 0.0, 1.0, 0.70, 2],
  veil: ['f', 0.0, 1.0, 0.15, 2],           // how frosted the column is
  pulse: ['f', 0.0, 2.0, 0.60, 2],          // Hz of the column's gentle swell - never a strobe
  sparks: ['f', 0.0, 1.0, 0.50, 2],
  hum: ['f', 0.0, 1.0, 0.50, 2],
  scan: ['b', true],
  light: ['f', 0.0, 1.0, 0.60, 2],
};
export const KEYS = Object.freeze(Object.keys(SPEC));          // SPEC order: the only keys ever looked up
const _defaults = {};
for (const k of KEYS) { const s = SPEC[k]; _defaults[k] = s[0] === 'f' ? s[3] : s[0] === 'e' ? s[2] : s[1]; }
export const DEFAULTS = Object.freeze(_defaults);
export const DEFAULT_CFG = DEFAULTS;

// built-in presets (code constants, their names reserved): applied as cleanCfg(preset, current) with the facing kept
export const BUILTIN_PRESETS = Object.freeze({
  Rest: { arm: 0.15, leg: 0.10, hip: 15.0, rot: 0.0, sway: 10.0, height: 0.6, veil: 0.2, glow: 0.5, pulse: 0.4, slack: 0.7 },
  Display: Object.assign({}, DEFAULTS),
  'Slow turn': { rot: 12.0, arm: 0.35, leg: 0.25, height: 0.9 },
  'Stasis pod': { arm: 0.10, leg: 0.05, hip: 5.0, rot: 0.0, sway: 0.0, veil: 0.7, pulse: 0.2, glow: 0.45, height: 0.5, scan: false },
  Spin: { rot: 60.0, height: 1.0 },
});
export const BUILTIN_ORDER = Object.freeze(['Rest', 'Display', 'Slow turn', 'Stasis pod', 'Spin']);

// ------------------------------------------------------------------------------------------------- constants
export const PLATE_H = 3.0 / 16.0;        // plate top above the cell's floor
export const FIELD_PAD = 0.45;            // column top above the head (or the raised hands)
export const HEAD_MARGIN = 0.15;          // headroom kept under a ceiling
export const CHILD_AGE = 18.0;
export const COOL_S = 60.0;               // clock seconds a field recovers after a rescue
export const MENU_REACH = 10.0;
export const PLACE_REACH = 16.0;
export const PRESET_MAX = 12, PRESET_NAME_MAX = 24;
export const CFG_KEYS_MAX = 32;
export const RATES = Object.freeze({ arm: 0.45, leg: 0.45, hip: 40.0, tilt: 30.0, height: 0.6, spin_acc: 1.2 });   // per real second
export const ENTER_POSE = Object.freeze({ arm: 0.15, leg: 0.05, hip: 5.0, tilt: 0.0 });
export const LEG_RAD = 0.50;              // hip abduction at leg 1 (the envelope)
export const HIP_RANGE = Object.freeze([-20.0, 45.0]), TILT_MAX = 20.0;
export const PULSE_MAX = 2.0;             // Hz; the swell is +/-22 %, never a strobe
export const KO_S = Object.freeze([12.0, 30.0]);
export const SHEATH_EXPO = 0.25;
export const BODY = Object.freeze({ sh_y: 0.82, arm: 0.44, sh_w: 0.13, leg: 0.53, hip_w: 0.06 });
export const NO_LIMIT = Object.freeze({ h: 2.5, arm: 1.0, leg: 1.0, ok: true });

const HEX = /^#[0-9a-fA-F]{6}$/;
const TAU = Math.PI * 2;

const _clamp = (v, lo = 0, hi = 1) => (v < lo ? lo : v > hi ? hi : v);
// 0..1 from anything: junk (NaN, strings, undefined) is 0, Infinity is 1
export const c01 = (v) => (typeof v === 'number' && v > 0 ? (v < 1 ? v : 1) : 0);
const own = (o, k) => o !== null && typeof o === 'object' && Object.prototype.hasOwnProperty.call(o, k);

// The one rounding rule Python and JS compute bit for bit (halves round up): floor(v * 10**d + 0.5) / 10**d.
// (Python's round() rounds halves to even and Math.round rounds them up: 0.125 would be 0.12 there, 0.13 here.)
export function roundD(v, d) { return Math.floor(v * 10 ** d + 0.5) / 10 ** d; }

// a finite number from a message, else null (booleans and strings are not numbers)
export function num(v) { return typeof v === 'number' && Number.isFinite(v) ? v : null; }

// Python's v % 360.0 for a finite float (the result takes the divisor's sign; a remainder of zero is +0)
function pyMod360(v) {
  let m = v % 360;
  if (m < 0) m += 360;
  return m === 0 ? 0 : m;
}

// Python's truthiness of a JSON value (display_cfg.strain reads waist with bool())
function truthy(v) {
  if (v === null || v === undefined) return false;
  if (typeof v === 'boolean') return v;
  if (typeof v === 'number') return v !== 0;                 // (NaN is true in Python)
  if (typeof v === 'string' || Array.isArray(v)) return v.length > 0;
  if (typeof v === 'object') return Object.keys(v).length > 0;
  return true;
}

// raw (anything) cleaned onto out (a clean cfg) in place; only the SPEC keys are looked up, in SPEC order
function apply(out, raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (const k of KEYS) {
    if (!own(raw, k)) continue;
    const v = raw[k], sp = SPEC[k];
    if (sp[0] === 'f') {
      let f = num(v);
      if (f === null) continue;
      if (k === 'face') f = pyMod360(f);
      f = _clamp(f, sp[1], sp[2]);
      out[k] = roundD(f, sp[4]);
    } else if (sp[0] === 'b') {
      if (typeof v === 'boolean') out[k] = v;
      else if (typeof v === 'number' && (v === 0 || v === 1)) out[k] = v === 1;
    } else if (sp[0] === 'c') {
      if (typeof v === 'string' && HEX.test(v)) out[k] = v.toLowerCase();
    } else if (sp[0] === 'e') {
      if (typeof v === 'string' && sp[1].includes(v)) out[k] = v;
    }
  }
  return out;
}

// {cfg, changed}: raw (a partial settings object, a preset, a tile's cfg - anything) cleaned onto base (cleaned first;
// DEFAULTS when null/undefined). Rejected values keep the base value; changed lists the keys whose value differs from
// the base, in SPEC order. Mirrors display_cfg.clean_cfg.
export function cleanCfg(raw, base = null) {
  const start = base !== null && base !== undefined ? apply(Object.assign({}, DEFAULTS), base) : Object.assign({}, DEFAULTS);
  const cfg = apply(Object.assign({}, start), raw);
  return { cfg, changed: KEYS.filter((k) => cfg[k] !== start[k]) };
}

// a preset's name as the server takes it (printable, stripped, 1..24 characters), or null - the server has the last word
export function presetName(raw) {
  if (typeof raw !== 'string') return null;
  const s = raw.trim();
  const n = [...s].length;
  if (n < 1 || n > PRESET_NAME_MAX || [...s].some((ch) => { const c = ch.codePointAt(0); return c < 32 || (c >= 127 && c < 160) || c === 0x2028 || c === 0x2029; })) return null;
  return s;
}

// ------------------------------------------------------------------------------------------------- strain, envelope
// The leg spread the ankle cuffs really allow (0..1 of LEG_RAD): drawn in as the cuffs pull the thighs forward (the
// hip bend) and as the body reclines. Mirrors display_cfg.leg_eff (junk reads as 0).
export function legEff(leg, hip, tilt) {
  let l = num(leg), h = num(hip), t = num(tilt);
  l = l === null ? 0 : _clamp(l);
  h = h === null ? 0 : _clamp(h, HIP_RANGE[0], HIP_RANGE[1]);
  t = t === null ? 0 : _clamp(t, -TILT_MAX, TILT_MAX);
  return l * (1 - 0.5 * _clamp(h / 45)) * (1 - 0.4 * _clamp(t / 20));
}

// display_cfg.envelope: [hip bend in [-20, 45], tilt in [-20, 20], the most hip abduction a leg may have (rad)]
export function envelopeMax(hip, tilt) {
  let h = num(hip), t = num(tilt);
  h = h === null ? 0 : _clamp(h, HIP_RANGE[0], HIP_RANGE[1]);
  t = t === null ? 0 : _clamp(t, -TILT_MAX, TILT_MAX);
  return [h, t, LEG_RAD * legEff(1, h, t)];
}

// The pose envelope of a set of restraint values {arm, leg, hip, tilt}: every one clamped into its range (junk: 0) and
// the leg spread the cuffs allow. displayPose never poses past it.
export function envelope(c) {
  const g = (k) => num(c && c[k]);
  const arm = c01(g('arm') ?? 0), leg = c01(g('leg') ?? 0);
  const hip = _clamp(g('hip') ?? 0, HIP_RANGE[0], HIP_RANGE[1]), tilt = _clamp(g('tilt') ?? 0, -TILT_MAX, TILT_MAX);
  return { arm, leg, hip, tilt, legEff: legEff(leg, hip, tilt) };
}

// {raw, felt, comfort}: how hard the cuffs pull on a body held at these values (arm, leg, hip, tilt, slack, waist),
// felt through the person factor pf. Mirrors display_cfg.strain.
export function strain(cfg, pf = 1.0) {
  const isObj = cfg !== null && typeof cfg === 'object' && !Array.isArray(cfg);
  const g = (k) => (isObj && own(cfg, k) ? cfg[k] : DEFAULTS[k]);
  const f = (k) => { const v = num(g(k)), sp = SPEC[k]; return v === null ? DEFAULTS[k] : _clamp(v, sp[1], sp[2]); };
  const arm = f('arm'), leg = f('leg'), hip = f('hip'), tilt = f('tilt'), slack = f('slack');
  const waist = truthy(isObj && own(cfg, 'waist') ? cfg.waist : false);
  const A = 0.20 + arm * 2.40;                                  // shoulder abduction, rad (0.20 .. 2.60)
  const L = legEff(leg, hip, tilt) * LEG_RAD;                   // hip abduction, rad (0 .. 0.50)
  const sa = _clamp((A - 1.0) / 1.6) ** 1.5;                    // arms: nothing below ~57 deg, full at 149 deg
  const sl = _clamp((L - 0.18) / 0.32) ** 1.5;                  // legs: nothing below ~10 deg, full at 29 deg
  const sh = _clamp((hip - 15.0) / 30.0) + 0.8 * _clamp(-hip / 20.0);    // hips: flexed past 15 deg, or arched back
  const st = Math.abs(tilt) / 20.0 * 0.3;
  const raw = _clamp((0.45 * sa + 0.35 * sl + 0.25 * sh + st) * (1.15 - 0.3 * slack) + (waist ? 0.05 : 0.0));
  const p = num(pf);
  const felt = _clamp(raw * (p === null ? 1.0 : p));
  return { raw, felt, comfort: 1 - felt };
}

// how hard a given strain is on this body: older, less enduring and weaker people feel it more (0.6 .. 1.8)
export function personFactor(age, endurance = 0.5, strength = 0.5) {
  const a = num(age) || 30.0;
  let e = num(endurance), s = num(strength);
  e = e === null ? 0.5 : e;
  s = s === null ? 0.5 : s;
  return _clamp((1.0 + Math.max(0.0, a - 40.0) / 60.0) * (1.2 - 0.4 * e) * (1.1 - 0.2 * s), 0.6, 1.8);
}

export const COMFORT_WORDS = Object.freeze([[0.15, 'Relaxed'], [0.35, 'Uncomfortable'], [0.60, 'Straining'], [0.85, 'Painful'], [9.0, 'Agony']]);
export function comfortWord(felt) {
  for (const [lim, w] of COMFORT_WORDS) if (felt < lim) return w;
  return 'Agony';
}
// the band of a felt strain (0 relaxed .. 4 agony): the panel's meter colour
export function comfortBand(felt) {
  for (let i = 0; i < COMFORT_WORDS.length; i++) if (felt < COMFORT_WORDS[i][0]) return i;
  return COMFORT_WORDS.length - 1;
}

// the targets the field can really reach here: cfg with arm, leg and height limited by the room (lim)
export function limited(cfg, lim) {
  const out = Object.assign({}, cfg);
  const l = lim || NO_LIMIT;
  const lv = (k, d) => { const v = num(l[k]); return v === null ? d : v; };
  out.arm = Math.min(num(cfg.arm) ?? DEFAULTS.arm, lv('arm', 1.0));
  out.leg = Math.min(num(cfg.leg) ?? DEFAULTS.leg, lv('leg', 1.0));
  out.height = Math.max(0.05, Math.min(num(cfg.height) ?? DEFAULTS.height, lv('h', 2.5)));
  return out;
}

// ------------------------------------------------------------------------------------------------- colours
// '#rrggbb' -> [r, g, b] in 0..1 (anything else: the default energy colour)
export function rgb(hex) {
  const s = typeof hex === 'string' && HEX.test(hex) ? hex : DEFAULTS.color;
  return [parseInt(s.slice(1, 3), 16) / 255, parseInt(s.slice(3, 5), 16) / 255, parseInt(s.slice(5, 7), 16) / 255];
}
// [hue deg 0..360, saturation 0..1, value 0..1]
export function hsv(hex) {
  const [r, g, b] = rgb(hex);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h;
  if (d <= 1e-9) h = 0;
  else if (mx === r) h = 60 * ((((g - b) / d) % 6) + 6) % 360;
  else if (mx === g) h = 60 * ((b - r) / d + 2);
  else h = 60 * ((r - g) / d + 4);
  return [((h % 360) + 360) % 360, mx > 0 ? d / mx : 0, mx];
}
export function hueDist(a, b) {
  const d = Math.abs(hsv(a)[0] - hsv(b)[0]) % 360;
  return Math.min(d, 360 - d);
}
// two colours mixed (t 0: a, 1: b), as '#rrggbb'
export function mixHex(a, b, t) {
  const A = rgb(a), B = rgb(b);
  const c = (i) => Math.max(0, Math.min(255, Math.round((A[i] + (B[i] - A[i]) * t) * 255))).toString(16).padStart(2, '0');
  return '#' + c(0) + c(1) + c(2);
}

// ------------------------------------------------------------------------------------------------- the turn, the float, the throb
// The field's yaw at render time on the server's clock: the newest snapshot's yaw carried on at its angular velocity
// (rad per server second) to the render clock rt - every browser draws the same yaw for the same server instant, and a
// late snapshot never makes a spin stutter. (At most a second either way: past that the snapshot is too old to trust.)
export function yawAt(yaw, w, t, rt) {
  const y = num(yaw);
  if (y === null) return 0;
  const ww = num(w), tt = num(t), r = num(rt);
  if (ww === null || tt === null || r === null) return y;
  return y + ww * _clamp(r - tt, -1, 1);
}

// the gentle float: up to 6 cm, a 3.6 s period (visual only; the height itself is the server's)
export function bobAt(now, cfg, phase = 0) {
  const b = c01(num(cfg && cfg.bob) ?? DEFAULTS.bob);
  return b * 0.06 * Math.sin((num(now) ?? 0) * TAU / 3.6 + (num(phase) ?? 0));
}

// the rate of the column's throb (Hz): it quickens with the occupant's fear, halves while they doze, never above 2 Hz
export function pulseRate(pulse, fear = 0, doze = false) {
  const p = _clamp(num(pulse) ?? DEFAULTS.pulse, 0, PULSE_MAX);
  return Math.min(PULSE_MAX, p * (1 + 0.6 * c01(fear))) * (doze ? 0.5 : 1);
}
// the throb itself: a +/-22 % swell (never a strobe) at the integrated phase
export const pulseWave = (phase) => 0.78 + 0.22 * Math.sin(phase);

// The recovering (or breaking) field's light: a smooth dim-and-recover at 1.6 Hz with at most two short dips a second
// (down to 0.3 and back, each way eased over 0.15 s) - fixed by the time and the stand, never a fresh random value per
// frame. Sampled at 60 frames a second it never changes by more than 0.25 between frames (a photosensitivity rule).
export function flickerAt(t, seed = 0) {
  const tt = num(t) ?? 0;
  const base = 0.55 + 0.45 * (0.5 + 0.5 * Math.cos(TAU * 1.6 * tt));
  // one possible dip in each half second, at a time of its own (a hash of the half second and the stand)
  const slot = Math.floor(tt * 2);
  let f = base;
  for (const k of [slot - 1, slot, slot + 1]) {            // (a dip near a slot's edge reaches into the next one)
    const hsh = hash01(k * 7919 + (seed | 0) * 104729);
    if (hsh > 0.6) continue;                              // (about three dips in five half seconds)
    const c = (k + 0.15 + 0.2 * hash01(k * 31 + seed * 17 + 5)) * 0.5;   // the dip's deepest moment in its half second
    const u = Math.abs(tt - c) / 0.15;
    if (u >= 1) continue;
    const w = 0.5 + 0.5 * Math.cos(Math.PI * u);          // eased in and out
    f = Math.min(f, base + (0.3 - base) * w);
  }
  return f;
}
function hash01(n) {
  let h = Math.imul((n | 0) ^ 0x9e3779b9, 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

// a phase of its own for each person (from the id): their float and struggle never in step with a neighbour's
export function idPhase(id) {
  let h = 0x811c9dc5;
  const s = String(id || '');
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  return ((h >>> 0) / 4294967296) * TAU;
}

// ------------------------------------------------------------------------------------------------- the pose
const OMEGA = { struggle: 6.5, panic: 13, ashamed: 3.2, plead: 2.4, call: 2.0 };                       // rad/s
const HEAD_X = { endure: 0.15, ashamed: 0.45, despair: 0.4, sag: 0.3, doze: 0.5, defiant: -0.18, plead: -0.05, limp: 0.6 };
const pick = (t, k, d) => (Object.prototype.hasOwnProperty.call(t, k) ? t[k] : d);

// the field's current values moved toward the targets at the server's own rates (junk targets are ignored)
export function approachCur(cur, tgt, dt) {
  const step = Math.max(0, Math.min(1, num(dt) ?? 0));
  for (const k of ['arm', 'leg', 'hip', 'tilt']) {
    const want = num(tgt && tgt[k]);
    if (num(cur[k]) === null) cur[k] = want ?? 0;
    if (want === null) continue;
    const r = RATES[k] * step, a = cur[k];
    cur[k] = a < want ? Math.min(want, a + r) : Math.max(want, a - r);
  }
  return cur;
}

// The floating body's pose, called by person.js after its emotion layer: the limbs as the cuffs hold them (absolute),
// the torso and head added to; person.js then smooths everything. The values come from the field's own (ramped,
// room-limited) current values in the snapshot (s.disp.cur) - this browser's panel preview overrides them while a
// slider is dragged, the cfg targets only until the first snapshot with cur - and the person's live state: struggling
// against the cuffs (sg), sagging (sa), a flinch (a jump of the flare fl), dizziness (dz), the mode's head and breath,
// trembling with fear or strain. Returns {hipsY, lean}: the hips stay at leg length above the floating feet.
export function displayPose(m, p, s, dt) {
  const B = m.B, d = (s && s.disp) || {}, cfg = m.dispCfg || DEFAULT_CFG;
  const srv = Array.isArray(d.cur) && d.cur.length === 4 && d.cur.every(Number.isFinite) ? d.cur : null;
  const tgt = m.dispPreview || (srv ? { arm: srv[0], leg: srv[1], hip: srv[2], tilt: srv[3] } : cfg);
  let cur = m.dispCur;
  if (!cur) {
    const e0 = envelope(tgt);
    cur = m.dispCur = { arm: e0.arm, leg: e0.leg, hip: e0.hip, tilt: e0.tilt, ph: idPhase(m.app && m.app.seed) + Math.random() * 0.5, fl: 0, flinch: 0 };
  }
  approachCur(cur, tgt, dt);
  const env = envelope(cur);                        // the non-sexual pose envelope: never bypassed
  const t = num(m.t) ?? 0, mode = typeof d.m === 'string' ? d.m : 'watch';
  const sg = c01(d.sg), sa = c01(d.sa), give = 0.25 + 0.75 * c01(num(cfg.slack) ?? DEFAULTS.slack);
  const fl = c01(d.fl);
  if (fl - (cur.fl || 0) > 0.35) cur.flinch = 0.45;                 // the flare jumped: a flinch
  cur.fl = fl;
  cur.flinch = Math.max(0, (cur.flinch || 0) - Math.max(0, num(dt) ?? 0));
  const fk = cur.flinch > 0 ? Math.sin((cur.flinch / 0.45) * Math.PI) : 0;
  const om = pick(OMEGA, mode, 1.6);
  const ph = num(cur.ph) ?? 0;
  const wL = Math.sin(t * om + ph), wR = Math.sin(t * om * 1.13 + ph + 2.1), wK = Math.sin(t * om * 0.87 + ph + 4.0);
  const pull = Math.min(1, (sg + fk * 0.6) * give);
  const A = 0.20 + env.arm * 2.40, L = env.legEff * LEG_RAD, hb = env.hip * Math.PI / 180, relax = 1 - env.arm;
  // arms: held out by the cuffs; a struggle pulls them in against the cuffs and bends the elbows
  p.shLZ = -(A - pull * 0.35 * Math.max(0, wL) + sa * 0.08);
  p.shRZ = A - pull * 0.35 * Math.max(0, wR) + sa * 0.08;
  p.shLX = 0.06 + 0.12 * relax + pull * 0.2 * wR;
  p.shRX = 0.06 + 0.12 * relax + pull * 0.2 * wL;
  p.shLY = 0; p.shRY = 0;
  p.elL = 0.04 + 0.18 * relax + pull * 0.9 * Math.max(0, wL);
  p.elR = 0.04 + 0.18 * relax + pull * 0.9 * Math.max(0, wR);
  p.wrL = 0; p.wrR = 0;
  // legs: the hip bend is the ankle cuffs' geometry; a struggle tugs them in and back, never wider than legEff
  const kick = pull * 0.3;
  p.hipLZ = -Math.max(0, L - kick * 0.4 * Math.max(0, wK));
  p.hipRZ = Math.max(0, L - kick * 0.4 * Math.max(0, -wK));
  p.hipLX = Math.min(0.8, hb + kick * 0.5 * wK) + sa * 0.08;
  p.hipRX = Math.min(0.8, hb - kick * 0.5 * wK) + sa * 0.08;
  p.knL = -(0.06 + Math.max(0, hb) * 0.35 + kick * 0.9 * Math.max(0, wK) + sa * 0.25);
  p.knR = -(0.06 + Math.max(0, hb) * 0.35 + kick * 0.9 * Math.max(0, -wK) + sa * 0.25);
  p.anL = p.anR = -(0.28 + sa * 0.2);
  // torso: leans back against legs drawn forward (less with the waist band), slumps forward when limp, twists in a
  // struggle; slow deep breaths while they endure
  const waist = cfg.waist === true;
  p.spineX = (num(p.spineX) ?? 0) + hb * 0.22 * (waist ? 0.35 : 1) - sa * 0.14 + (mode === 'defiant' ? 0.06 : 0);
  p.chestX = (num(p.chestX) ?? 0) - sa * 0.1 + (mode === 'panic' ? Math.sin(t * 9) * 0.03 * sg : 0)
    + (mode === 'endure' ? Math.sin(t * 1.6) * 0.025 : 0);
  p.chestY = pull * 0.25 * wR;
  p.pelvisY = pull * 0.15 * wL;
  p.pelvisZ = pull * 0.06 * wK;
  p.spineZ = 0;
  // head: hangs when limp, bowed in endurance/shame/despair, lifted in defiance, lolling when dizzy, thrashing in a
  // struggle - by roll (headZ) and nod (headX), which person.js applies whether or not a look target is set (headY acts
  // only with no look target, and the struggling are usually looking at someone)
  const hx = pick(HEAD_X, mode, 0);
  const thrash = (mode === 'struggle' || mode === 'panic') ? pull : 0;
  p.headX = (num(p.headX) ?? 0) + sa * 0.5 + hx + fk * 0.3 + thrash * 0.12 * Math.sin(t * om * 0.6 + ph);
  p.headZ = (num(p.headZ) ?? 0) + (mode === 'dizzy' ? Math.sin(t * 0.7) * 0.25 * c01(d.dz) : 0) + (pull * 0.18 + thrash * 0.15) * wK;
  if (thrash) p.headY = (num(p.headY) ?? 0) + thrash * 0.4 * Math.sin(t * om * 0.5 + ph);
  // a visible tremble (fear, or strain past half): 9 Hz through the forearms and chest
  const em = Array.isArray(s && s.em) ? s.em : null;
  const fear = em && (em[0] === 'fear' || em[0] === 'anxiety') ? c01(em[1]) : 0;
  const stn = c01(d.st);
  const tr = Math.max(fear, stn > 0.5 ? (stn - 0.5) * 1.2 : 0);
  if (tr > 0.05) { const q = Math.sin(t * 57) * 0.035 * tr; p.elL += q; p.elR -= q; p.chestX += q * 0.5; }
  return { hipsY: B.legLen, lean: 0 };
}
