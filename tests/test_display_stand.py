"""The NPC Display Stand: a shallow alien plate that holds a person in a floating stasis field.

    python tests/test_display_stand.py [seed] [--no-browser] [--keep] [--shots=DIR]
        (about 5 minutes; part 1 needs Node.js, part 4 Playwright with Chromium - each skipped without them;
         --keep keeps the world and the screenshots, --shots=DIR copies the screenshots there)

  1. The pose maths, in Node (web/js/display_pose.js against sentient/sim/display_cfg.py): the browser and the server
     clean the settings identically (exact halves for every number of decimals, NaN and Infinity, strings and bools,
     bad colours, junk and integer-like keys, faces that wrap; 100 000 junk keys in a few milliseconds); the strain a
     person feels is the same number in both; the non-sexual pose envelope holds through 20 000 random and junk poses
     in every mode while struggling (thighs never forward past 0.88 rad, legs never further apart than the envelope);
     the pose answers the cuffs (symmetric at rest, the spread grows with the setting, hanging limp, the hip bend) and
     follows what the field really holds; the turn is continuous on the server's clock, the float stays within 6 cm,
     the throb never jumps or passes 2 Hz and the recovering field never flickers.
  2. The server: one stand in a fresh starter kit (and once in an older save, never twice); placing it (survival and
     creative) with its tile, its facing toward the player and the client tile in the edit and the chunk payload;
     J with a capsule puts the person in (floating at the field point, out of the canister, in the Displayed action,
     their needs as they were) - and every refusal leaves them in the canister; never in both the canister and the
     world, even when the mind or the room check fails on the way in; a collar falls away; stasis (no meter, wound,
     organ, effect or age moves for two game hours, a pregnancy paused and its due date moved on by the time held,
     Pause meters, a knock-out of 12-30 s) while the mind goes on; the safety rules (the sheath over anyone
     underdressed and modesty_exposure 0, no indecency, attraction, arrest, fight, grudge, conversation, clothes
     changed or anything put in their hands, a persona that never names the body's shape and ends 'Never anything
     sexual'); the mind over a run (the captivity belief, the captor, memories, fear, several modes, no despair twice
     in 90 s, speech, the snapshot block), temperaments, reactions to the settings (strain, spin, height, the captor at
     the controls); the room (walls draw the limbs in, a ceiling lowers them); walkers go round and are pushed out;
     settings, junk and rate limits, presets, reset; the people who see them (an onlooker, a guard who goes for the
     captor, the held person's child, the bystander who stares and walks off, the one who pleads, the curious who look
     a stand over); sight while turning and through the veil; conversation and the persona; the plain and mature
     lines; time held and a long absence; release and its aftermath (a report, how they take it, the trauma it
     leaves); every way out (released, broken, removed by a world edit or a block set over it, J on the occupant, the
     canister full, admin drag, teleport, made a child, death); a rescue by the townsfolk; the trauma model, fed by
     the stand alone - the collar, the chain on a hook, being locked in and the capsule feed none and behave as
     before; the background (pinned, left alone, back in place; a stand broken while they are away).
  3. Save and reload: the stand, its settings and version, the occupant floating in the same place, their frozen
     meters, belief and captor, the action, the snapshot block, the registry with its colour, the room limits and the
     sheath, an empty stand's settings, kit 4 with exactly one stand, the presets; nobody held whose stand was broken.
  4. The browser (headless Chromium, a world with two people held far from any town): the person floats and turns on
     the server's clock, the field is drawn in its colour (front, side, at night lighting them, red), the arms spread,
     the hips bend, the legs keep to the envelope, a real struggle after the cuffs are pulled tighter moves the cuffs,
     the sheath covers the underdressed, the NPC menu shows the field's light, the panel opens and sends its settings,
     J at an occupied stand changes nothing, the 18+ notice is shown, gates play and is remembered; no console errors.
"""
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

FAILS = []
X = types.SimpleNamespace()                       # the world, the session and the people the server checks share


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)
    return ok


def note(what):
    print("     " + what, flush=True)


class FakeWS:
    def __init__(self):
        self.out = []

    def send_json(self, m):
        self.out.append(json.loads(json.dumps(m)))

    def send_text(self, t):
        try:
            self.out.append(json.loads(t))
        except ValueError:
            pass

    def of(self, t):
        return [m for m in self.out if m.get("t") == t]

    def notes(self):
        return [m.get("text") or "" for m in self.out if m.get("t") == "notify"]


def join(app, around=4):
    """Join the session as a browser that accepted the 18+ notice (as tests/test_captivity.py's join, plus the flag)."""
    s = app.session
    s.stop()
    ws = FakeWS()
    conn = app.connect(ws)
    s._handle(conn, {"t": "join", "mature": True})
    w = s.world
    p = s.player
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.wait_chunk(cx + dx, cz + dz, 60)
    return s, conn, ws


# ================================================================================================== 1. Node: the pose maths
NONFIN = {"NaN": float("nan"), "Infinity": float("inf"), "-Infinity": float("-inf")}


def enc(v):
    """JSON-safe: non-finite floats as {"$num": "..."} (both sides decode them)."""
    if isinstance(v, float) and not math.isfinite(v):
        return {"$num": "NaN" if v != v else ("Infinity" if v > 0 else "-Infinity")}
    if isinstance(v, dict):
        return {k: enc(x) for k, x in v.items()}
    if isinstance(v, list):
        return [enc(x) for x in v]
    return v


def dec(v):
    if isinstance(v, dict):
        if set(v) == {"$num"}:
            return NONFIN[v["$num"]]
        return {k: dec(x) for k, x in v.items()}
    if isinstance(v, list):
        return [dec(x) for x in v]
    return v


def clean_cases(D):
    """Inputs for the clean_cfg / cleanCfg parity: random valid settings, every kind of junk for every key, out of
    range, faces that wrap, exact halves for every number of decimals (the rounding rule), junk keys and junk bases."""
    rnd = random.Random(4242)
    out = []
    keys = list(D.SPEC)
    f_keys = [k for k in keys if D.SPEC[k][0] == "f"]

    def rand_valid():
        c = {}
        for k in keys:
            if rnd.random() < 0.6:
                sp = D.SPEC[k]
                if sp[0] == "f":
                    c[k] = rnd.uniform(sp[1], sp[2])
                elif sp[0] == "b":
                    c[k] = rnd.random() < 0.5
                elif sp[0] == "c":
                    c[k] = "#%06x" % rnd.randrange(0, 0xffffff + 1) if rnd.random() < 0.7 else "#%06X" % rnd.randrange(0, 0xffffff + 1)
                else:
                    c[k] = rnd.choice(sp[1])
        return c
    for _ in range(120):
        out.append([rand_valid(), None])
    for _ in range(40):
        out.append([rand_valid(), rand_valid()])
    junk_vals = [float("nan"), float("inf"), float("-inf"), "0.5", "x", True, False, None, [], [0.5], {"x": 1}, {}, 10 ** 20, -10 ** 20,
                 10 ** 400, -10 ** 400, 1e308, -1e308, 5e-324, -0.0, 0, 1, 2, 0.0, 1.0, "#63e6ff", "#63E6FF", "#12345", "#GGGGGG", "red",
                 123, "ring", "band", "RING", "", " #63e6ff", "#63e6ff ", "#63e6ff\n"]
    for k in keys:
        for v in junk_vals:
            out.append([{k: v}, None])
    for k in f_keys:
        sp = D.SPEC[k]
        for v in (sp[1] - 1, sp[2] + 1, sp[1] - 1e9, sp[2] + 1e9, sp[1], sp[2], (sp[1] + sp[2]) / 2):
            out.append([{k: v}, None])
    for v in (-10.0, -370.0, -1e-20, -0.0, 360.0, 359.95, 359.94, 720.25, -0.05, 1e-17, 359.9499999, 359.85, -359.95, 0.05, 0.15, 0.25):
        out.append([{"face": v}, None])
    halves = {1: [0.25, 10.25, 0.05, 0.15, 0.35, 12.45, -0.25, -10.25, 44.95, -19.95, 2.5, 7.75],
              2: [0.125, 0.375, 0.005, 0.015, 0.625, 0.875, 0.995, 1.125, 0.665, 0.335, 0.405],
              3: [0.0625, 0.0005, 0.0015, 0.1235, 0.9995, 0.3125, 0.6875, 0.4445]}
    for k in f_keys:
        for v in halves[D.SPEC[k][4]]:
            out.append([{k: v}, None])
    out.append([{"1": 0.5, "07": 1, "arm": 0.9, "zzz": 3, "__proto__x": 1}, None])
    out.append([{"07": "#ff0000", "0": 1, "color": "#ff0000", "rot": 33.33}, {"rot": 5, "arm": "bad", "color": "nope"}])
    out.append([{"arm": {"arm": 0.5}, "leg": [0.5], "cfg": {"arm": 1}}, None])
    out.append([[0.5, 0.5], {"arm": 0.9}])
    out.append(["junk", "junk"])
    out.append([None, None])
    out.append([{}, {}])
    out.append([{"arm": 0.5}, []])
    out.append([{"arm": 0.5}, {"arm": float("nan"), "face": -45, "waist": 1, "scan": 0}])
    for _ in range(40):
        c = rand_valid()
        for k in list(c):
            if rnd.random() < 0.3:
                c[k] = rnd.choice(junk_vals)
        out.append([c, rand_valid() if rnd.random() < 0.5 else None])
    return out


def strain_grid():
    """arm x leg x hip x tilt x slack x waist x pf = 6 x 6 x 6 x 3 x 3 x 2 x 3, and junk."""
    grid = []
    for arm in (0.0, 0.2, 0.35, 0.6, 0.8, 1.0):
        for leg in (0.0, 0.2, 0.25, 0.5, 0.8, 1.0):
            for hip in (-20.0, -5.0, 10.0, 15.0, 30.0, 45.0):
                for tilt in (-20.0, 0.0, 20.0):
                    for slack in (0.0, 0.4, 1.0):
                        for waist in (False, True):
                            for pf in (0.6, 1.0, 1.8):
                                grid.append([{"arm": arm, "leg": leg, "hip": hip, "tilt": tilt, "slack": slack, "waist": waist}, pf])
    junk = [[{"arm": float("nan"), "leg": "x", "hip": None, "tilt": True}, 1.0], [{"arm": 5, "leg": -3, "hip": 99, "tilt": -99, "slack": 9}, 1.0],
            [{"waist": "yes"}, 1.0], [{"waist": 0}, 1.0], [{"waist": []}, 1.0], [{"waist": {}}, 1.0], [{"waist": float("nan")}, 1.0],
            [{"waist": [0]}, 1.0], [{"waist": ""}, 1.0], [{}, float("nan")], [{}, -2.0], [{}, "x"], ["junk", 1.0], [None, None], [[1, 2], 1.0]]
    return grid + junk


NODE_JS = r"""
import fs from 'node:fs';
const D = await import('./display_pose.mjs');
const NONFIN = { NaN: NaN, Infinity: Infinity, '-Infinity': -Infinity };
const dec = (v) => {
  if (Array.isArray(v)) return v.map(dec);
  if (v && typeof v === 'object') { const ks = Object.keys(v); if (ks.length === 1 && ks[0] === '$num') return NONFIN[v.$num]; const o = {}; for (const k of ks) o[k] = dec(v[k]); return o; }
  return v;
};
const IN = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = { clean: [], strain: [], env: [], R: [] };
const ok = (c, m) => out.R.push([!!c, m]);
for (const [raw, base] of dec(IN.clean)) { const r = D.cleanCfg(raw, base); out.clean.push([r.cfg, r.changed]); }
for (const [c, pf] of dec(IN.strain)) { const r = D.strain(c, pf); out.strain.push([r.raw, r.felt]); }
for (const [c] of dec(IN.strain)) {
  const c0 = c && typeof c === 'object' ? c : {};
  out.env.push([D.legEff(c0.leg, c0.hip, c0.tilt), D.envelopeMax(c0.hip, c0.tilt)]);
}
// 100 000 junk keys: only the SPEC keys are looked up
{
  const big = {}; for (let i = 0; i < 100000; i++) big['k' + i] = i; big.arm = 0.5;
  const t0 = performance.now(); const r = D.cleanCfg(big); const ms = performance.now() - t0;
  ok(ms < 5 && r.cfg.arm === 0.5, '100 000 junk keys cleaned in ' + ms.toFixed(2) + ' ms in the browser\'s code (only the known keys are looked up)');
}
// ---- the envelope in motion: 20 000 random and junk poses through displayPose for 2 s at 60 fps, every mode, sg 1
let rs = 99991;
const rnd = () => ((rs = (rs * 16807) % 2147483647) / 2147483647);
const MODES = ['struggle', 'panic', 'plead', 'call', 'defiant', 'endure', 'watch', 'talk', 'ashamed', 'sag', 'despair', 'dizzy', 'doze', 'engaged', 'limp', 'junk', '__proto__', 'constructor', 7, null];
const JUNK = [NaN, Infinity, -Infinity, 'x', '0.5', null, undefined, true, {}, [], 1e308, -1e308, 99, -99];
const rv = (lo, hi) => lo + (hi - lo) * rnd();
const pickJ = () => JUNK[Math.floor(rnd() * JUNK.length)];
const worst = { hx: -Infinity, hz: 0, bad: 0, nonfin: 0 };
const t0 = performance.now();
for (let n = 0; n < 20000; n++) {
  const junk = rnd() < 0.3;
  const cfg = D.cleanCfg({ arm: rv(-0.5, 1.5), leg: rv(-0.5, 1.5), hip: rv(-60, 120), tilt: rv(-60, 60), slack: rv(0, 1), waist: rnd() < 0.5 }).cfg;
  if (junk) for (const k of ['arm', 'leg', 'hip', 'tilt', 'slack']) if (rnd() < 0.4) cfg[k] = pickJ();
  const cur = rnd() < 0.15 ? [pickJ(), pickJ(), pickJ(), pickJ()] : [rv(-1, 2), rv(-1, 2), rv(-90, 120), rv(-60, 60)];
  const disp = { m: MODES[Math.floor(rnd() * MODES.length)], sg: junk && rnd() < 0.3 ? pickJ() : 1, sa: rnd() < 0.8 ? rnd() : pickJ(),
    fl: rnd() < 0.8 ? rnd() : pickJ(), dz: rnd(), st: rnd() < 0.9 ? rnd() : pickJ(), cur: rnd() < 0.9 ? cur : pickJ() };
  const m = { B: { legLen: 12 }, t: rnd() * 100, dispCfg: rnd() < 0.9 ? cfg : (rnd() < 0.5 ? null : { slack: 'x' }), dispPreview: rnd() < 0.1 ? { arm: pickJ(), leg: rv(0, 3), hip: rv(-100, 100), tilt: pickJ() } : null };
  const s = { disp, em: rnd() < 0.5 ? ['fear', rnd()] : (rnd() < 0.5 ? pickJ() : null) };
  for (let f = 0; f < 120; f++) {
    m.t += 1 / 60;
    if (f % 30 === 0) { disp.fl = rnd() < 0.5 ? 1 : 0; }
    const p = { chestX: 0.01, spineX: 0, headX: 0, headZ: 0 };
    D.displayPose(m, p, s, 1 / 60);
    const env = D.envelope(m.dispCur);
    const lim = env.legEff * D.LEG_RAD + 1e-9;
    if (p.hipLX > worst.hx) worst.hx = p.hipLX;
    if (p.hipRX > worst.hx) worst.hx = p.hipRX;
    const hz = Math.max(Math.abs(p.hipLZ), Math.abs(p.hipRZ));
    if (hz - (lim - 1e-9) > worst.hz) worst.hz = hz - (lim - 1e-9);
    if (hz > lim || p.hipLX > 0.88 + 1e-12 || p.hipRX > 0.88 + 1e-12 || !(env.hip >= -20 && env.hip <= 45) || !(env.tilt >= -20 && env.tilt <= 20)) worst.bad++;
    for (const k in p) if (typeof p[k] !== 'number' || !Number.isFinite(p[k])) { worst.nonfin++; break; }
  }
}
const ms = performance.now() - t0;
ok(worst.bad === 0, 'the non-sexual pose envelope holds through 20 000 random and junk poses, 2 s each at 60 fps, every mode, struggling (sg 1): ' + worst.bad + ' frames past it (widest hip X ' + worst.hx.toFixed(4) + ', hip Z over its limit by at most ' + worst.hz.toExponential(2) + '; ' + (ms / 1000).toFixed(1) + ' s)');
ok(worst.hx <= 0.88 + 1e-12, 'the thighs never swing forward past 0.88 rad (' + worst.hx.toFixed(4) + ')');
ok(worst.nonfin === 0, 'every pose value finite, whatever the junk (' + worst.nonfin + ' frames not)');
// ---- the pose on a fake model
const pose = (cfg, disp, steps = 400, em = null) => {
  const m = { B: { legLen: 12 }, t: 3.3, dispCfg: D.cleanCfg(cfg).cfg };
  let p = null;
  for (let i = 0; i < steps; i++) { m.t += 1 / 60; p = { chestX: 0, spineX: 0, headX: 0, headZ: 0 }; D.displayPose(m, p, { disp, em }, 1 / 60); }
  return { p, m };
};
{
  const { p } = pose({ arm: 0.4, leg: 0.6, hip: 0, tilt: 0 }, { m: 'watch', sg: 0, sa: 0, fl: 0 });
  ok(Math.abs(p.shLZ + p.shRZ) < 1e-12 && Math.abs(p.hipLZ + p.hipRZ) < 1e-12, 'at rest (sg 0) the arms and legs are symmetric (shLZ ' + p.shLZ.toFixed(4) + ' / shRZ ' + p.shRZ.toFixed(4) + ', hipLZ ' + p.hipLZ.toFixed(4) + ' / hipRZ ' + p.hipRZ.toFixed(4) + ')');
  let prev = -1, mono = true;
  for (let a = 0; a <= 1.0001; a += 0.1) { const r = pose({ arm: a }, { m: 'watch', sg: 0, sa: 0, fl: 0, cur: [a, 0.25, 10, 0] }, 2); if (r.p.shRZ <= prev) mono = false; prev = r.p.shRZ; }
  ok(mono, 'the arm spread grows with the setting (monotonic in arm)');
  const a0 = pose({}, { m: 'watch', sg: 0, sa: 0, fl: 0 }).p, a1 = pose({}, { m: 'watch', sg: 0, sa: 1, fl: 0 }).p;
  ok(a1.headX > a0.headX + 0.3 && a1.knL < a0.knL - 0.2 && a1.knR < a0.knR - 0.2, 'hanging limp (sa 1) lowers the head and folds the knees (headX ' + a0.headX.toFixed(2) + ' -> ' + a1.headX.toFixed(2) + ', knees ' + a0.knL.toFixed(2) + ' -> ' + a1.knL.toFixed(2) + ')');
  const h40 = pose({ hip: 40 }, { m: 'watch', sg: 0, sa: 0, fl: 0, cur: [0.35, 0.25, 40, 0] }).p;
  ok(Math.abs(h40.hipLX - 0.698) < 0.01 && h40.spineX > 0, 'ankle cuffs +40: the thighs drawn forward (hipLX ' + h40.hipLX.toFixed(3) + ', ~0.70) and the torso leaning back (spineX ' + h40.spineX.toFixed(3) + ')');
  const fc = pose({ arm: 0.1, leg: 0.1, hip: 0 }, { m: 'watch', sg: 0, sa: 0, fl: 0, cur: [0.9, 0.5, 20, 5] });
  ok(Math.abs(fc.m.dispCur.arm - 0.9) < 1e-9 && Math.abs(fc.m.dispCur.hip - 20) < 1e-9 && Math.abs(fc.p.shRZ - (0.2 + 0.9 * 2.4)) < 1e-9, 'the pose follows what the field really holds (the snapshot\'s cur), not the settings\' targets');
  const l45 = pose({}, { m: 'struggle', sg: 1, sa: 0, fl: 0, cur: [0.5, 1, 45, 0] }).p;
  ok(Math.max(Math.abs(l45.hipLZ), Math.abs(l45.hipRZ)) <= 0.25 + 1e-9, 'leg spread 1 with the hips bent 45, struggling: each leg at most 0.25 rad out (' + Math.max(Math.abs(l45.hipLZ), Math.abs(l45.hipRZ)).toFixed(4) + ')');
}
// ---- the turn on the server's clock, the float
{
  let maxJump = 0, prev = null;
  for (let dtt = -0.4; dtt <= 0.4001; dtt += 0.001) { const y = D.yawAt(1.0, 0.5, 100, 100 + dtt); if (prev !== null) maxJump = Math.max(maxJump, Math.abs(y - prev)); prev = y; }
  ok(maxJump < 0.0006, 'yawAt is continuous across the render clock (largest step ' + maxJump.toFixed(5) + ' rad per ms at 0.5 rad/s)');
  ok(Math.abs(D.yawAt(1.0, 0.5, 100, 105) - 1.5) < 1e-12 && Math.abs(D.yawAt(1.0, 0.5, 100, 95) - 0.5) < 1e-12, 'and clamped to a second either way');
  ok(D.yawAt(1.0, NaN, 100, 101) === 1.0 && D.yawAt(1.0, 0.5, 100, undefined) === 1.0, 'junk: the snapshot\'s own yaw');
  let mb = 0;
  for (let t = 0; t < 20; t += 0.01) for (const b of [0, 0.4, 1, 5, -1, NaN]) mb = Math.max(mb, Math.abs(D.bobAt(t, { bob: b }, 1.3)));
  ok(mb <= 0.06 + 1e-12, 'the float (bobAt) never more than 6 cm (' + mb.toFixed(4) + ')');
}
// ---- the throb and the recovering field (photosensitivity: no jump, no strobe)
{
  let ph = 0, maxStep = 0;
  for (let f = 0; f < 600; f++) {
    const rate = D.pulseRate(f < 300 ? 0.6 : 2.0, f < 300 ? 0 : 1);
    const w0 = D.pulseWave(ph); ph += 2 * Math.PI * rate / 60; const w1 = D.pulseWave(ph);
    maxStep = Math.max(maxStep, Math.abs(w1 - w0));
  }
  ok(maxStep < 0.05, 'the throb\'s swell never jumps when its rate steps from 0.6 to 2 Hz (largest change per frame ' + maxStep.toFixed(4) + ')');
  let mr = 0;
  for (const p of [0, 0.3, 0.6, 1, 1.5, 2, 3, 99, NaN, -1, 'x']) for (const fr of [0, 0.5, 1, 5, NaN]) for (const dz of [false, true]) mr = Math.max(mr, D.pulseRate(p, fr, dz));
  ok(mr <= 2 + 1e-12, 'the throb is never faster than 2 Hz, whatever the pulse setting and the fear (' + mr + ')');
  let mf = 0, lo = 1, hi = 0;
  for (const seed of [1, 7, 12345, 999999]) { let prev = D.flickerAt(0, seed); for (let f = 1; f < 60 * 60; f++) { const v = D.flickerAt(f / 60, seed); mf = Math.max(mf, Math.abs(v - prev)); prev = v; lo = Math.min(lo, v); hi = Math.max(hi, v); } }
  ok(mf <= 0.25, 'the recovering field\'s light never changes by more than 0.25 between frames at 60 fps (largest ' + mf.toFixed(3) + '; it ranges ' + lo.toFixed(2) + '..' + hi.toFixed(2) + ')');
}
fs.writeFileSync(process.argv[3], JSON.stringify(out));
"""


def node_part():
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the pose maths checks are skipped)")
        return
    from sentient.sim import display_cfg as D
    tmp = tempfile.mkdtemp(prefix="display_node_")
    try:
        shutil.copy(os.path.join(ROOT, "web", "js", "display_pose.js"), os.path.join(tmp, "display_pose.mjs"))
        cl = clean_cases(D)
        sg = strain_grid()
        with open(os.path.join(tmp, "in.json"), "w") as f:
            json.dump({"clean": enc(cl), "strain": enc(sg)}, f)
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write(NODE_JS)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")],
                           capture_output=True, text=True, timeout=600, cwd=tmp)
        if r.returncode != 0 or not os.path.exists(os.path.join(tmp, "out.json")):
            check(False, "the pose maths ran in Node (%s)" % (r.stderr.strip()[-600:] or r.stdout.strip()[-600:]))
            return
        with open(os.path.join(tmp, "out.json")) as f:
            res = json.load(f)
        with open(os.path.join(tmp, "in.json")) as f:
            inp = json.load(f)                      # (the same inputs as Python reads them from the same JSON text)

        def same(a, b):
            if isinstance(a, bool) or isinstance(b, bool):
                return isinstance(a, bool) and isinstance(b, bool) and a == b
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return float(a) == float(b)
            return a == b
        bad = []
        for i, ((raw, base), (jcfg, jchanged)) in enumerate(zip(dec(inp["clean"]), res["clean"])):
            pcfg, pchanged = D.clean_cfg(raw, base)
            diff = [k for k in D.KEYS if not same(pcfg[k], jcfg.get(k))]
            if diff or list(pchanged) != list(jchanged) or set(jcfg) != set(pcfg):
                bad.append((i, raw, base, diff, pchanged, jchanged))
        for b in bad[:3]:
            note("mismatch %r" % (b,))
        halves = [c for c in cl if isinstance(c[0], dict) and len(c[0]) == 1 and c[1] is None]
        check(not bad and len(res["clean"]) == len(cl), "the settings are cleaned identically in the browser and on the server: %d inputs, %d of them "
              "single-key (exact halves for every number of decimals, NaN/Infinity, strings, bools, bad colours, faces that wrap, "
              "junk keys and bases) - %d differ" % (len(cl), len(halves), len(bad)))
        big = {"k%d" % i: i for i in range(100000)}
        big["arm"] = 0.5
        t1 = time.perf_counter()
        cfg = D.clean_cfg(big)[0]
        pms = (time.perf_counter() - t1) * 1000
        check(pms < 5 and cfg["arm"] == 0.5, "100 000 junk keys cleaned in %.2f ms on the server" % pms)
        worst = 0.0
        for (c, pf), (jr, jf) in zip(dec(inp["strain"]), res["strain"]):
            pr, pfe = D.strain(c, pf)
            worst = max(worst, abs(pr - jr), abs(pfe - jf))
        check(worst < 1e-9, "the strain felt is the same number in both on the grid arm x leg x hip x tilt x slack x waist x pf and junk "
              "(%d cases, largest difference %.2e)" % (len(sg), worst))
        worked = [({}, 0.002), ({"arm": 0.6, "leg": 0.5}, 0.135), ({"arm": 0.8, "leg": 0.8}, 0.418), ({"arm": 1, "leg": 0}, 0.464),
                  ({"arm": 0.35, "leg": 1, "hip": 0}, 0.362), ({"hip": -20}, 0.208), ({"arm": 1, "leg": 1, "hip": 45}, 0.758),
                  ({"arm": 1, "leg": 1, "hip": 45, "tilt": 20, "slack": 0, "waist": True}, 1.0)]
        wv = [(D.strain(dict(D.DEFAULTS, **c))[0], v) for c, v in worked]
        check(all(abs(a - b) <= 0.0006 for a, b in wv), "the design's worked strain values: %s" % ", ".join("%.3f" % a for a, _ in wv))
        worst = 0.0
        for (c, _), (jle, jenv) in zip(dec(inp["strain"]), res["env"]):
            c0 = c if isinstance(c, dict) else {}
            ple = D.leg_eff(c0.get("leg"), c0.get("hip"), c0.get("tilt"))
            penv = D.envelope(c0.get("hip"), c0.get("tilt"))
            worst = max(worst, abs(ple - jle), *(abs(a - b) for a, b in zip(penv, jenv)))
        check(worst < 1e-12, "the pose envelope (legEff, envelopeMax) equals the server's leg_eff and envelope to 1e-12 (%.2e)" % worst)
        for good, what in res["R"]:
            check(good, what)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================== 2. the server
BODY_KEYS = ("hunger", "thirst", "energy", "bladder", "hygiene", "dehyd", "starve", "blood", "temp", "wet", "bac", "toxin",
             "nausea", "stamina", "adrenaline", "spo2", "hr", "sys_bp", "breath", "sedation", "stimulant")
BODY_WORDS = re.compile(r"\b(legs?|apart|hips?|bent)\b", re.I)
FORBIDDEN = re.compile(r"legs apart|spread|naked|undress|nude|sexy|sexual|breast|strip|lust|aroused", re.I)


def body_snap(b):
    out = {k: getattr(b, k) for k in BODY_KEYS}
    out["parts"] = json.loads(json.dumps(b.parts))
    out["organs"] = dict(b.organs)
    out["effects"] = json.loads(json.dumps(b.effects))
    out["pregnant"] = json.loads(json.dumps(b.pregnant))
    return out


def body_diff(a, b):
    """The largest difference between two body snapshots (and where)."""
    worst = (0.0, None)
    for k in BODY_KEYS:
        d = abs(float(a[k]) - float(b[k]))
        if d > worst[0]:
            worst = (d, k)
    for part, pa in a["parts"].items():
        for k, v in pa.items():
            vb = b["parts"][part][k]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                if v != vb:
                    worst = (1.0, part + "." + k)
            else:
                d = abs(v - vb)
                if d > worst[0]:
                    worst = (d, part + "." + k)
    for o, v in a["organs"].items():
        d = abs(v - b["organs"][o])
        if d > worst[0]:
            worst = (d, "organ " + o)
    if a["effects"] != b["effects"]:
        worst = (max(worst[0], 1.0), "effects")
    return worst


def payload_tiles(data):
    magic, cx, cz, ver, tl = struct.unpack_from("<4siiII", data, 0)
    off = struct.calcsize("<4siiII") + 16 * 16 * 128 * 3
    return json.loads(data[off:off + tl].decode("utf-8")), ver


def tile_key(x, y, z):
    return str((((x & 15) << 4) | (z & 15)) * 128 + y)


def tk(n):
    from test_captivity import ticks
    ticks(X.s, n)


def late_morning():
    """On to the next late morning if the day is not (time passes in this test: people go to bed at night)."""
    s = X.s
    hour = (s.clock.t / 1200.0 + 0.25) % 1.0 * 24.0
    if not 8.5 <= hour <= 16.0:
        s.clock.t = ((s.clock.day + 1 + 11 / 24.0) - 0.25) * 1200.0
        tk(20)


def give_stand():
    from sentient.items import items as I
    p = X.p
    sl = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "b:display_stand"), None)
    if sl is None:
        p.inv.add(I.make("b:display_stand", 1))
        sl = next(i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "b:display_stand")
    if sl != 8:
        p.inv.slots[8], p.inv.slots[sl] = p.inv.slots[sl], p.inv.slots[8]
    p.hotbar = 8


def stand_at(c, dx=3.5, dz=0.5):
    X.p.pos = [c[0] + dx, c[1], c[2] + dz]
    X.p.vel = [0.0, 0.0, 0.0]


def place(c):
    from sentient.world import blocks as B
    give_stand()
    stand_at(c)
    X.s._handle(X.conn, {"t": "place", "x": c[0], "y": c[1], "z": c[2], "face": 1, "hit": [c[0] + 0.5, c[1], c[2] + 0.5], "pos": list(X.p.pos)})
    tk(1)
    return X.w.get(*c) == B.DISPLAY_STAND


def busy_ids():
    return {c["id"] for c in X.p.capsules}


def adults(k=18, exclude=(), want=3):
    """Healthy grown-ups not yet used by a check, nearest first (more brought out of the background beside the player
    when too few are about)."""
    mgr, p = X.mgr, X.p
    ex = set(exclude) | X.used
    out = []
    for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
        if o.alive and o.age >= k and not o.d.get("party") and not o.d.get("display") and o.id not in ex and o.id not in busy_ids() \
                and o.body.health() > 0.8 and not o.d.get("collar") and not o.d.get("exp") and o.id in mgr.brains and not o.body.unconscious:
            out.append(o)
    if len(out) < want:
        for nid, sm in list(mgr.index.items()):
            if len(out) >= want + 2:
                break
            if nid in mgr.active or nid in ex or not sm.get("alive") or sm.get("state") != "background" \
                    or sm.get("age", 0) < k or sm.get("display") or sm.get("pinned") or sm.get("exp"):
                continue
            o = mgr.activate(nid, at=[p.pos[0] + 2.0, p.pos[1], p.pos[2] + 2.0])
            if o is not None and o.body.health() > 0.8:
                out.append(o)
    return out


def use(o):
    if o is not None:
        X.used.add(o.id)
    return o


def catch(o):
    o.pos = [X.p.pos[0] + 1.0, X.p.pos[1], X.p.pos[2] + 1.0]
    br = X.mgr.brains.get(o.id)
    if br:
        br.finish(X.mgr, interrupted=True)
    X.s._handle(X.conn, {"t": "capsule", "op": "capture", "id": o.id})
    return any(c["id"] == o.id for c in X.p.capsules)


def clear_plate(c):
    """Anyone (alive or not) standing on or right beside the plate at c is moved a few steps off it."""
    for o in X.mgr.active.values():
        if o.id in X.ds.held_ids or (o.d.get("display") or {}).get("at") == list(c):
            continue
        if abs(o.pos[0] - c[0] - 0.5) < 1.3 and abs(o.pos[2] - c[2] - 0.5) < 1.3 and c[1] - 0.6 < o.pos[1] < c[1] + 3.5:
            o.pos = [c[0] + 0.5 - 3.0, c[1], c[2] + 0.5 - 3.0]
            o.vel = [0.0, 0.0, 0.0]


def put_in(c, nid, cell=None, clear=True):
    X.ws.out.clear()
    cc = cell or c
    if clear:
        clear_plate(c)
    X.s._handle(X.conn, {"t": "capsule", "op": "display", "x": cc[0], "y": cc[1], "z": cc[2], "id": nid})
    return X.mgr.active.get(nid)


def catch_put(o, c):
    """Catch someone and put them in the stand at c (the player beside it); the person or None."""
    stand_at(c)
    if not catch(o):
        return None
    n = put_in(c, o.id)
    if n is None or not n.d.get("display"):
        note("(couldn't hold %s: %s)" % (o.name, X.ws.notes()[-3:]))
        return None
    return n


def send_cfg(cell, cfg, final=True):
    X.s._handle(X.conn, {"t": "display_cfg", "x": cell[0], "y": cell[1], "z": cell[2], "cfg": cfg, "final": final})


def cfg_now(c, patch):
    """A settings change on the stand at c, by the player, whatever the distance (as the panel's would be)."""
    X.ds._apply_cfg(c, patch, True, X.p.id)
    tk(2)


def tcfg(cell):
    return (X.w.get_tile(*cell) or {}).get("cfg") or {}


def snap_of(nid):
    sn = [x for x in X.mgr.snapshots(X.p.pos) if x["id"] == nid]
    return sn[0] if sn else None


def src_whys(n, emo):
    return [x.get("why") or "" for x in n.mind.sources.get(emo, [])]


def lines_of(nid, since=-1e9):
    return [t for (tt, i, t) in X.said if i == nid and tt >= since]


def variants(key, cat=None, **fmt):
    from sentient.ai import display_lines as DL
    v = DL.LINES[key]
    if isinstance(v, dict):
        v = v[cat] if cat else [x for lst in v.values() for x in lst]
    out = {x for pair in v for x in pair if x}
    if fmt:
        out = {x.format(**fmt) for x in out}
        out |= {x[:1].upper() + x[1:] for x in out}
    return out


def face_to(c, pos):
    """The compass facing (deg) from the stand at c toward pos."""
    dx, dz = pos[0] - (c[0] + 0.5), pos[2] - (c[2] + 0.5)
    return round((-math.degrees(math.atan2(-dx, -dz))) % 360.0, 1)


def face_ent(o, tgt):
    o.yaw = math.atan2(-(tgt.pos[0] - o.pos[0]), -(tgt.pos[2] - o.pos[2]))


def hold_brain(o):
    """Their brain keeps whatever it is doing (no decide, not even one forced by a scream)."""
    br = X.mgr.brains.get(o.id)
    if br is not None:
        br.decide = lambda ctx, force=False, br=br: br.current


def free_brain(o):
    br = X.mgr.brains.get(o.id)
    if br is not None and "decide" in br.__dict__:
        del br.decide


def freeze(o, secs=600.0, at=None, look=None):
    """Keep someone standing still where put (their brain doesn't decide for a while)."""
    from sentient.ai import actions as A
    br = X.mgr.brains.get(o.id)
    if br is not None:
        br.finish(X.mgr, interrupted=True)
        br.switch(A.Idle(dur=secs), X.mgr)
        hold_brain(o)
    o.next_think = X.s.clock.t + secs
    if at is not None:
        o.pos = [at[0], at[1], at[2]]
        o.vel = [0.0, 0.0, 0.0]
    if look is not None:
        o.look = look


def thaw(o):
    free_brain(o)
    o.next_think = X.s.clock.t


def invariants(tag):
    """Never in both the canister and the world; the tile, the index's mirror and the held set agree."""
    from sentient.world import blocks as B
    mgr, w, ds, p = X.mgr, X.w, X.ds, X.p
    act = set(mgr.active)
    both = [c["id"] for c in p.capsules if c["id"] in act]
    held = {nid for nid, n in mgr.active.items() if n.alive and n.d.get("display")}
    bad = []
    for nid in held:
        n = mgr.active[nid]
        c = tuple(n.d["display"]["at"])
        t = w.get_tile(*c)
        if w.get(*c) == B.DISPLAY_STAND and (not t or t.get("occ") != nid):
            bad.append(("tile", nid, t and t.get("occ")))
        if (mgr.index.get(nid) or {}).get("display") != list(c):
            bad.append(("mirror", nid))
    for nid, n in mgr.active.items():
        if n.alive and not n.d.get("display") and (mgr.index.get(nid) or {}).get("display"):
            bad.append(("ghost mirror", nid))
    ok = not both and not bad and (ds.held_ids - held) == set() and mgr.displayed is ds.held_ids
    if not ok:
        note("invariant detail: %s %s %s %s" % (both, bad, ds.held_ids - held, held - ds.held_ids))
    return check(ok, "[%s] never both in the canister and the world; the tile, the index and the held set agree" % tag)


def floor(gx, gy, gz, w0, w1, high=9):
    """A level stone floor (x gx+w0..gx+w1, z the same) at gy-1, the air above it cleared."""
    from sentient.world import blocks as B
    w, cause, stone = X.w, ("player", X.p.id), B.bid("stone")
    for x in range(gx + w0, gx + w1):
        for z in range(gz + w0, gz + w1):
            for y in range(gy - 3, gy):
                if w.get(x, y, z) != stone:
                    w.set(x, y, z, stone, 0, cause)
            for y in range(gy, gy + high):
                if w.get(x, y, z):
                    w.set(x, y, z, 0, 0, cause)


def items_of(k):
    return [e for e in X.s.entities.items.values() if (e.item or {}).get("k") == k]


def setup(seed, data):
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import display_mind as DM
    from sentient.world import blocks as B
    from test_captivity import flat_spot
    t0 = time.time()
    app = App(ROOT, data)
    app.settings["llm"]["enabled"] = False
    app.new_world({"name": "Stands", "seed": seed, "size": 2048})
    while not (app.job.get("done") or app.job.get("error")):
        time.sleep(0.2)
    if not check(not app.job.get("error"), "a world for the stands (%s)" % (app.job.get("error") or "%.0f s" % (time.time() - t0))):
        return None
    X.app = app
    X.seed = seed
    X.s, X.conn, X.ws = join(app)
    s = X.s
    X.p, X.w, X.mgr, X.ds = s.player, s.world, s.npcs, s.displays
    X.stone = B.bid("stone")
    X.cause = ("player", X.p.id)
    X.used = set()
    X.said = []                                        # (t, id, text) of every line said
    orig_say = X.mgr.say

    def say(x, text):
        if text:
            X.said.append((s.clock.t, x.id, text))
        return orig_say(x, text)
    X.mgr.say = say
    # the mechanics are checked with nobody coming to free the held (the rescue has its own section)
    X.real_rescue = DM.rescue_candidates
    DM.rescue_candidates = lambda ctx, n, add: None
    s.clock.t = ((s.clock.day + 11 / 24) - 0.25) * 1200          # late morning
    X.p.body.immortal = True                                       # (guards and family go for a kidnapper)
    tk(100)
    houses = [((e["x0"] + e["x1"]) // 2, (e["z0"] + e["z1"]) // 2) for e in s.townreg.by_key.values() if "x0" in e]
    X.houses = houses
    spot = flat_spot(X.w, B, nav, X.p.pos[0] + 14, X.p.pos[2], 14, houses)
    if not check(spot is not None, "open ground beside the town for five stands (%s)" % (spot,)):
        return None
    gx, gy, gz = spot
    floor(gx, gy, gz, -4, 18)
    X.S1, X.S2, X.S3, X.S4, X.S5 = (gx + 2, gy, gz + 2), (gx + 9, gy, gz + 2), (gx + 2, gy, gz + 9), (gx + 9, gy, gz + 9), (gx + 15, gy, gz + 15)
    return app


def sec_kit():
    from sentient.items import items as I
    from sentient.sim.player import Player
    p, ws = X.p, X.ws
    slots = p.inv.slots
    dsl = [i for i, it in enumerate(slots) if it and it.get("k") == "b:display_stand"]
    check(len(dsl) == 1 and dsl[0] >= 9, "one NPC Display Stand in the pack of a fresh starter kit (slot %s)" % dsl)
    check(slots[7] is not None and slots[7].get("k") == "npc_collar", "the collar still in hotbar slot 8")
    check(any(it and "pickaxe" in it.get("k", "") for it in slots[:9]), "the pickaxe in the hotbar")
    check(any(it and it.get("k") == "b:waypoint" for it in slots), "the waypoint still in the kit")
    check(p.kit == 4, "kit 4 (%s)" % p.kit)
    old = Player.from_json({"kit": 3, "inv": {"size": 36, "slots": [None] * 36}})
    check(sum(1 for it in old.inv.slots if it and it.get("k") == "b:display_stand") == 1 and old.kit == 4 and old.granted_stand,
          "an older save (kit 3) gets exactly one, kit 4, and a notice is due")
    rt_ = Player.from_json(old.to_json())
    check(sum(1 for it in rt_.inv.slots if it and it.get("k") == "b:display_stand") == 1 and not rt_.granted_stand,
          "a save and load of it adds none")
    full = Player.from_json({"kit": 3, "inv": {"size": 36, "slots": [I.make("b:dirt", 64) for _ in range(36)]}})
    check(not any(it and it.get("k") == "b:display_stand" for it in full.inv.slots) and full.kit == 3,
          "a full pack gets none and stays kit 3 (it is tried again next load)")
    k2 = Player.from_json({"kit": 2, "inv": {"size": 36, "slots": [None] * 36}})
    check(sum(1 for it in k2.inv.slots if it and it.get("k") == "b:display_stand") == 1 and any(it and it.get("k") == "b:waypoint" for it in k2.inv.slots),
          "a kit-2 save gets the waypoint and a stand")
    p.granted_stand = True
    ws.out.clear()
    X.ds.on_join(X.conn)
    check(any("new device" in t for t in ws.notes()) and not p.granted_stand, "the notice on joining, once")
    check(bool(ws.of("display_presets")), "the presets are sent on joining")


def sec_placing():
    from sentient.sim import display_cfg as DC
    from sentient.world import blocks as B
    p, w, ws, ds, s = X.p, X.w, X.ws, X.ds, X.s
    S1 = X.S1
    check(p.gamemode != "creative", "survival to begin with")
    ws.out.clear()
    check(place(S1), "the stand placed with a 'place' message, like any block (survival)")
    t = w.get_tile(*S1) or {}
    check(t.get("type") == "display" and t.get("by") == p.id and t.get("v") == 1, "its tile: a display, by the player, version 1 (%s)"
          % {k: t.get(k) for k in ("type", "by", "v")})
    check(abs((t.get("cfg") or {}).get("face", -1) - 90.0) < 1.0, "facing toward the player who placed it (east, 90: %s)" % (t.get("cfg") or {}).get("face"))
    cfg0 = DC.clean_cfg(t.get("cfg"))[0]
    check(all(cfg0[k] == DC.DEFAULTS[k] for k in DC.KEYS if k != "face"), "the default settings")
    ed = [e for m in ws.of("blocks") for e in m["list"] if e[:3] == list(S1)]
    check(ed and len(ed[-1]) > 5 and (ed[-1][5] or {}).get("type") == "display" and (ed[-1][5] or {}).get("v") == 1,
          "the 'blocks' edit carries the client tile")
    tiles, ver = payload_tiles(w.client_payload(S1[0] >> 4, S1[2] >> 4))
    pt = tiles.get(tile_key(*S1)) or {}
    check(pt.get("type") == "display" and (pt.get("cfg") or {}).get("face") == t["cfg"]["face"], "and a fresh chunk payload has it")
    check(S1 in ds.stands and ds.stands[S1].get("col") == "#63e6ff", "registered, with its colour")
    check(not any(it and it.get("k") == "b:display_stand" for it in p.inv.slots), "the stand left the hand (a stack of one)")
    s._handle(X.conn, {"t": "creative", "on": True})
    check(p.gamemode == "creative", "creative mode on")
    for c in (X.S2, X.S3, X.S4, X.S5):
        check(place(c), "another stand placed at %s (creative)" % (c,))
    stand_at(S1)


def sec_putting_in():
    from sentient.ai import actions as A
    from sentient.sim import display_cfg as DC
    p, w, ws, ds, s, mgr, conn = X.p, X.w, X.ws, X.ds, X.s, X.mgr, X.conn
    S1, S2, S3 = X.S1, X.S2, X.S3
    stand_at(S1)
    pool = adults(k=20, want=8)
    check(len(pool) >= 6, "enough grown-ups about (%d)" % len(pool))
    a = use(next((o for o in pool if o.stats.get("courage", 0.5) < 0.65 and o.tags.get("calm", 0) < 0.35), pool[0]))
    aid = X.aid = a.id
    a.body.hunger = 0.6
    check(catch(a), "J catches %s into a capsule" % a.name)
    check(aid not in mgr.active and mgr.index[aid]["state"] == "capsule", "out of the world, in the canister")
    n = put_in(S1, aid)
    sm = mgr.index[aid]
    check(n is not None and n.d.get("display") and n.d["display"]["at"] == list(S1), "J at the stand: held in its field")
    if n is None or not n.d.get("display"):
        return
    check(sm.get("state") != "capsule" and not any(c["id"] == aid for c in p.capsules), "out of the canister")
    check((w.get_tile(*S1) or {}).get("occ") == aid and sm.get("display") == list(S1) and sm.get("pinned"),
          "the tile names them; the index mirrors it, pinned")
    d = n.d["display"]
    check(abs(n.pos[1] - (S1[1] + DC.PLATE_H + d["h"])) < 0.02 and d["h"] > 0.5, "floating at the field point, never on the ground (feet %.2f m above the plate)"
          % (n.pos[1] - S1[1] - DC.PLATE_H))
    br = mgr.brains[aid]
    check(br.current is not None and br.current.name == "displayed", "in the Displayed action")
    check(any(m.get("t") == "fx" and m.get("kind") == "display_in" for m in ws.out), "an fx display_in for every browser")
    check(bool(ws.of("display_state")), "and a display_state")
    check(abs(n.body.hunger - 0.6) < 1e-9, "their needs as they were: hunger 0.6 when caught is 0.6 in the field (%.3f)" % n.body.hunger)
    check(any("held in the field" in x for x in ws.notes()), "the notice: held in the field")
    invariants("put in")
    tk(40)
    check(n.d.get("display") and abs(n.pos[1] - (S1[1] + DC.PLATE_H + n.d["display"]["h"])) < 0.02, "still held, still floating after 2 s")
    br.interrupt = "attacked"
    tk(3)
    r = br.switch(A.Flee(threat=p.id), mgr)
    check(not r and br.current is not None and br.current.name == "displayed", "an interrupt and a direct switch (Flee) leave them in the field")
    sn = snap_of(aid)
    dsp = (sn or {}).get("disp")
    check(dsp is not None and sn.get("pose") == "display" and all(k in dsp for k in ("m", "st", "sg", "w", "cur", "fr", "sh", "v")),
          "the snapshot carries the field's block (m, st, sg, w, cur, fr, sh, v) and pose 'display'")

    print("-- refusals (the person stays in the canister)", flush=True)
    q = use(adults(k=20)[0])
    qid = X.qid = q.id
    check(catch(q), "a second person caught (%s)" % q.name)

    def refused(c, text, nid=qid, cell=None):
        put_in(c, nid, cell, clear=False)
        got = ws.notes()
        return check(any(text in x for x in got) and any(cc["id"] == nid for cc in p.capsules) and nid not in mgr.active,
                     "refused - \"%s\" (%s)" % (text, got[-1:] if got else None))
    refused(S1, "already holds")
    sm_q = mgr.index[qid]
    age0 = sm_q["age"]
    sm_q["age"] = 12.0
    refused(S2, "won't take a child")
    sm_q["age"] = age0
    s._handle(conn, {"t": "creative", "on": False})
    refused(S2, "creative mode")
    s._handle(conn, {"t": "creative", "on": True})
    p.pos = [S2[0] + 20.5, S2[1], S2[2] + 0.5]
    refused(S2, "Too far")
    stand_at(S2)
    stone = X.stone
    w.set(S2[0], S2[1] + 1, S2[2], stone, 0, X.cause)
    refused(S2, "no room above the stand")
    w.set(S2[0], S2[1] + 1, S2[2], 0, 0, X.cause)
    bys = adults(k=16)[0]
    bys_pos = list(bys.pos)
    bys.pos = [S2[0] + 0.5, S2[1] + DC.PLATE_H, S2[2] + 0.5]
    refused(S2, "Someone is standing on the stand")
    bys.pos = bys_pos
    p.pos = [S2[0] + 0.5, S2[1] + DC.PLATE_H, S2[2] + 0.5]
    refused(S2, "Step off the stand first")
    stand_at(S2)
    ds._set_tile(S2, ds._bump(w.get_tile(*S2), cool=round(s.clock.t + 30.0, 1)))
    refused(S2, "still recovering")
    ds._set_tile(S2, ds._bump(w.get_tile(*S2), cool=0.0))
    before = (len(p.capsules), len(mgr.active))
    for msg in ({"t": "capsule", "op": "display", "x": "a", "y": 1, "z": 2}, {"t": "capsule", "op": "display", "x": float("nan"), "y": 1, "z": 2},
                {"t": "capsule", "op": "display", "x": S2[0] + 3, "y": S2[1], "z": S2[2]}, {"t": "capsule", "op": "display"},
                {"t": "capsule", "op": "display", "x": 10 ** 30, "y": 50, "z": 3}):
        s._handle(conn, msg)
    check((len(p.capsules), len(mgr.active)) == before, "junk J messages change nothing")
    victim = use(adults(k=16)[0])
    s._handle(conn, {"t": "npc_admin", "id": victim.id, "op": "kill"})
    victim.pos = [S2[0] + 0.5, S2[1] + DC.PLATE_H + 0.05, S2[2] + 0.5]
    check(not victim.alive, "someone killed (the admin op) and laid on the stand")
    refused(S2, "body on the stand")
    victim.pos = [S2[0] + 6.5, S2[1], S2[2] + 4.5]
    nq = put_in(S2, qid, cell=(S2[0], S2[1] + 1, S2[2]))
    check(nq is not None and nq.d.get("display") and nq.d["display"]["at"] == list(S2), "J sent with the cell above the plate (the face hit): it works")
    invariants("refusals")
    keep = list(p.capsules)
    p.capsules[:] = []
    ws.out.clear()
    s._handle(conn, {"t": "capsule", "op": "display", "x": S3[0], "y": S3[1], "z": S3[2]})
    check(any("canister is empty" in x for x in ws.notes()), "an empty canister: a notice")
    p.capsules[:] = keep
    r1 = use(adults(k=20)[0])
    catch(r1)
    mgr.index[r1.id]["alive"] = False
    ws.out.clear()
    stand_at(S3)
    s._handle(conn, {"t": "capsule", "op": "display", "x": S3[0], "y": S3[1], "z": S3[2], "id": r1.id})
    check(not any(c["id"] == r1.id for c in p.capsules) and any("Nobody in that capsule" in x for x in ws.notes()),
          "someone who died in the canister: that entry is removed, with a notice")
    mgr.index[r1.id]["alive"] = True
    mgr.index[r1.id]["state"] = "background"


def sec_collar_sight_rescue():
    p, w, ws, ds, s, mgr, conn = X.p, X.w, X.ws, X.ds, X.s, X.mgr, X.conn
    S3 = X.S3
    stand_at(S3)
    cp = use(adults(k=20)[0])
    csl = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "npc_collar"), None)
    hb = p.hotbar
    cp.pos = [p.pos[0] + 1.0, p.pos[1], p.pos[2] + 0.5]
    mgr.brains[cp.id].finish(mgr, interrupted=True)
    if csl is not None and csl < 9:
        p.hotbar = csl
        s._handle(conn, {"t": "collar", "id": cp.id})
        p.hotbar = hb
    check(bool(cp.d.get("collar")), "someone wearing the NPC Collar (chain in hand: %s)" % (p.leash == cp.id))
    catch(cp)
    ncp = put_in(S3, cp.id)
    citem = next((it for it in p.inv.slots if it and it.get("k") == "npc_collar"), None)
    check(ncp is not None and ncp.d.get("display") and not ncp.d.get("collar") and p.leash != cp.id and citem is not None and not citem.get("on"),
          "put in the field: the collar falls away, the chain is let go, the collar back in the pack")
    check(any("collar falls away" in x for x in ws.notes()), "with its notice")
    if ncp is None or not ncp.d.get("display"):
        return
    k_, lf_ = ds.transmit(p.id, cp.id)
    send_cfg(S3, {"veil": 1.0})
    tk(2)
    k2_, lf2_ = ds.transmit(p.id, cp.id)
    other = next(o for o in mgr.active.values() if o.alive and not o.d.get("display") and o.id != cp.id)
    check(ds.transmit(p.id, other.id) == (1.0, 0.0) and k2_ < k_ <= 1.0 and lf2_ > 0.3,
          "sight through the field: a veil of 1.0 dims it (%.2f -> %.2f), the field lights them (%.2f); nobody else is affected" % (k_, k2_, lf2_))
    send_cfg(S3, {"veil": 0.15})
    resc = use(adults(k=20)[0])
    resc.pos = [S3[0] + 1.5, S3[1], S3[2] + 0.5]
    spot = ds.field_spot(resc, S3)
    check(spot is not None and max(abs(spot[0] - S3[0]), abs(spot[2] - S3[2])) == 1, "a spot beside the stand for a rescuer (%s)" % (spot,))
    ds.tamper(resc, S3)
    ok_free = ds.free(resc, S3)
    tl = w.get_tile(*S3) or {}
    check(ok_free and not ncp.d.get("display") and tl.get("cool", 0) > s.clock.t + 50 and tl.get("occ") is None,
          "freed by a rescuer: let go, the field recovering for a minute (%.0f s)" % (tl.get("cool", 0) - s.clock.t))
    check(ds.rescue_target(resc) is None, "nothing left to rescue there")
    ds._set_tile(S3, ds._bump(w.get_tile(*S3), cool=0.0))
    invariants("collar and rescue")


def sec_never_both():
    from sentient.ai import display_mind as DM
    p, ds, mgr = X.p, X.ds, X.mgr
    S3 = X.S3
    stand_at(S3)
    r2 = use(adults(k=20)[0])
    catch(r2)
    orig = DM.on_enter

    def boom(*a_, **k_):
        raise RuntimeError("test: the mind fails on the way in")
    DM.on_enter = boom
    try:
        n2 = put_in(S3, r2.id)
    finally:
        DM.on_enter = orig
    check(n2 is not None and n2.d.get("display") and not any(c["id"] == r2.id for c in p.capsules),
          "with the mind failing on the way in: still held (the hold took), out of the canister")
    invariants("the mind fails")
    if n2 is not None and n2.d.get("display"):
        ds.release(n2, "menu")
    r3 = use(adults(k=20)[0])
    catch(r3)
    orig_room = ds._room
    calls = {"n": 0}

    def room2(*a_, **k_):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("test: the room check fails after activate")
        return orig_room(*a_, **k_)
    ds._room = room2
    try:
        n3 = put_in(S3, r3.id)
    finally:
        ds._room = orig_room
    dist = math.hypot(n3.pos[0] - S3[0] - 0.5, n3.pos[2] - S3[2] - 0.5) if n3 is not None else -1
    check(n3 is not None and not n3.d.get("display") and not any(c["id"] == r3.id for c in p.capsules) and 0.6 < dist < 3.2,
          "with the room check failing after they are brought out: set down beside the stand, out of the canister (%.2f m)" % dist)
    check((X.w.get_tile(*S3) or {}).get("occ") is None and not mgr.index[r3.id].get("display"), "and the stand stays empty")
    invariants("the room check fails")


def sec_stasis():
    p, ds, s, mgr, conn = X.p, X.ds, X.s, X.mgr, X.conn
    S3 = X.S3
    stand_at(S3)
    sp = use(adults(k=20)[0])
    b = sp.body
    b.hunger, b.thirst, b.energy, b.bladder, b.hygiene, b.temp = 0.4, 0.4, 0.3, 0.5, 0.6, 36.4
    b.hit("l_shin", 20, "cut")
    b.effects.append(["sedation", 0.2, 120.0])
    b.toxin, b.bac, b.nausea, b.wet, b.dehyd, b.starve, b.adrenaline, b.stamina = 0.2, 0.05, 0.3, 0.5, 0.1, 0.05, 0.5, 0.4
    age_before = sp.age
    catch(sp)
    nsp = put_in(S3, sp.id)
    if not check(nsp is not None and nsp.d.get("display"), "%s held, bleeding from a cut, sedated, hungry, cold and wet" % sp.name):
        return
    b = nsp.body
    tk(2)
    snap0 = body_snap(b)
    worst = (0.0, None)
    emo0 = dict(nsp.mind.emotions)
    bleed0 = b.parts["l_shin"]["bleed"]
    modes = set()
    for k in range(20):
        for j in range(100):
            s._tick(0.05)
            if j % 10 == 0:
                modes.add(nsp.d.get("activity"))
        dd = body_diff(snap0, body_snap(b))
        if dd[0] > worst[0]:
            worst = dd
    check(worst[0] < 1e-6, "two game hours in the field: no meter, wound, organ or effect moved (largest change %.2g at %s)" % worst)
    check(bleed0 > 0 and abs(b.parts["l_shin"]["bleed"] - bleed0) < 1e-9, "the cut neither bled out nor closed (bleed %.3f)" % bleed0)
    check(abs(nsp.age - age_before) < 1e-3, "no ageing (%.4f -> %.4f)" % (age_before, nsp.age))
    from sentient.ai import display_mind as DM
    labels = {v[0] for v in DM.MODES.values()}
    check(nsp.mind.emotions != emo0 and any(m["kind"] == "captive" for m in nsp.mind.memories) and modes and modes <= labels,
          "while the mind goes on: feelings change, a captive memory, the activity a field mode (%s)" % sorted(x for x in modes if x))
    check(not b.unconscious and b.consciousness >= 0.6, "awake (consciousness %.2f)" % b.consciousness)
    s._handle(conn, {"t": "npc_admin", "id": nsp.id, "op": "pause_meters", "on": True})
    s1 = body_snap(b)
    tk(200)
    check(body_diff(s1, body_snap(b))[0] < 1e-6, "Pause meters on a held person: still nothing moves")
    ko = None
    for k in range(40):
        b.parts["head"]["hp"] = b.parts["head"]["max"]
        b.organs["brain"] = 1.0
        b.organs["eyes"] = 1.0
        if "knockout" in b.hit("head", 13.0, "blunt"):
            ko = s.clock.t
            break
    check(ko is not None and nsp.alive, "a heavy blow to the head knocks them out")
    out_t = []
    for k in range(800):
        s._tick(0.05)
        sn = snap_of(nsp.id)
        if sn and sn.get("uncon"):
            out_t.append(s.clock.t)
        elif out_t:
            break
    dur = (out_t[-1] - out_t[0]) if out_t else 0
    check(10.0 <= dur <= 31.0 and not b.unconscious and b.consciousness >= 0.6, "out cold for %.1f s (12-30), then awake" % dur)
    check(nsp.d.get("display") is not None, "still held after the knock-out")
    # let go with Pause meters on: the meters stay held as before, and run once it is turned off
    ds.release(nsp, "menu")
    h0 = b.hunger
    tk(200)
    check(b.hunger <= h0 + 1e-9 and bool(nsp.d.get("paused")),
          "released with Pause meters on: their meters stay held, as Pause meters always did (hunger %.4f -> %.4f)" % (h0, b.hunger))
    s._handle(conn, {"t": "npc_admin", "id": nsp.id, "op": "pause_meters", "on": False})
    h0 = b.hunger
    tk(400)
    check(b.hunger > h0, "Pause meters off: the meters run again (hunger %.4f -> %.4f)" % (h0, b.hunger))
    invariants("stasis")
    # a pregnancy (an adult woman)
    woman = next((o for o in adults(k=19, want=6) if o.sex == "f" and o.age < 44), None)
    if woman is None:
        for wid, smw in mgr.index.items():
            if smw.get("alive") and smw.get("sex") == "f" and 19 <= smw.get("age", 0) < 44 and wid not in mgr.active and smw.get("state") == "background" \
                    and wid not in X.used and not smw.get("pinned"):
                woman = mgr.activate(wid, at=[p.pos[0] + 1.5, p.pos[1], p.pos[2] + 1.5])
                if woman is not None:
                    break
    if woman is None:
        note("no grown woman about: the pregnancy checks are skipped")
        return
    use(woman)
    s._handle(conn, {"t": "npc_admin", "id": woman.id, "op": "pregnancy", "on": True, "stage": 0.5})
    bp = woman.body.pregnant
    bp["due"] = round(s.clock.t + 20.0, 1)
    bp["t0"] = round(bp["due"] - 32400.0, 1)
    catch(woman)
    for o_ in mgr.active.values():                  # (whoever was let go here a moment ago, off the plate)
        if o_.alive and not o_.d.get("display") and abs(o_.pos[0] - S3[0] - 0.5) < 1.2 and abs(o_.pos[2] - S3[2] - 0.5) < 1.2:
            o_.pos = [S3[0] + 0.5 + 4.0, S3[1], S3[2] + 0.5]
    nw = put_in(S3, woman.id)
    if not check(nw is not None and nw.d.get("display") and "paused" in nw.body.pregnant, "a pregnant woman held: her pregnancy paused on the way in"):
        return
    due0 = nw.body.pregnant["due"]
    t_in = s.clock.t
    pr = []
    births0 = len(mgr.birth_q)
    for k in range(30):
        tk(30)
        pr.append(nw.preg)
    check(max(pr) - min(pr) < 1e-9 and nw.body.pregnant is not None and s.clock.t > due0 and len(mgr.birth_q) == births0,
          "the pregnancy stands still while held, no birth past the due time (%.1f s past it)" % (s.clock.t - due0))
    t_out = s.clock.t
    ds.release(nw, "menu")
    bpn = nw.body.pregnant
    shift = bpn["due"] - due0 if bpn else None
    check(bpn is not None and "paused" not in bpn and shift is not None and abs(shift - (t_out - t_in)) < 0.5,
          "let go: the due date moved on by exactly the time held (%.1f vs %.1f s)" % (shift or -1, t_out - t_in))
    catch(nw)
    nw2 = put_in(S3, nw.id)
    if nw2 is not None and nw2.d.get("display"):
        nw2.body.pregnant = None
        tk(2)
        s._handle(conn, {"t": "npc_admin", "id": nw2.id, "op": "pregnancy", "on": True, "stage": 0.2})
        t_begin = s.clock.t
        tk(2)
        stamped = (nw2.body.pregnant or {}).get("paused")
        due1 = nw2.body.pregnant["due"]
        tk(200)
        t_rel = s.clock.t
        ds.release(nw2, "menu")
        sh2 = nw2.body.pregnant["due"] - due1
        check(stamped is not None and abs(stamped - t_begin) < 0.3 and abs(sh2 - (t_rel - stamped)) < 0.5,
              "a pregnancy begun while held: paused at the next tick and moved on by exactly that span (%.1f vs %.1f s)" % (sh2, t_rel - (stamped or 0)))
    invariants("pregnancy")


def sec_safety():
    from sentient.ai import actions as A
    from sentient.ai import social as SOC
    from sentient.items import clothing as C
    from sentient.sim import display_cfg as DC
    p, ds, s, mgr, conn, ws = X.p, X.ds, X.s, X.mgr, X.conn, X.ws
    S4 = X.S4
    stand_at(S4)
    u = use(adults(k=20)[0])
    for slot in ("outer_top", "inner_top", "jacket", "outer_bottom"):
        if slot in u.outfit:
            s._handle(conn, {"t": "npc_admin", "id": u.id, "op": "toggle_slot", "slot": slot})
    expo = C.modesty_state(u.outfit)
    check(expo > DC.SHEATH_EXPO, "a grown-up underdressed through the admin op (exposure %.2f)" % expo)
    catch(u)
    nu = put_in(S4, u.id)
    if not check(nu is not None and nu.d.get("display") and nu.d["display"].get("sheath"), "held: the field's light closes round them as a sheath"):
        return
    X.sheathed = nu.id
    sn = snap_of(u.id)
    check(sn is not None and (sn.get("disp") or {}).get("sh") == 1, "the snapshot tells every browser (disp.sh 1)")
    check(nu.modesty_exposure() == 0.0, "modesty_exposure() reads 0 while held (the one choke point for shame, percepts and the brain)")
    # an onlooker with a clear line for 10 s
    look = use(adults(k=18)[0])
    rel0 = dict(look.mind.rel_of(nu.id))
    pos = [nu.pos[0] - 4.0, S4[1], nu.pos[2] + 0.5]
    freeze(look, 60.0, at=pos)
    for k in range(200):
        look.look = ("ent", nu.id)
        face_ent(look, nu)
        s._tick(0.05)
    pcs = [pc for pc in look.percepts if pc.get("id") == nu.id]
    check(pcs and pcs[0].get("immodest") == 0.0 and pcs[0].get("displayed") == p.id,
          "an onlooker with a clear line for 10 s: their percept of the held person - immodest 0, held by the player")
    reps = [it for it in look.mind.intents.of("report") if (it.get("data") or {}).get("crime") == "public indecency" and it.get("target") == nu.id]
    attr = [x for x in look.mind.sources.get("attraction", []) if x.get("src") == nu.id]
    check(nu.id not in (look.d.get("exposed_seen") or {}) and not reps and not attr and look.mind.rel_of(nu.id).get("attraction", 0) <= rel0.get("attraction", 0) + 1e-9,
          "no 'seen exposed' entry, no indecency report, no attraction toward them")
    thaw(look)
    outfit0 = json.dumps(nu.outfit, sort_keys=True)
    ws.out.clear()
    s._handle(conn, {"t": "npc_admin", "id": nu.id, "op": "toggle_slot", "slot": "inner_bottom"})
    check(any("holds them as they are" in x for x in ws.notes()) and json.dumps(nu.outfit, sort_keys=True) == outfit0,
          "the admin clothing toggle is refused while they are held; the outfit unchanged")
    s._handle(conn, {"t": "npc_action", "id": nu.id, "a": "give", "slot": 0})
    check(json.dumps(nu.outfit, sort_keys=True) == outfit0, "nothing is given into cuffed hands")
    # no arrest, fight, grudge or indecency report against a held person
    g = next((o for o in adults(k=18, want=6) if o.profession in ("guard", "soldier")), None) or look
    use(g)
    it = g.mind.intents.add("pursue", 1.0, s.clock.t, target=nu.id, data={"crime": "theft"})
    gb = mgr.brains[g.id]
    gb.finish(mgr, interrupted=True)
    g.pos = [nu.pos[0] + 1.5, S4[1], nu.pos[2]]
    started = gb.switch(A.Pursue(intent=it), mgr)
    hold_brain(g)
    fought = False
    for k in range(60):
        s._tick(0.05)
        cur = gb.current
        fought = fought or (cur is not None and cur.name == "fight" and (cur.kw or {}).get("target") == nu.id)
        if cur is None or cur.name != "pursue":
            break
    check(started and not fought and not any(x.get("target") == nu.id for x in g.mind.intents.of("pursue")),
          "a guard who runs a 'suspect' down and finds them held in a field drops the pursuit and never fights them (%s)" % g.profession)
    free_brain(g)
    g.mind.rel_of(nu.id)["like"] = -0.8
    g.pos = [nu.pos[0] + 5.0, S4[1], nu.pos[2]]
    mgr._perceive(g, s.clock.t)
    check(mgr.grudge_target(g) != nu.id, "someone who hates them, 5 m away, picks no fight with them (grudge_target)")
    rep0 = len(g.mind.intents.of("report"))
    mgr.report_indecency(g, nu.id)
    check(len(g.mind.intents.of("report")) == rep0, "no indecency report against a held person")
    check(not mgr.begin_conversation(g, nu.id) and mgr.conversation_turn(g, nu.id) is False, "no NPC conversation (small talk, romance, insults) with them")
    ws.out.clear()
    p.pos = [nu.pos[0] + 1.5, S4[1], nu.pos[2]]
    for a_ in ("flirt", "hug", "touch_arm", "ask_follow"):
        s._handle(conn, {"t": "npc_action", "id": nu.id, "a": a_})
    check(len([x for x in ws.notes() if "can't reach them" in x or "cuffs" in x or "field" in x]) >= 4 and nu.d.get("display"),
          "flirt, hug, touch and 'follow me' are refused by the server whatever the browser sends")
    ws.out.clear()
    hb = p.hotbar
    csl = next((i for i, it_ in enumerate(p.inv.slots) if it_ and it_.get("k") == "npc_collar"), None)
    if csl is not None and csl < 9:
        p.hotbar = csl
        s._handle(conn, {"t": "collar", "id": nu.id})
        check(any("won't let the collar through" in x for x in ws.notes()) and not nu.d.get("collar"), "the collar can't be put on someone held")
        p.hotbar = hb
    check(mgr.wont_stop_for_player(nu) is None, "a held person always answers the player")
    per = SOC.persona_prompt(nu, mgr, p.name, p.id)
    bw = BODY_WORDS.findall(per)
    check(not bw and "Never anything sexual" in per and "The only actions you can take are none, cry, nod or laugh" in per,
          "the persona never names the body's shape (%s), ends 'Never anything sexual' and lists the only actions possible" % (bw or "none"))
    check("covers you like a garment" in per, "and knows the light covers them")
    ds.release(nu, "menu")
    check(nu.modesty_exposure() > DC.SHEATH_EXPO and not (nu.d.get("display") or {}).get("sheath"),
          "let go: the ordinary modesty system again (exposure %.2f), the sheath goes with the field" % nu.modesty_exposure())
    invariants("safety")


def sec_settings():
    from sentient.sim import display as D
    from sentient.sim import display_cfg as DC
    p, w, ds, s, conn, ws, mgr = X.p, X.w, X.ds, X.s, X.conn, X.ws, X.mgr
    S1 = X.S1
    n = mgr.active.get(X.aid)
    if not check(n is not None and n.d.get("display"), "the first person still held for the settings checks"):
        return
    stand_at(S1)
    ws.out.clear()
    s._handle(conn, {"t": "use_block", "x": S1[0], "y": S1[1], "z": S1[2]})
    op_ = ws.of("display_open")
    check(op_ and op_[-1]["occ"] == X.aid and "pf" in op_[-1] and "lim" in op_[-1] and len(op_[-1]["presets"]) >= 5 and op_[-1]["cfg"],
          "right-click (use) on the plate opens the panel: settings, the occupant, their body factor, the room limits, the presets")
    check(ds.menu_at == S1, "the player is at the stand's controls")
    v0 = w.get_tile(*S1)["v"]
    ws.out.clear()
    tk(6)
    send_cfg(S1, {"arm": 1.0, "leg": 1.0, "hip": 45.0})
    st_ = ws.of("display_state")
    check(w.get_tile(*S1)["v"] == v0 + 1 and len(st_) >= 1, "a change: version +1 and a display_state to every browser")
    check(st_ and abs((st_[-1].get("pf") or 0) - op_[-1]["pf"]) < 1e-9, "the display_state carries the occupant's body factor too (%s)"
          % (st_[-1].get("pf") if st_ else None))
    felt = 0.0
    for k in range(70):
        s._tick(0.05)
        felt = max(felt, n.disp_rt.get("felt", 0.0))
    check(felt > 0.6 or (n.disp_rt.get("pf", 1.0) < 0.8 and n.disp_rt.get("raw", 0) > 0.7),
          "arm 1, leg 1, hip 45: the strain felt rises above 0.6 within 70 ticks (%.2f, body factor %.2f)" % (felt, n.disp_rt.get("pf", 1.0)))
    check(abs(n.d["display"]["arm"] - 1.0) < 1e-6 and abs(n.d["display"]["leg"] - 1.0) < 1e-6, "the field's own values reach the settings")
    send_cfg(S1, {"hip": 80, "tilt": 30, "pulse": 3})
    c_ = tcfg(S1)
    check(c_["hip"] == 45.0 and c_["tilt"] == 20.0 and c_["pulse"] == 2.0, "hip 80, tilt 30, pulse 3 are clamped to 45, 20 and 2")
    hi_ = DC.envelope(c_["hip"], c_["tilt"])
    check(DC.leg_eff(c_["leg"], c_["hip"], c_["tilt"]) * DC.LEG_RAD <= hi_[2] + 1e-12 and hi_[2] <= 0.5 * 0.5 * 0.6 + 1e-9,
          "the pose envelope holds at the extremes (legs at most %.3f rad apart per side)" % hi_[2])
    send_cfg(S1, {"rot": 60})
    tk(40)
    check(abs(n.disp_rt["w"]) > 0.9, "rotation 60: turning at %.2f rad/s after 2 s" % abs(n.disp_rt["w"]))
    y0 = n.yaw
    tk(10)
    check(abs(D.wrap(n.yaw - y0)) > 0.4, "the body turns with the field")
    good = dict(tcfg(S1))
    vj = w.get_tile(*S1)["v"]
    send_cfg(S1, {"arm": "x", "height": float("nan"), "color": "red", "bogus": 1, "veil": float("inf"), "waist": "yes", "cuffs": "chain",
                  "face": None, "1": 5, "07": 2})
    check(tcfg(S1) == good and w.get_tile(*S1)["v"] == vj, "junk values and keys: the old values kept, no new version")
    send_cfg(S1, {("k%d" % i): 1 for i in range(40)})
    send_cfg(S1, "not a dict")
    send_cfg(S1, [1, 2, 3])
    check(tcfg(S1) == good and w.get_tile(*S1)["v"] == vj, "40 keys, a string, a list: refused")
    s._handle(conn, {"t": "display_cfg", "x": S1[0] + 1, "y": S1[1], "z": S1[2], "cfg": {"arm": 0.1}})
    s._handle(conn, {"t": "display_cfg", "x": "q", "y": S1[1], "z": S1[2], "cfg": {"arm": 0.1}})
    s._handle(conn, {"t": "display_cfg", "x": S1[0], "y": S1[1], "z": S1[2], "cfg": {"arm": 0.1}, "final": True, "extra": {"deep": [1] * 1000}})
    check(tcfg(S1)["arm"] == 0.1, "a valid change beside junk fields works; other cells are ignored")
    here = list(p.pos)
    p.pos = [S1[0] + 30.5, S1[1], S1[2] + 0.5]
    send_cfg(S1, {"arm": 0.9})
    check(tcfg(S1)["arm"] == 0.1, "out of reach (10 m): ignored")
    p.pos = here
    tk(10)
    ws.out.clear()
    va = w.get_tile(*S1)["v"]
    for i in range(30):
        send_cfg(S1, {"slack": round(0.01 * (i + 1), 2)}, final=False)
    now_applied = w.get_tile(*S1)["v"] - va
    check(1 <= now_applied <= 7, "30 messages in one tick: %d applied at once" % now_applied)
    tk(4)
    check(abs(tcfg(S1)["slack"] - 0.30) < 1e-9 and w.get_tile(*S1)["v"] - va <= 8, "the rest coalesced, the last value wins (slack %.2f, %d versions)"
          % (tcfg(S1)["slack"], w.get_tile(*S1)["v"] - va))
    check(len(ws.of("display_state")) == w.get_tile(*S1)["v"] - va, "a display_state for each applied change")
    ws.out.clear()
    s._handle(conn, {"t": "display_preset", "op": "save", "name": "Mine", "x": S1[0], "y": S1[1], "z": S1[2]})
    check("Mine" in p.display_presets and ws.of("display_presets"), "a preset saved: 'Mine'")
    face0 = tcfg(S1)["face"]
    s._handle(conn, {"t": "display_preset", "op": "load", "name": "Stasis pod", "x": S1[0], "y": S1[1], "z": S1[2]})
    check(tcfg(S1)["veil"] == 0.7 and tcfg(S1)["scan"] is False and tcfg(S1)["face"] == face0, "the built-in 'Stasis pod' loaded (veil 0.7, facing kept)")
    s._handle(conn, {"t": "display_preset", "op": "load", "name": "Mine", "x": S1[0], "y": S1[1], "z": S1[2]})
    check(tcfg(S1)["veil"] == p.display_presets["Mine"]["veil"], "'Mine' loaded back")
    s._handle(conn, {"t": "display_preset", "op": "delete", "name": "Mine"})
    check("Mine" not in p.display_presets, "'Mine' deleted")
    for i in range(12):
        s._handle(conn, {"t": "display_preset", "op": "save", "name": "P%d" % i, "x": S1[0], "y": S1[1], "z": S1[2]})
    ws.out.clear()
    s._handle(conn, {"t": "display_preset", "op": "save", "name": "P12", "x": S1[0], "y": S1[1], "z": S1[2]})
    check(len(p.display_presets) == 12 and any("keep 12" in x for x in ws.notes()), "a 13th preset is refused")
    ws.out.clear()
    s._handle(conn, {"t": "display_preset", "op": "save", "name": "Rest", "x": S1[0], "y": S1[1], "z": S1[2]})
    check("Rest" not in p.display_presets and ws.notes(), "saving under a built-in name is refused")
    for bad in ("", " " * 5, "x" * 25, "a\nb", 7, None):
        s._handle(conn, {"t": "display_preset", "op": "save", "name": bad, "x": S1[0], "y": S1[1], "z": S1[2]})
    check(len(p.display_presets) == 12, "bad preset names are refused")
    for i in range(12):
        s._handle(conn, {"t": "display_preset", "op": "delete", "name": "P%d" % i})
    s._handle(conn, {"t": "display_reset", "x": S1[0], "y": S1[1], "z": S1[2]})
    check(all(tcfg(S1)[k] == DC.DEFAULTS[k] for k in DC.KEYS if k != "face") and tcfg(S1)["face"] == face0, "reset: the defaults, the facing kept")
    s._handle(conn, {"t": "display_close"})
    check(ds.menu_at is None, "the panel closed (display_close)")
    invariants("settings")


def sec_room():
    from sentient.sim import display as D
    from sentient.sim import display_cfg as DC
    w, ds, s, ws, mgr = X.w, X.ds, X.s, X.ws, X.mgr
    S1 = X.S1
    n = mgr.active.get(X.aid)
    if not check(n is not None and n.d.get("display"), "someone held for the room checks"):
        return
    stand_at(S1)
    d = n.d["display"]
    send_cfg(S1, {"arm": 0.5})
    tk(60)
    arm_open = d["lim"]["arm"]
    w.set(S1[0] + 1, S1[1] + 2, S1[2], X.stone, 0, X.cause)          # a block beside the field at arm height
    lim_arm = arm_open
    for k in range(60):
        s._tick(0.05)
        lim_arm = d["lim"]["arm"]
    check(lim_arm < arm_open and d["arm"] <= lim_arm + 1e-9, "a block beside the field draws the arms in within 3 s (limit %.2f -> %.2f, arm %.2f)"
          % (arm_open, lim_arm, d["arm"]))
    sn = snap_of(X.aid)
    check(sn is not None and sn["disp"]["cur"][0] <= lim_arm + 1e-6, "and the snapshot's cur arm follows (%.3f)" % (sn["disp"]["cur"][0] if sn else -1))
    w.set(S1[0] + 1, S1[1] + 2, S1[2], 0, 0, X.cause)
    ws.out.clear()
    send_cfg(S1, {"height": 2.4, "arm": 0.35})
    w.set(S1[0], S1[1] + 3, S1[2], X.stone, 0, X.cause)               # a ceiling three cells above the plate
    tk(120)
    H = D.body_height(n)
    free = 3 - DC.PLATE_H - DC.HEAD_MARGIN
    check(n.d.get("display") and d["lim"]["h"] < 2.4 and abs(d["h"] - d["lim"]["h"]) < 0.05 and d["h"] + H <= free + 1e-6,
          "a ceiling three cells up lowers them (height %.2f, limit %.2f, body %.2f, room %.2f)" % (d["h"], d["lim"]["h"], H, free))
    check(any(m.get("lim") == d["lim"] for m in ws.of("display_state")), "a display_state with the new limits")
    lim_y = ds._room(S1, 2.4, dict(tcfg(S1), arm=1.0))
    check(lim_y["ok"] and lim_y["arm"] < 1.0 and D._hands_up(2.4, lim_y["arm"]) <= free - 0.05 + 1e-9,
          "arms raised in a Y that would touch the ceiling come down until the hands fit (arm %.2f)" % lim_y["arm"])
    w.set(S1[0], S1[1] + 3, S1[2], 0, 0, X.cause)
    send_cfg(S1, {"height": 0.8})
    tk(80)
    invariants("room")


def sec_walkers():
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.sim import display as D
    from sentient.sim import display_cfg as DC
    w, ds, s, mgr = X.w, X.ds, X.s, X.mgr
    S1 = X.S1
    nb = mgr.active.get(X.aid)
    if not check(nb is not None and nb.d.get("display"), "someone held for the walkers"):
        return
    stand_at(S1, dx=0.5, dz=6.5)
    wk = use(adults(k=16)[0])
    wb = mgr.brains[wk.id]
    wb.finish(mgr, interrupted=True)
    wk.pos = [S1[0] - 3 + 0.5, S1[1], S1[2] + 0.5]
    goal = (S1[0] + 4, S1[1], S1[2])
    col = ds._cols.get((S1[0], S1[2]))
    check(col is not None and col[0] == S1[1], "the occupied field's column is impassable to the path planner (%s)" % (col,))
    start = (S1[0] - 3, S1[1], S1[2])
    path = nav.find_path(w, start, goal, max_nodes=6000, cost_fn=mgr.path_cost(wk))
    thru = [c for c in (path or []) if (c[0], c[2]) == (S1[0], S1[2]) and col[0] <= c[1] <= col[1]]
    path0 = nav.find_path(w, start, goal, max_nodes=6000)
    check(path is not None and not thru and path0 is not None and any((c[0], c[2]) == (S1[0], S1[2]) for c in path0),
          "a path to the far side goes round the field (%d cells, %d through it), where the straight way crosses the plate" % (len(path or []), len(thru)))
    started = wb.switch(A.GoTo(pos=list(goal)), mgr)
    hold_brain(wk)
    closest = 9.0
    for k in range(400):
        s._tick(0.05)
        closest = min(closest, math.hypot(wk.pos[0] - S1[0] - 0.5, wk.pos[2] - S1[2] - 0.5))
        if wb.current is None or wb.current.name != "goto":
            break
    arrived = math.hypot(wk.pos[0] - goal[0] - 0.5, wk.pos[2] - goal[2] - 0.5) < 2.0
    check(started and arrived and closest >= 0.6, "walking there they go round it and never into the column (closest %.2f m from its axis)" % closest)
    free_brain(wk)
    saved_br = mgr.brains.pop(wk.id)
    wk.pos = [S1[0] + 0.6, S1[1] + DC.PLATE_H, S1[2] + 0.45]
    p0 = list(nb.pos)
    for k in range(40):
        s._tick(0.05)
    r_ = math.hypot(wk.pos[0] - S1[0] - 0.5, wk.pos[2] - S1[2] - 0.5)
    mgr.brains[wk.id] = saved_br
    check(D.PUSH_R - 0.05 <= r_ < 2.0, "someone put inside the column is pushed out within 2 s (%.2f m from its axis)" % r_)
    check(math.dist(p0, nb.pos) < 0.05, "and nobody pushes the held person")
    wk.pos = [S1[0] + 6.5, S1[1], S1[2] + 3.5]                # (out of the way of what follows)
    invariants("walkers")


def sec_cost():
    p, ds, s, mgr = X.p, X.ds, X.s, X.mgr
    X.extra = []
    for c in (X.S2, X.S3, X.S4, X.S5):
        if not (X.w.get_tile(*c) or {}).get("occ"):
            o = use(adults(k=20)[0])
            no = catch_put(o, c)
            if no is not None:
                X.extra.append(o.id)
    held_now = [x for x in mgr.active.values() if x.d.get("display")]
    tt = time.perf_counter()
    for k in range(100):
        ds._step(0.05)
    step_ms = (time.perf_counter() - tt) * 10.0
    tt = time.perf_counter()
    for k in range(100):
        for hn in held_now:
            ds.update_held(hn, 0.05, 0.05 / 50.0, s.clock.t)
    upd_ms = (time.perf_counter() - tt) * 10.0 / max(1, len(held_now))
    note("%d people held in %d stands; the stands' step %.3f ms a tick, the hold %.3f ms a held person a tick" % (len(held_now), len(ds.stands), step_ms, upd_ms))
    check(step_ms < 2.0 and upd_ms < 2.0, "the per-tick cost stays small with several stands")
    invariants("five held")


def sec_ways_out():
    from sentient.ai import nav
    from sentient.sim import display_cfg as DC
    from sentient.world import blocks as B
    p, w, ds, s, conn, ws, mgr = X.p, X.w, X.ds, X.s, X.conn, X.ws, X.mgr
    S1, aid = X.S1, X.aid
    stand_at(S1)
    ws.out.clear()
    s._handle(conn, {"t": "display_release", "x": S1[0], "y": S1[1], "z": S1[2]})
    nb = mgr.active[aid]
    dist = math.hypot(nb.pos[0] - S1[0] - 0.5, nb.pos[2] - S1[2] - 0.5)
    okc = nav.node_ok(w, int(math.floor(nb.pos[0])), int(math.floor(nb.pos[1] + 0.05)), int(math.floor(nb.pos[2])))
    check(not nb.d.get("display") and 0.8 <= dist <= 2.6 and okc and okc[1] >= nav.STAND_H and not nav.embedded(w, nb.pos) and not nb.body.unconscious,
          "Release: set down beside the plate on a standable cell, inside nothing, awake (%.2f m from its centre)" % dist)
    check(not mgr.index[aid].get("display") and not mgr.index[aid].get("pinned") and (w.get_tile(*S1) or {}).get("occ") is None,
          "the record, the index's flags and the tile all let go")
    check(any(m.get("kind") == "display_out" for m in ws.of("fx")) and any("let" in x for x in ws.notes()), "an fx display_out and a notice")
    check(not [x for x in mgr.snapshots(p.pos) if x["id"] == aid and x.get("disp")], "no field block in their snapshot any more")
    invariants("released")
    o = mgr.active[aid]
    stand_at(S1)
    catch(o)
    o = put_in(S1, aid)
    tk(5)
    o.body.consciousness = 0.25
    tk(3)
    out_cold = o.body.unconscious
    ds.release(o, "menu")
    check(out_cold and not o.body.unconscious and o.body.consciousness >= 0.6, "let go while out cold: set down awake")
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    send_cfg(S1, {"color": "#ff5d5d"})
    tk(5)
    ws.out.clear()
    before = len(items_of("b:display_stand"))
    s.break_block(S1[0], S1[1], S1[2], cause=("player", p.id), drop=True)
    cur = mgr.brains[aid].current                          # (as it drops them: a moment later the haunted may already run)
    tk(3)
    after = len(items_of("b:display_stand"))
    brk = [m for m in ws.of("fx") if m.get("kind") == "display_break"]
    check(not o.d.get("display") and cur is not None and cur.name == "disoriented" and (o.d.get("display_off") or {}).get("why") == "broken",
          "the stand broken by the player: let go, dazed by the field failing (%s)" % (cur.name if cur else None))
    check(len(brk) == 1 and after - before == 1, "one display_break, the stand dropped as an item exactly once (%d, %d)" % (len(brk), after - before))
    check(w.get_tile(*S1) is None and S1 not in ds.stands and brk and brk[0].get("color") == "#ff5d5d",
          "the tile and the registry entry gone; the break in the stand's own colour (%s)" % (brk[0].get("color") if brk else None))
    check(any(m.get("gone") for m in ws.of("display_state")) and not (snap_of(aid) or {}).get("disp"), "every browser told the stand is gone; no field block in the snapshot")
    invariants("broken")
    for e in items_of("b:display_stand"):
        s.entities.items.pop(e.id, None)
    place(S1)
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    tk(3)
    before = len(items_of("b:display_stand"))
    w.set(S1[0], S1[1], S1[2], 0, 0, ("npc", "n1"))
    mid = len(items_of("b:display_stand"))
    tk(3)
    after = len(items_of("b:display_stand"))
    check(not o.d.get("display") and mid == before and after - before == 1, "removed by a world edit (a builder): let go, the item dropped the next tick, exactly once")
    invariants("world edit")
    for e in items_of("b:display_stand"):
        s.entities.items.pop(e.id, None)
    place(S1)
    ws.out.clear()
    w.set(S1[0], S1[1], S1[2], X.stone, 0, ("player", p.id))
    tk(2)
    ed = [e for m in ws.of("blocks") for e in m["list"] if e[:3] == list(S1)]
    check(w.get_tile(*S1) is None and ed and len(ed[-1]) == 5, "a block set over it: the old tile gone, the edit carries no stand tile")
    tk(2)
    w.set(S1[0], S1[1], S1[2], 0, 0, ("player", p.id))
    for e in items_of("b:display_stand"):
        s.entities.items.pop(e.id, None)
    place(S1)
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    tk(3)
    s._handle(conn, {"t": "capsule", "op": "capture", "id": aid})
    check(aid not in mgr.active and any(c["id"] == aid for c in p.capsules) and (w.get_tile(*S1) or {}).get("occ") is None
          and not mgr.index[aid].get("display"), "J on the occupant: into the canister, the stand empty, nobody set down")
    invariants("J on the occupant")
    o = put_in(S1, aid)
    while len(p.capsules) < mgr.CAPSULE_MAX:
        p.capsules.append({"id": "x%d" % len(p.capsules), "name": "x", "app": {}, "t": 0})
    ws.out.clear()
    s._handle(conn, {"t": "capsule", "op": "capture", "id": aid})
    check(o.d.get("display") and aid in mgr.active and any("full" in x for x in ws.notes()), "the canister full: refused, still held")
    p.capsules[:] = [c for c in p.capsules if not str(c["id"]).startswith("x")]
    s._handle(conn, {"t": "npc_drag", "id": aid, "pos": [S1[0] + 4.5, S1[1], S1[2] + 0.5]})
    check(not o.d.get("display") and (w.get_tile(*S1) or {}).get("occ") is None, "dragged by the admin: let go first")
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    s._handle(conn, {"t": "npc_admin", "id": aid, "op": "teleport_player"})
    check(not o.d.get("display"), "teleported to the player: let go first")
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    age1 = o.age
    s._handle(conn, {"t": "npc_admin", "id": aid, "op": "set_age", "age": 12})
    check(not o.d.get("display"), "made a child by the admin: the field lets them go")
    s._handle(conn, {"t": "npc_admin", "id": aid, "op": "set_age", "age": age1})
    catch(o)
    stand_at(S1)
    o = put_in(S1, aid)
    tk(3)
    s._handle(conn, {"t": "npc_admin", "id": aid, "op": "kill"})
    tk(60)
    check(not o.alive and not o.d.get("display") and (w.get_tile(*S1) or {}).get("occ") is None and abs(o.pos[1] - (S1[1] + DC.PLATE_H)) < 0.25,
          "killed in the field: the body falls onto the plate, the stand empty (%.2f above the cell)" % (o.pos[1] - S1[1]))
    o.pos = [S1[0] + 5.5, S1[1], S1[2] + 3.5]                # (the body off the plate for what follows)
    invariants("ways out")


def sec_background():
    p, w, ds, s, mgr = X.p, X.w, X.ds, X.s, X.mgr
    S1, S5 = X.S1, X.S5
    bgp = use(adults(k=20)[0])
    nbg = catch_put(bgp, S1)
    if not check(nbg is not None, "someone held for the background checks (%s)" % bgp.name):
        return
    tk(30)
    pos_bg = list(nbg.pos)
    home = list(p.pos)
    p.pos = [S1[0] + 130.5, S1[1] + 4, S1[2] + 0.5]
    for k in range(80):
        s._tick(0.05)
        if bgp.id not in mgr.active:
            break
    tk(30)
    smb = mgr.index[bgp.id]
    rec = mgr.load_record(bgp.id)
    check(bgp.id not in mgr.active and smb.get("pinned") and smb.get("display") == list(S1) and (rec or {}).get("display"),
          "the player walks away: they go to the background pinned, the index and the record keep the hold")
    tw = s.town_by_id.get(smb.get("town"))
    job = mgr._bg_job(tw, 60.0) if tw else {"npcs": []}
    check(all(x["id"] != bgp.id for x in job["npcs"]), "the background life leaves them alone")
    check(bgp.id not in ds.held_ids and mgr.displayed is ds.held_ids, "the held set drops them, and is still the one set")
    check((S1[0], S1[2]) not in ds._cols, "no impassable column while they are away")
    p.pos = home
    nback = None
    for k in range(600):
        s._tick(0.05)
        nback = mgr.active.get(bgp.id)
        if nback is not None:
            break
    tk(5)
    check(nback is not None and nback.d.get("display") and math.dist(nback.pos, pos_bg) < 0.05 and mgr.brains[bgp.id].current.name == "displayed",
          "back: activated in the field at the same point (%.3f m), in the Displayed action" % (math.dist(nback.pos, pos_bg) if nback else -1))
    invariants("background")
    held5 = (w.get_tile(*S5) or {}).get("occ")
    if held5:
        p.pos = [S5[0] + 130.5, S5[1] + 4, S5[2] + 0.5]
        for k in range(80):
            s._tick(0.05)
            if held5 not in mgr.active and bgp.id not in mgr.active:
                break
        s.break_block(S5[0], S5[1], S5[2], cause=("player", p.id), drop=False)
        rec5 = mgr.load_record(held5)
        check(held5 not in mgr.active and not (rec5 or {}).get("display") and not mgr.index[held5].get("display") and not mgr.index[held5].get("pinned"),
              "a stand broken while its occupant is away: let go in their record")
        pos5 = (rec5 or {}).get("pos") or [0, 0, 0]
        check(0.6 < math.hypot(pos5[0] - S5[0] - 0.5, pos5[2] - S5[2] - 0.5) < 3.2, "set down beside it in the record (%s)" % (pos5,))
        X.held5 = held5
        p.pos = home
        for k in range(600):
            s._tick(0.05)
            if bgp.id in mgr.active:
                break
    X.bgp = bgp.id
    invariants("away")


# ---------------------------------------------------------------------------------------------- the mind (sampled over runs)
def mind_ground():
    from sentient.ai import nav
    from sentient.world import blocks as B
    from test_captivity import flat_spot
    p, w, ds = X.p, X.w, X.ds
    spot = None
    for size in (16, 12, 9):
        for ox, oz in ((-30, 20), (30, -20), (0, 0), (-25, -25), (25, 25)):
            spot = flat_spot(w, B, nav, p.pos[0] + ox, p.pos[2] + oz, size, X.houses + [(X.S1[0], X.S1[2])])
            if spot is not None:
                break
        if spot is not None:
            break
    if not check(spot is not None, "open ground for four more stands (%s)" % (spot,)):
        return False
    gx, gy, gz = spot
    floor(gx, gy, gz, -6, 26)
    X.M1, X.M2, X.M3, X.M4 = (gx + 4, gy, gz + 4), (gx + 4, gy, gz + 14), (gx + 12, gy, gz + 14), (gx + 18, gy, gz + 4)
    X.gy = gy
    for c in (X.M1, X.M2, X.M3, X.M4):
        w.set(c[0], c[1], c[2], B.DISPLAY_STAND, 0, X.cause)
        ds.on_block_placed(c[0], c[1], c[2], B.DISPLAY_STAND, 0, X.cause)
        ds.tile(c)
    return check(all(w.get(*c) == B.DISPLAY_STAND for c in (X.M1, X.M2, X.M3, X.M4)), "four more stands set down")


def sec_mind_run():
    from sentient.ai import display_mind as DM
    p, s, mgr = X.p, X.s, X.mgr
    M1 = X.M1
    late_morning()
    stand_at(M1)
    ppl = adults(k=20, want=10)
    a0 = use(next((o for o in ppl if 0.35 < o.stats.get("courage", 0.5) < 0.75 and o.profession not in ("guard", "soldier")), ppl[0]))
    cfg_now(M1, {"face": face_to(M1, p.pos), "rot": 10.0})
    An = catch_put(a0, M1)
    if not check(An is not None, "%s held in the field" % a0.name):
        return
    X.An = An
    aid = An.id
    t_in = s.clock.t
    modes = []
    snaps_ok = []
    bmax = fmax = 0.0
    despair_runs = []
    last = None
    for k in range(1600):
        s._tick(0.05)
        rt = An.disp_rt or {}
        m_ = rt.get("mode")
        if m_ != last:
            if last == "despair" and despair_runs:
                despair_runs[-1][1] = s.clock.t
            if m_ == "despair":
                despair_runs.append([s.clock.t, None])
            modes.append((round(s.clock.t, 1), m_))
            last = m_
        if k % 20 == 0:
            bmax = max(bmax, (getattr(An, "situ", None) or {}).get("b", 0.0))
            fmax = max(fmax, An.mind.emotions.get("fear", 0.0), An.mind.emotions.get("anxiety", 0.0))
        if k % 200 == 100:
            sn = snap_of(aid)
            dsp = (sn or {}).get("disp") or {}
            snaps_ok.append(bool(sn) and sn.get("pose") == "display" and all(x in dsp for x in ("m", "st", "sg", "w", "cur", "fr")))
    seen_modes = {m_ for _, m_ in modes if m_ in DM.SCORED}
    note("modes: %s%s" % (modes[:12], " ..." if len(modes) > 12 else ""))
    check(An.d.get("display") is not None, "still held after 80 s")
    check(bmax > 0.45, "they come to believe they are a captive (belief peak %.2f)" % bmax)
    check((An.d.get("captive") or {}).get("by") == p.id, "of the player")
    mems = An.mind.memories
    check(any(m["kind"] == "captive" and "imprisoned in a column of light" in m["text"] and " by " in m["text"] for m in mems),
          "a captive memory naming the field and who did it")
    check(any(m["kind"] == "uncanny" and "pulled out of the dark" in m["text"] for m in mems), "an uncanny memory of being put in")
    check(fmax > 0.2, "fear or anxiety above 0.2 at some point (%.2f)" % fmax)
    check(len(seen_modes) >= 2, "at least two different things they do in the field over the run (%s)" % sorted(seen_modes))
    gaps = [despair_runs[i + 1][0] - despair_runs[i][1] for i in range(len(despair_runs) - 1) if despair_runs[i][1] is not None]
    check(all(g >= 89.0 for g in gaps), "despair never chosen twice within 90 s (%d spells, gaps %s)" % (len(despair_runs), gaps))
    check(len(lines_of(aid, t_in)) >= 3, "they speak (%d lines)" % len(lines_of(aid, t_in)))
    check(snaps_ok and all(snaps_ok), "the snapshots carry the field block (m, st, sg, w, cur, fr) and pose 'display' throughout")
    check(An.d["display"].get("fpk", 0) > 0.0 and isinstance(An.d["display"].get("fat"), float), "the record keeps their fear peak and fatigue")
    ev = [e for e in (An.d.get("trauma") or {}).get("ev", []) if e.get("k") == "display" and e.get("open")]
    check(ev and ev[0]["s"] > 0.05, "the field's harm builds while held (trauma exposure %s)" % (round(ev[0]["s"], 3) if ev else None))
    check(An.d.get("activity") in {v[0] for v in DM.MODES.values()}, "their activity is a field mode's label (%s)" % An.d.get("activity"))


def sec_temperaments():
    p, s = X.p, X.s
    M2, M3 = X.M2, X.M3

    def calmness(o):
        return o.stats.get("courage", 0.5) + o.tags.get("calm", 0) - o.tags.get("anxious", 0) - o.tags.get("shy", 0) * 0.5
    ppl = sorted(adults(k=20, want=12), key=calmness)
    if len(ppl) < 2:
        note("too few people about: the temperament check is skipped")
        return
    nerv, brave = use(ppl[0]), use(ppl[-1])
    note("calm and brave: %s (courage %.2f, calm %.2f, anxious %.2f); anxious: %s (courage %.2f, calm %.2f, anxious %.2f, shy %.2f)" % (
        brave.name, brave.stats.get("courage", 0.5), brave.tags.get("calm", 0), brave.tags.get("anxious", 0), nerv.name,
        nerv.stats.get("courage", 0.5), nerv.tags.get("calm", 0), nerv.tags.get("anxious", 0), nerv.tags.get("shy", 0)))
    # (by now the town is in uproar - screams, a guard's gunshots at the captor, the held calling for help - and every
    # noise adds fear until it saturates for anyone: to see the temperaments themselves, the two hear none of it
    # meanwhile, and start from the same calm)
    mgr = X.mgr
    mgr.hear_noise = lambda pos, loud, kind, src: None
    mgr.noises = []
    for o in (brave, nerv):
        for e_ in ("fear", "anxiety", "anger", "surprise"):
            o.mind.emotions[e_] = 0.0
            o.mind.sources.pop(e_, None)
    Bn = catch_put(brave, M2)
    Nn = catch_put(nerv, M3)
    if not check(Bn is not None and Nn is not None, "both held, the same settings, the same start"):
        del mgr.hear_noise
        return
    X.Bn, X.Nn = Bn, Nn
    for c in (M2, M3):
        cfg_now(c, {"rot": 10.0})
    p.pos = [(M2[0] + M3[0]) / 2.0 + 0.5, X.gy, M2[2] - 12.5]          # the captor in sight of both, a little way off
    fb, fn_ = [], []
    try:
        for k in range(600):
            s._tick(0.05)
            if k % 10 == 0:
                fb.append(Bn.mind.emotions.get("fear", 0.0))
                fn_.append(Nn.mind.emotions.get("fear", 0.0))
    finally:
        del mgr.hear_noise
    mb, mn = sum(fb) / len(fb), sum(fn_) / len(fn_)
    check(mb < mn, "in the same field, the calm, brave one is less afraid than the anxious one over 30 s (mean fear %.2f vs %.2f; peaks %.2f vs %.2f)"
          % (mb, mn, max(fb), max(fn_)))


def sec_reactions():
    from sentient.ai import display_mind as DM
    p, s, mgr, ds = X.p, X.s, X.mgr, X.ds
    An = X.An
    M1 = X.M1
    stand_at(M1)
    cfg_now(M1, {"rot": 0.0, "face": face_to(M1, p.pos)})
    for k in range(300):
        s._tick(0.05)
        if (An.d.get("aware") or {}).get(p.id, 0.0) >= 0.6 and k > 40:
            break
    rt = An.disp_rt
    like0 = An.mind.rel_of(p.id)["like"]
    disc0 = An.mind.emotions.get("discomfort", 0.0)
    t0 = s.clock.t
    send_cfg(M1, {"arm": 1, "leg": 1, "hip": 45})
    felt_max = raw_max = 0.0
    for k in range(100):
        s._tick(0.05)
        if k < 60:
            felt_max = max(felt_max, rt.get("felt", 0.0))
            raw_max = max(raw_max, rt.get("raw", 0.0))
    pf = rt.get("pf", 1.0)
    if pf >= 0.8:
        check(felt_max > 0.6, "the cuffs pulled to arm 1, leg 1, hip 45: the strain felt above 0.6 within 60 ticks (%.2f, body factor %.2f)" % (felt_max, pf))
    else:
        check(raw_max > 0.7, "the cuffs pulled to arm 1, leg 1, hip 45: the strain above 0.7 within 60 ticks (raw %.2f; a hardy body, %.2f)" % (raw_max, pf))
    check(An.mind.emotions.get("discomfort", 0.0) > disc0, "discomfort rises (%.2f -> %.2f)" % (disc0, An.mind.emotions.get("discomfort", 0)))
    whys = src_whys(An, "discomfort")
    check(any("cuffs" in x or "arms" in x for x in whys), "with a why about the cuffs (%s)" % whys[-1:])
    check(not any(BODY_WORDS.search(x) for x in whys), "the strain's words never name the body's shape")
    got = set(lines_of(An.id, t0))
    check(bool(got & variants("strain_up")), "and they say so (%s)" % sorted(got)[:2])
    check(An.mind.rel_of(p.id)["like"] < like0 or like0 <= -0.999, "they like the player less (%.3f -> %.3f)" % (like0, An.mind.rel_of(p.id)["like"]))
    cfg_now(M1, {"arm": 0.35, "leg": 0.25, "hip": 10, "rot": 60})
    tk(40)
    check(abs(rt.get("w", 0.0)) > 0.9, "rotation 60: turning faster than 0.9 rad/s after 2 s (%.2f)" % abs(rt.get("w", 0.0)))
    dzm = 0.0
    dzwhy = False
    for k in range(400):
        s._tick(0.05)
        dzm = max(dzm, rt.get("dz", 0.0))
        dzwhy = dzwhy or any("spinning" in x or "turning" in x for x in src_whys(An, "discomfort") + src_whys(An, "anxiety"))
        dz_ = rt.get("dz", 0.0)
        if dz_ > 0.05 and An.mind.emotions.get("discomfort", 0) >= dz_ * 0.6 * An.mind.react.get("discomfort", 1.0) \
                and An.mind.emotions.get("anxiety", 0) >= dz_ * 0.4 * An.mind.react.get("anxiety", 1.0):
            dzwhy = True                              # (already more uneasy than the spin alone would make them)
    check(dzm > 0.1 and dzwhy, "dizziness rises within 20 s (dz %.2f), with a why" % dzm)
    cfg_now(M1, {"rot": 0, "face": face_to(M1, p.pos)})
    Nn = getattr(X, "Nn", None)
    if Nn is not None and Nn.d.get("display"):
        acro = DM._acro(Nn)
        cfg_now(X.M3, {"height": 2.4, "rot": 0})
        hfm = 0.0
        high = False
        for k in range(300):
            s._tick(0.05)
            hfm = max(hfm, (Nn.disp_rt or {}).get("hf", 0.0))
            high = high or any("high up" in x for x in src_whys(Nn, "fear")) or \
                Nn.mind.emotions.get("fear", 0.0) >= hfm * 0.6 * Nn.mind.react.get("fear", 1.0) > 0.05
        if acro > 0.3:
            check(hfm > 0.05 and high, "lifted to 2.4 m, someone who fears heights is afraid of it (acrophobia %.2f, height fear %.2f)" % (acro, hfm))
        else:
            note("the anxious one hardly fears heights (%.2f): the height check is skipped" % acro)
        cfg_now(X.M3, {"height": 0.8})
    for k in range(300):
        s._tick(0.05)
        if (An.d.get("aware") or {}).get(p.id, 0.0) >= 0.6 and k > 20:
            break
    anx0 = An.mind.emotions.get("anxiety", 0.0)
    aw = (An.d.get("aware") or {}).get(p.id, 0.0)
    ds.open_menu(X.conn, *M1)
    ctl = why = False
    for k in range(60):
        s._tick(0.05)
        ctl = ctl or bool(rt.get("ctl_on"))
        why = why or any("doing something to the device" in x for x in src_whys(An, "anxiety"))     # (before the town's noise crowds it out)
    check(ctl and why, "the player opening the stand's panel in their view (aware %.2f): anxious about what comes next (%.2f -> %.2f)"
          % (aw, anx0, An.mind.emotions.get("anxiety", 0)))
    X.s._handle(X.conn, {"t": "display_close"})
    tk(30)
    check(not rt.get("ctl_on"), "the panel closed: ready to notice the next time")


def sec_witnesses():
    from sentient.ai import actions as A
    from sentient.ai import display_mind as DM
    from sentient.ai import perception as P
    from sentient.sim import display_cfg as DC
    p, w, s, mgr, ds = X.p, X.w, X.s, X.mgr, X.ds
    An = X.An
    aid = An.id
    M1, M2, M4, gy = X.M1, X.M2, X.M4, X.gy
    late_morning()
    held_ids = {aid, getattr(getattr(X, "Bn", None), "id", None), getattr(getattr(X, "Nn", None), "id", None)}
    # ---- an onlooker with a clear line
    lookers = [o for o in adults(k=18, want=8) if o.profession not in ("guard", "soldier") and not (o.mind.rel.get(aid) or {}).get("kin")]
    O = use(lookers[0]) if lookers else None
    if O is not None:
        O.d.pop("seen_displayed", None)
        O.d.pop("display_seen", None)
        pos = [M1[0] + 0.5 - 6.0, gy, M1[2] + 0.5]
        freeze(O, 60.0, at=pos)
        O.yaw = math.atan2(-(M1[0] + 0.5 - pos[0]), -(M1[2] + 0.5 - pos[2]))
        eye_at = (M1[0] + 0.5, gy + DC.PLATE_H + An.d["display"]["h"] + 1.2, M1[2] + 0.5)
        vis = P.raycast_visibility(w, (pos[0], pos[1] + 1.62, pos[2]), eye_at)
        cat = DM._witness_cat(O, aid, mgr)
        O.mind.rel_of(p.id)["like"] = like_p0 = 0.0       # (what the town already thinks of the player set aside: this sight alone)
        for k in range(100):
            O.look = ("ent", aid)
            s._tick(0.05)
        check(vis > 0.5 and aid in (O.d.get("seen_displayed") or {}), "an onlooker with a clear line sees them (visibility %.2f)" % vis)
        check(any(m["kind"] == "witness" and "kidnapping" in m["text"] for m in O.mind.memories), "and remembers it as a kidnapping they saw")
        exp = {"close": ("anger", "fear"), "close_child": ("fear",), "brave": ("anger",), "afraid": ("fear",), "curious": ("curiosity",),
               "pious": ("anger", "disgust"), "shy": ("embarrassment",), "child": ("fear",)}[cat]
        check(any(src_whys(O, e) for e in exp) and any("hanging in a column of light" in x for x in src_whys(O, "surprise")),
              "feelings by who they are (%s: %s)" % (cat, {e: round(O.mind.emotions.get(e, 0), 2) for e in exp}))
        check(O.mind.rel_of(p.id)["like"] < like_p0, "and they think less of the captor (%.2f -> %.2f)" % (like_p0, O.mind.rel_of(p.id)["like"]))
        thaw(O)
        O.pos = [p.pos[0] + 40.0, p.pos[1], p.pos[2]]
    # ---- a guard
    guard = next((o for o in mgr.active.values() if o.alive and o.profession in ("guard", "soldier") and not o.d.get("display")
                  and o.id not in busy_ids() and o.id not in X.used and math.dist(o.pos, p.pos) < 140 and not o.body.unconscious), None)
    if guard is None:
        note("no guard about: the guard check is skipped")
    else:
        use(guard)
        guard.d.pop("seen_displayed", None)
        freeze(guard, 30.0, at=[M1[0] + 0.5, gy, M1[2] + 0.5 + 7.0])
        fought = False
        for k in range(120):
            guard.look = ("ent", aid)
            face_ent(guard, An)
            s._tick(0.05)
            cur = mgr.brains[guard.id].current if guard.id in mgr.brains else None
            if cur is not None and cur.name == "fight" and (cur.kw or {}).get("target") == p.id:
                fought = True
                break
            if aid in (guard.d.get("seen_displayed") or {}) and any(x.get("target") == p.id and (x.get("data") or {}).get("crime") == "kidnapping"
                                                               for x in guard.mind.intents.of("pursue")):
                fought = True                             # (the captor out of their sight: they go after them)
                break
        cur = mgr.brains[guard.id].current if guard.id in mgr.brains else None
        check(fought and not (cur is not None and cur.name == "fight" and (cur.kw or {}).get("target") == aid),
              "a guard who sees them goes for the captor - never for the held person")
        thaw(guard)
        br = mgr.brains.get(guard.id)
        if br:
            br.finish(mgr, interrupted=True)
        freeze(guard, 5000.0, at=[p.pos[0] - 70.0, p.pos[1] + 2.0, p.pos[2]])        # (out of the way of the other checks)
    # ---- the held person's child
    kid = None
    for o in mgr.active.values():
        if o.alive and 4 <= o.age < 16 and not o.d.get("display") and not o.body.unconscious and o.body.health() > 0.6 and not o.sleeping \
                and o.id not in X.used:
            par = [pid for pid, r in o.mind.rel.items() if r.get("kin") in ("mother", "father") and pid in mgr.active]
            par = [x for x in par if mgr.active[x].alive and mgr.active[x].age >= 18 and mgr.active[x].body.health() > 0.6
                   and x not in held_ids and not mgr.active[x].d.get("display") and not mgr.active[x].d.get("collar") and x in mgr.brains
                   and x not in busy_ids()]
            if par:
                kid = (o, mgr.active[par[0]])
                break
    if kid is None:
        note("no child of a grown-up about: the child check is skipped")
    else:
        child, parent = kid
        use(child)
        use(parent)
        Bn = getattr(X, "Bn", None)
        if Bn is not None and Bn.d.get("display"):
            ds.release(Bn, "menu")
            tk(2)
            Bn.pos = [M2[0] + 0.5 + 25.0, gy, M2[2] + 0.5]
        p.pos = [M2[0] + 3.5, gy, M2[2] + 0.5]
        cfg_now(M2, {"face": face_to(M2, p.pos), "rot": 0})
        Pn = catch_put(parent, M2)
        if Pn is None:
            note("couldn't hold the parent: the child check is skipped")
        else:
            child.d.pop("seen_displayed", None)
            freeze(child, 30.0, at=[M2[0] + 0.5 - 5.0, gy, M2[2] + 0.5])
            got_ = False
            for k in range(200):
                child.look = ("ent", Pn.id)
                face_ent(child, Pn)
                s._tick(0.05)
                got_ = got_ or any("they've got my" in x or "what are they doing to them" in x
                                   for x in src_whys(child, "fear") + src_whys(child, "sadness") + src_whys(child, "anxiety"))
            cat = DM._witness_cat(child, Pn.id, mgr)
            check(cat == "close_child" and got_ and Pn.id in (child.d.get("seen_displayed") or {}),
                  "the held person's own child reacts as their child (%s, age %.0f)" % (cat, child.age))
            thaw(child)
            ds.release(Pn, "menu")
            tk(2)
        stand_at(M1)
    # ---- a bystander who stares and walks away
    cands = [o for o in adults(k=16, want=10) if o.profession not in ("guard", "soldier")
             and DM._witness_cat(o, aid, mgr) in ("afraid", "curious", "pious", "shy")]
    V = use(cands[0]) if cands else None
    if V is None:
        note("nobody of the right kind about: the bystander check is skipped")
    else:
        vpos = [M1[0] + 0.5, gy, M1[2] + 0.5 + 8.0]
        cfg_now(M1, {"face": face_to(M1, vpos), "rot": 0})
        V.d.pop("seen_displayed", None)
        V.mind.intents.items = [it for it in V.mind.intents.items if it.get("kind") != "report"]
        freeze(V, 400.0, at=vpos)
        (An.disp_rt or {}).get("watchers", {}).pop(V.id, None)
        V.d.pop("promised", None)
        p.pos = [M1[0] + 0.5, gy, M1[2] + 0.5 - 26.0]               # the captor away behind them: their eyes are free
        like_v0 = An.mind.rel_of(V.id)["like"]
        for k in range(900):                                         # 45 s in view
            V.look = ("ent", aid)
            face_ent(V, An)
            V.mind.intents.items = [it for it in V.mind.intents.items if it.get("kind") != "report"]
            s._tick(0.05)
        w_ = (An.disp_rt or {}).get("watchers", {}).get(V.id)
        V.pos = [p.pos[0] + 70.0, gy + 5, p.pos[2] + 70.0]
        freeze(V, 400.0)
        tk(1500)                                                     # 75 s gone
        like_v1 = An.mind.rel_of(V.id)["like"]
        check(w_ is not None and like_v1 <= like_v0 - 0.1, "a bystander who stared for 45 s and walked off is liked less (%.2f -> %.2f)"
              % (like_v0, like_v1))
        check(any(m["kind"] == "captive" and "just walked away" in m["text"] and m.get("who") == V.id for m in An.mind.memories),
              "and remembered: '%s saw me hanging there and just walked away'" % V.d["first"])
        thaw(V)
        stand_at(M1)
        cfg_now(M1, {"face": face_to(M1, p.pos), "rot": 0})
    # ---- someone who pleads with the captor for them
    cands = [o for o in adults(k=16, want=10) if o.profession not in ("guard", "soldier")]
    Ipl = use(cands[0]) if cands else None
    if Ipl is not None:
        like_i0 = An.mind.rel_of(Ipl.id)["like"]
        Ipl.pos = [p.pos[0] + 5.0, gy, p.pos[2] + 1.0]
        Ipl.d.pop("interceded", None)
        br = mgr.brains[Ipl.id]
        br.finish(mgr, interrupted=True)
        started = br.switch(A.Intercede(held=aid), mgr)
        hold_brain(Ipl)
        t0 = s.clock.t
        Ipl.next_think = s.clock.t + 40.0
        for k in range(600):
            s._tick(0.05)
            if not isinstance(br.current, A.Intercede) and k > 20:
                break
        check(started and An.mind.rel_of(Ipl.id)["like"] >= like_i0 + 0.2, "someone pleads with the captor for them: liked more (%.2f -> %.2f)"
              % (like_i0, An.mind.rel_of(Ipl.id)["like"]))
        check(bool(set(lines_of(Ipl.id, t0)) & variants("intercede", name=An.d["first"])), "the plea is heard")
        check(any(m["kind"] == "kindness" and "begged them to let me go" in m["text"] for m in An.mind.memories), "remembered as a kindness")
        tk(60)
        check(any(x.startswith("Thank you, ") for x in lines_of(aid, t0)), "and thanked")
        thaw(Ipl)
    # ---- the curious and an empty stand
    late_morning()
    cur_ = [o for o in adults(k=16, want=14) if o.tags.get("curious", 0) + o.tags.get("intellectual", 0) > 0.5 and o.profession not in ("guard", "soldier")
            and not o.sleeping]
    if not cur_:
        note("nobody curious enough about: the device check is skipped")
        return
    C_ = use(max(cur_, key=lambda o: o.tags.get("curious", 0) + o.tags.get("intellectual", 0)))
    C_.d.pop("seen_device", None)
    C_.d.pop("device_nudge", None)
    C_.mind.intents.items = [x for x in C_.mind.intents.items if x.get("kind") != "report"]
    for e_ in ("fear", "anxiety"):
        C_.mind.emotions[e_] = min(C_.mind.emotions.get(e_, 0.0), 0.1)
    b_ = C_.body
    b_.hunger, b_.thirst, b_.energy, b_.bladder = min(b_.hunger, 0.2), min(b_.thirst, 0.2), max(b_.energy, 0.8), min(b_.bladder, 0.2)
    br = mgr.brains[C_.id]
    br.finish(mgr, interrupted=True)
    C_.pos = [M4[0] + 0.5 - 6.0, gy, M4[2] + 0.5]
    C_.vel = [0.0, 0.0, 0.0]
    C_.yaw = math.atan2(-(M4[0] + 0.5 - C_.pos[0]), -(M4[2] + 0.5 - C_.pos[2]))
    freeze(C_, 3.0)
    saw = False
    for k in range(80):
        s._tick(0.05)
        saw = saw or bool(C_.d.get("device_nudge"))
    check(saw, "a curious person 6 m from an empty stand notices it")
    check(any(m["kind"] == "noticed" and "strange glowing plate" in m["text"] for m in C_.mind.memories), "and it becomes something to talk about")
    thaw(C_)
    # (the town is in uproar by now - screams and a guard's gunshots send anyone into hiding: for this look at the
    # device itself they hear none of it)
    mgr.hear_noise = lambda pos, loud, kind, src: None
    mgr.noises = []
    offered = examined = False
    try:
        for k in range(1200):
            s._tick(0.05)
            offered = offered or any(sc[1] == "examine" for sc in (br.last_scores or [])[:8])
            cur = br.current
            if cur is not None and cur.name == "examine":
                examined = True
                break
    finally:
        del mgr.hear_noise
    check(examined or offered, "they go and look it over (Examine %s)" % ("chosen" if examined else "offered among their choices; " + str((br.last_scores or [])[:3])))


def sec_sight():
    p, s, mgr = X.p, X.s, X.mgr
    An, M1 = X.An, X.M1
    stand_at(M1, dx=4.0, dz=0.5)
    cfg_now(M1, {"rot": 30})
    tk(20)
    toward = math.atan2(-(p.pos[0] - An.pos[0]), -(p.pos[2] - An.pos[2]))
    An.d.setdefault("aware", {})[p.id] = 0.0
    for k in range(8):
        An.yaw = toward
        An.look = None
        mgr._perceive(An, s.clock.t)
    a_face = (An.d.get("aware") or {}).get(p.id, 0.0)
    for k in range(10):
        An.yaw = toward + math.pi
        An.look = None
        mgr._perceive(An, s.clock.t)
    a_away = (An.d.get("aware") or {}).get(p.id, 0.0)
    check(a_face > 0.6 and a_away < a_face, "turned toward the player they see them (%.2f); turned away, it fades (%.2f)" % (a_face, a_away))
    pk = {}
    for veil in (0.0, 1.0):
        cfg_now(M1, {"veil": veil, "rot": 0})
        tk(3)
        An.p_seen = 0.0
        best = 0.0
        peye = (p.pos[0], p.pos[1] + 1.62, p.pos[2])
        for k in range(2):
            p.yaw = math.atan2(-(An.pos[0] - p.pos[0]), -(An.pos[2] - p.pos[2]))
            p.pitch = math.atan2(An.pos[1] + 1.2 - peye[1], max(0.1, math.hypot(An.pos[0] - p.pos[0], An.pos[2] - p.pos[2])))
            mgr._watched(An, An.d.get("aware") or {}, s.clock.daylight())
            best = max(best, getattr(An, "p_seen", 0.0))
        pk[veil] = best
    check(pk[1.0] < pk[0.0] * 0.6, "a veil of 1.0 hides them from the player's eyes (seen %.2f, against %.2f with no veil)" % (pk[1.0], pk[0.0]))
    cfg_now(M1, {"veil": 0.15, "rot": 0, "face": face_to(M1, p.pos)})


def sec_conversation():
    from sentient.ai import social as SOC
    p, s, mgr, conn, ws, app = X.p, X.s, X.mgr, X.conn, X.ws, X.app
    An, M1 = X.An, X.M1
    aid = An.id
    stand_at(M1)
    tk(40)
    check(mgr.wont_stop_for_player(An) is None, "a held person always answers")
    ws.out.clear()
    s._handle(conn, {"t": "npc_interact", "id": aid})
    menu = [m for m in ws.out if m.get("t") == "npc_menu" and m.get("id") == aid]
    mm = menu[-1]["menu"] if menu else []
    check(menu and "release" in mm and "field" in mm and not ({"ask_follow", "flirt", "hug", "give", "trade", "touch_arm", "push"} & set(mm)),
          "their menu: Release from the field and Field settings - no follow, flirt, hug, give or trade (%s)" % mm)
    greet = [m.get("text") for m in ws.out if m.get("t") == "say" and m.get("id") == aid]
    check(greet and greet[-1] in variants("greet"), "a greeting from the field (%s)" % greet[-1:])
    inv0 = json.dumps(An.inv.to_json(), sort_keys=True)
    pinv0 = json.dumps(p.inv.to_json(), sort_keys=True)
    ws.out.clear()
    for a_ in ("give", "hug", "flirt"):
        s._handle(conn, {"t": "npc_action", "id": aid, "a": a_, "slot": p.hotbar})
    check(json.dumps(An.inv.to_json(), sort_keys=True) == inv0 and json.dumps(p.inv.to_json(), sort_keys=True) == pinv0
          and any("cuffs" in (m.get("text") or "") for m in ws.out if m.get("t") == "notify"), "give, hug and flirt refused; nothing changes hands")

    def talk(text):
        ws.out.clear()
        s._handle(conn, {"t": "npc_talk", "id": aid, "text": text})
        r = [m for m in ws.out if m.get("t") == "npc_reply" and m.get("id") == aid]
        return (r[-1].get("text"), r[-1].get("action")) if r else (None, None)
    txt, act = talk("Follow me.")
    check(txt in variants("reply_cant") and act == "none" and aid not in p.party, "'follow me': they can't (%s)" % txt)
    txt, act = talk("How do you feel?")
    check(txt and txt.startswith("Honestly? I feel") and " - " in txt and not BODY_WORDS.search(txt),
          "'how do you feel': a feeling and its why, in words that never name the body's shape (%s)" % txt)
    txt, act = talk("Would you like to have a drink with me sometime?")
    check(txt in variants("reply_flirt"), "a flirt is turned down outright (%s)" % txt)
    txt, act = talk("Don't worry, I'll let you go soon.")
    check(txt in variants("reply_hope") and (An.disp_rt or {}).get("promised_t") is not None, "words of release: hope (%s)" % txt)
    trust0 = An.mind.rel_of(p.id)["trust"]
    t0 = s.clock.t
    An.disp_rt["promised_t"] = s.clock.t - 121.0
    tk(60)
    check((An.mind.rel_of(p.id)["trust"] < trust0 or trust0 <= 1e-6) and set(lines_of(aid, t0)) & variants("reply_lied")
          and any("they lied" in x for x in src_whys(An, "anger")), "a promise not kept: trusted less (%.2f -> %.2f), angry, and they say so"
          % (trust0, An.mind.rel_of(p.id)["trust"]))
    s.mature_ack = True
    app.settings["gameplay"]["strong_language"] = True
    per = SOC.persona_prompt(An, mgr, p.name, p.id)
    check("alien device" in per and p.name in per and "cannot move" in per, "the persona knows where they are, who did it and that they cannot move")
    bw = BODY_WORDS.findall(per)
    check(not bw and "Never anything sexual" in per and "The only actions you can take are none, cry, nod or laugh" in per,
          "it never names the body's shape (%s), lists the only actions possible and ends 'Never anything sexual'" % (bw or "none"))
    check("Mature themes are allowed" in per and "never anything sexual" in per.split("Mature themes are allowed")[1],
          "with the 18+ notice accepted and Strong language on: the mature rule (never anything sexual)")
    app.settings["gameplay"]["strong_language"] = False
    check("Mature themes" not in SOC.persona_prompt(An, mgr, p.name, p.id), "Strong language off: no mature rule")
    app.settings["gameplay"]["strong_language"] = True
    other = next((o for o in mgr.active.values() if o.alive and not o.d.get("display") and not o.d.get("trauma") and o.age >= 18), None)
    if other is not None:
        po = SOC.persona_prompt(other, mgr, p.name, p.id)
        check("captive in an alien device" not in po and "Mature themes" not in po and "Something terrible" not in po,
              "nobody else's persona changes")


def sec_mature_lines():
    from sentient.ai import display_lines as DL
    from sentient.ai import rating
    s, mgr, app = X.s, X.mgr, X.app
    An = X.An
    rng = random.Random(5)
    s.mature_ack = True
    app.settings["gameplay"]["strong_language"] = True
    check(rating.mature(mgr) and rating.mature(s), "the 18+ notice accepted and Strong language on: mature")
    picks = [DL.pick(mgr, "struggle", An, rng=rng) for _ in range(40)]
    mat = {pr[1] for pr in DL.LINES["struggle"]}
    pla = {pr[0] for pr in DL.LINES["struggle"]}
    check(sum(x in mat for x in picks) > 20 and any(x in pla for x in picks), "mature on: mostly the mature variant of each pair (%d of 40)"
          % sum(x in mat for x in picks))
    app.settings["gameplay"]["strong_language"] = False
    picks = [DL.pick(mgr, "struggle", An, rng=rng) for _ in range(30)]
    check(all(x in pla for x in picks) and not rating.mature(mgr), "Strong language off: the plain lines only")
    app.settings["gameplay"]["strong_language"] = True
    s.mature_ack = False
    picks = [DL.pick(mgr, "struggle", An, rng=rng) for _ in range(30)]
    check(all(x in pla for x in picks) and not rating.mature(mgr), "the 18+ notice not accepted in the browser that joined: the plain lines only")
    s.mature_ack = True
    bad = []
    n_lines = 0
    for key, v in DL.LINES.items():
        for lst in (v.values() if isinstance(v, dict) else [v]):
            for pair in lst:
                for x in pair:
                    n_lines += 1 if x else 0
                    if x and (FORBIDDEN.search(x) or BODY_WORDS.search(x)):
                        bad.append((key, x))
    check(not bad and n_lines > 300, "none of the %d lines names the body or anything sexual (%s)" % (n_lines, bad[:3]))


def sec_time_held():
    from sentient.ai import display_mind as DM
    from sentient.life.memory import GAME_HOUR, GAME_DAY
    p, s, mgr = X.p, X.s, X.mgr
    An, M1 = X.An, X.M1
    aid = An.id
    stand_at(M1)
    cfg_now(M1, {"face": face_to(M1, p.pos), "rot": 0})
    dA = An.d["display"]
    dA["t"] = round(dA["t"] - 9 * GAME_HOUR, 1)              # (as if they had hung there nine game hours)
    tk(30)
    check("stasis8h" in dA.get("flags", []) and any(m["kind"] == "uncanny" and "without hunger, thirst or sleep" in m["text"] for m in An.mind.memories),
          "hours in the light: they notice it holds their body still")
    t0 = s.clock.t
    DM.on_return(mgr, An, 1.2 * GAME_DAY)
    ret_line = False
    for k in range(200):
        s._tick(0.05)
        if set(lines_of(aid, t0)) & variants("return"):
            ret_line = True
            break
    check(ret_line, "back after a long absence: the first face they see hears about it")
    check(any("nobody came for so long" in x for x in src_whys(An, "loneliness")) or An.mind.emotions.get("loneliness", 0) > 0.2,
          "lonely after it (%.2f)" % An.mind.emotions.get("loneliness", 0))
    check(any(m["kind"] == "captive" and "left hanging in the light for a long time, alone" in m["text"] for m in An.mind.memories),
          "a game day alone in it is remembered")


def sec_release():
    from sentient.ai import nav
    p, w, s, mgr, conn, ds = X.p, X.w, X.s, X.mgr, X.conn, X.ds
    An, M1 = X.An, X.M1
    aid = An.id
    stand_at(M1)
    plate = (M1[0] + 0.5, M1[2] + 0.5)
    s._handle(conn, {"t": "display_release", "x": M1[0], "y": M1[1], "z": M1[2]})
    smA = mgr.index[aid]
    hd = math.hypot(An.pos[0] - plate[0], An.pos[2] - plate[1])
    cellA = (int(math.floor(An.pos[0])), int(math.floor(An.pos[1] + 0.05)), int(math.floor(An.pos[2])))
    check(not An.d.get("display") and not smA.get("display") and not smA.get("pinned") and not (w.get_tile(*M1) or {}).get("occ"),
          "released from the panel: the record, the index and the tile agree")
    check(0.8 <= hd <= 2.6 and nav.node_ok(w, *cellA) and not nav.embedded(w, An.pos) and not An.body.unconscious,
          "set down beside the plate (%.2f m), on a standable cell, awake" % hd)
    check(any(m["kind"] == "captive" and "held me in a column of light" in m["text"] for m in An.mind.memories), "they remember who held them in a column of light")
    rep = An.mind.intents.top("report")
    check(rep is not None and (rep.get("data") or {}).get("crime") == "kidnapping" and rep.get("target") == p.id, "and mean to report the kidnapping")
    off = An.d.get("display_off") or {}
    check(off.get("how") in ("flee", "rage", "relief", "cold", "shaken"), "how they take it: %s" % off.get("how"))
    cur = mgr.brains[aid].current
    check(cur is not None and cur.name in ("flee", "fight", "emote", "disoriented"), "and what they do (%s)" % (cur.name if cur else None))
    evs = [e for e in (An.d.get("trauma") or {}).get("ev", []) if e.get("k") == "display"]
    check(evs and not evs[0].get("open") and evs[0].get("cue") == "display_stand" and evs[0]["s"] > 0.2,
          "the harm it leaves them with (trauma %.2f)" % (evs[0]["s"] if evs else -1))
    lo = 1.0
    for k in range(600):
        s._tick(0.05)
        if k % 20 == 0:
            lo = min(lo, (An.d.get("captive") or {}).get("b", 0.0))
    check(lo < 0.4, "out of the field, the captivity belief fades (%.2f)" % lo)
    Nn = getattr(X, "Nn", None)
    if Nn is not None and Nn.d.get("display"):
        b_ = Nn.body
        for k in range(40):
            b_.parts["head"]["hp"] = b_.parts["head"]["max"]
            b_.organs["brain"] = 1.0
            if "knockout" in b_.hit("head", 13.0, "blunt"):
                break
        tk(4)
        was_out = b_.unconscious
        ds.release(Nn, "menu")
        check(was_out and not b_.unconscious and b_.consciousness >= 0.6 and not Nn.d.get("display"), "let go while knocked out cold: set down awake")


def sec_rescue():
    from sentient.ai import actions as A
    from sentient.ai import display_mind as DM
    p, s, mgr, gy = X.p, X.s, X.mgr, X.gy
    M4 = X.M4
    late_morning()
    DM.rescue_candidates = X.real_rescue
    try:
        ppl = adults(k=20, want=8)
        R0 = use(next((o for o in ppl if o.profession not in ("guard", "soldier")), None))
        stand_at(M4)
        cfg_now(M4, {"face": face_to(M4, p.pos), "rot": 10})
        Rn = catch_put(R0, M4) if R0 is not None else None
        if not check(Rn is not None, "someone held for the rescue"):
            return
        kinds = [o for o in adults(k=16, want=10) if o.tags.get("kind", 0) > 0.4 and o.body.health() > 0.6]
        K = max(kinds, key=lambda o: o.tags.get("kind", 0) + o.stats.get("courage", 0.5)) if kinds else None
        p.pos = [M4[0] + 40.5, gy, M4[2] + 0.5]                     # the captor 40 m away
        if K is not None:
            K.pos = [M4[0] + 0.5 - 10.0, gy, M4[2] + 0.5]
            K.next_think = s.clock.t
        rescuer = None
        for k in range(2400):
            s._tick(0.05)
            if k % 10 == 0:
                for o in mgr.active.values():
                    br = mgr.brains.get(o.id)
                    if br is not None and br.current is not None and br.current.name == "free_field":
                        rescuer = rescuer or o.id
            if not Rn.d.get("display"):
                break
        natural = rescuer is not None and not Rn.d.get("display")
        if not natural and Rn.d.get("display"):
            K = K if (K is not None and K.id in mgr.brains) else next((o for o in adults(k=16) if o.id in mgr.brains), None)
            note("nobody came of their own accord in 2 minutes: the rescue run by a chosen kind grown-up (%s)" % (K.name if K else None))
            if K is not None:
                K.d.pop("free_gaveup", None)
                K.pos = [M4[0] + 0.5 - 3.0, gy, M4[2] + 0.5]
                K.d.setdefault("help_heard", {})[Rn.id] = [M4[0] + 0.5, gy + 1.0, M4[2] + 0.5, s.clock.t]
                got = []
                DM._rescue_candidates(mgr, K, lambda sc, cls, why, **kw: got.append((sc, cls, kw)))
                free = [g for g in got if g[1] is A.FreeFromField]
                if free:
                    kw = free[0][2]
                else:
                    r_ = mgr.field_rescue_target(K)
                    kw = {"rescue": r_[0], "stand": r_[1], "spot": r_[2]}
                br = mgr.brains[K.id]
                br.finish(mgr, interrupted=True)
                br.switch(A.FreeFromField(**kw), mgr)
                hold_brain(K)
                K.next_think = s.clock.t + 60.0
                rescuer = K.id
                for k in range(1200):
                    s._tick(0.05)
                    if not Rn.d.get("display"):
                        break
                free_brain(K)
        off = Rn.d.get("display_off") or {}
        check(not Rn.d.get("display") and off.get("why") == "rescued", "freed by someone from the town (%s, %s)" % (
            mgr.name_of(rescuer) if rescuer else None, "of their own accord" if natural else "by hand"))
        esc = [m for m in Rn.mind.memories if m["kind"] == "escape" and "got me out of the light" in m["text"]]
        rescuer = esc[-1].get("who") if esc else rescuer
        if rescuer and not Rn.d.get("display"):
            ro = mgr.active.get(rescuer)
            check(Rn.mind.rel_of(rescuer)["like"] >= 0.3 and Rn.mind.emotions.get("gratitude", 0) > 0.2 and esc,
                  "grateful to them, and they remember who got them out of the light (like %.2f)" % Rn.mind.rel_of(rescuer)["like"])
            check(ro is not None and any(m["kind"] == "rescue" and "strange glowing device" in m["text"] for m in ro.mind.memories),
                  "the rescuer remembers it too")
        X.Rn = Rn
    finally:
        DM.rescue_candidates = lambda ctx, n, add: None


def sec_trauma():
    from sentient.ai import actions as A
    from sentient.ai import trauma as TR
    from sentient.life.memory import GAME_DAY
    p, s, mgr, ds, gy = X.p, X.s, X.mgr, X.ds, X.gy
    An, M1 = X.An, X.M1
    now = s.clock.t
    rec = An.d.get("trauma") or {}
    if check(bool(rec.get("ev")), "the person let go from the field carries a trauma record"):
        e0 = max(rec["ev"], key=lambda e: e["s"])
        s0 = e0["s"]
        rec["tl"] = now - 3.8 * GAME_DAY
        TR.tick(mgr, An, now)
        check(e0["s"] <= s0 * 0.5 + 1e-9, "with nearly four game days gone it has halved at least (%.3f -> %.3f)" % (s0, e0["s"]))
    Z = use(next((o for o in adults(k=18) if not o.d.get("trauma")), None))
    if Z is None:
        note("nobody left for the trauma checks")
        return
    stand_at(M1)
    Z.pos = [p.pos[0] - 3.0, p.pos[1], p.pos[2]]
    TR.add(Z, "display", p.id, 0.8, now, cue="display_stand")
    Z.d["lkp"] = dict(Z.d.get("lkp") or {})
    Z.d["lkp"][p.id] = ([round(v, 2) for v in p.pos], now, True)
    got = []
    TR.candidates(mgr, Z, lambda sc, cls, why, **kw: got.append((sc, cls, kw)))
    check(any(g[1] is A.Flee and g[2].get("threat") == p.id for g in got), "held hard (0.8) and the one who did it 3 m away: they keep away (Flee)")
    Z.d["trauma"]["ev"][0]["s"] = 0.3
    Z.d["trauma"]["av"] = None
    got = []
    TR.candidates(mgr, Z, lambda sc, cls, why, **kw: got.append((sc, cls, kw)))
    check(not got, "at 0.3: no avoidance")
    Z.d["trauma"]["ev"][0]["s"] = 0.8
    Z.sleeping = True
    Z.mind.emotions["fear"] = 0.0
    dreams0 = sum(1 for m in Z.mind.memories if m["kind"] == "dream")
    fmax_ = 0.0
    tz = now
    for k in range(240):
        tz += 5.0
        TR.tick(mgr, Z, tz)
        fmax_ = max(fmax_, Z.mind.emotions.get("fear", 0.0))
    dr = [m for m in Z.mind.memories if m["kind"] == "dream"]
    check(len(dr) > dreams0 and all("private" in m["tags"] for m in dr), "nightmares while asleep, kept to themselves (%d)" % (len(dr) - dreams0))
    tsd = sorted(m["t"] for m in dr)
    check(all(b - a >= GAME_DAY / 2 - 1 for a, b in zip(tsd, tsd[1:])) and fmax_ < 0.6, "at most one every half game day, never waking them (fear %.2f)" % fmax_)
    Z.sleeping = False
    Z.d["trauma"]["ev"][0]["s"] = 0.8
    Z.d["trauma"]["fl"] = {}
    Z.d.setdefault("aware", {})[p.id] = 0.9
    TR.tick(mgr, Z, tz + 5.0)
    check(Z.d["trauma"]["fl"].get(p.id) is not None and any("Not them" in t_ for _, t_ in Z.mind.thoughts[-3:])
          and (any("it's them" in x for x in src_whys(Z, "fear") + src_whys(Z, "anxiety")) or Z.mind.emotions.get("fear", 0) > 0.36),
          "a flashback at the sight of the one who did it")
    f1 = Z.d["trauma"]["fl"].get(p.id)
    TR.tick(mgr, Z, tz + 60.0)
    check(Z.d["trauma"]["fl"].get(p.id) == f1, "not again for ten minutes")
    Z.d["trauma"]["dv"] = None
    Z.pos = [M1[0] + 0.5 - 5.0, gy, M1[2] + 0.5]
    Z.mind.sources.pop("anxiety", None)
    anx_before = Z.mind.emotions.get("anxiety", 0.0)
    ds._trauma_step(s.clock.t)
    check(Z.d["trauma"].get("dv") is not None and any("Don't look at it" in t_ for _, t_ in Z.mind.thoughts[-3:])
          and (any("that device" in x for x in src_whys(Z, "anxiety")) or anx_before >= 0.3),
          "uneasy near a Display Stand (anxiety %.2f)" % Z.mind.emotions.get("anxiety", 0.0))
    sZ = Z.d["trauma"]["ev"][0]["s"]
    TR.kindness(Z, "someone_else", 1.0)
    s1 = Z.d["trauma"]["ev"][0]["s"]
    TR.kindness(Z, p.id, 1.0)
    check(abs(s1 - sZ * 0.95) < 1e-3 and abs(Z.d["trauma"]["ev"][0]["s"] - s1) < 1e-9, "kindness from others eases it - the captor's gifts don't")
    per = TR.persona(Z, mgr)
    check("Something terrible happened to you" in per and p.name in per, "the persona knows it still haunts them")


def sec_scope():
    """The user's scope: the trauma model is fed by the stand alone.  The collar, the chain on a hook, being locked in
    and the capsule feed none of it and behave as they always did."""
    from sentient.ai import nav
    from sentient.world import blocks as B
    from test_captivity import build_room, flat_spot
    p, w, s, mgr, conn, ws = X.p, X.w, X.s, X.mgr, X.conn, X.ws
    # ---- in the code: only the stand's own modules add to it
    feeders = set()
    for dp, dn, fn in os.walk(os.path.join(ROOT, "sentient")):
        for f in fn:
            if f.endswith(".py"):
                path = os.path.join(dp, f)
                with open(path, encoding="utf-8") as fh:
                    if re.search(r"\b(TR|trauma)\.(add|exposure|bump)\(", fh.read()):
                        feeders.add(os.path.relpath(path, ROOT).replace(os.sep, "/"))
    check(feeders and feeders <= {"sentient/sim/display.py", "sentient/ai/display_mind.py"},
          "only the stand's own modules feed the trauma model (%s)" % sorted(feeders))
    late_morning()
    stand_at(X.M1, dx=-6.0, dz=0.5)
    csl = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "npc_collar"), None)
    if csl is not None and csl != 7:
        p.inv.slots[7], p.inv.slots[csl] = p.inv.slots[csl], p.inv.slots[7]
    # ---- the collar on and off
    Q = use(next((o for o in adults(k=20) if not o.d.get("trauma")), None))
    if Q is not None:
        mgr.brains[Q.id].finish(mgr, interrupted=True)
        Q.pos = [p.pos[0] + 1.5, p.pos[1], p.pos[2] + 0.5]
        p.hotbar = 7
        s._handle(conn, {"t": "collar", "id": Q.id})
        on = bool(Q.d.get("collar")) and p.leash == Q.id
        tk(100)
        Q.pos = [p.pos[0] + 1.5, p.pos[1], p.pos[2] + 0.5]
        s._handle(conn, {"t": "collar", "id": Q.id})
        tk(5)
        check(on and not Q.d.get("collar") and p.leash is None, "the collar on (the chain in hand) and off again, as before")
        check(not Q.d.get("trauma"), "the collar feeds no trauma")
        check(any(m["kind"] == "captive" and "kept me on a chain" in m["text"] for m in Q.mind.memories[-4:]) and (Q.d.get("collar_off") or {}).get("how"),
              "the collar's own memory among the last four and its own way of taking it (%s), as before" % (Q.d.get("collar_off") or {}).get("how"))
    # ---- the chain on a hook
    Q2 = use(next((o for o in adults(k=20) if not o.d.get("trauma")), None))
    if Q2 is not None:
        mgr.brains[Q2.id].finish(mgr, interrupted=True)
        c = nav.nearest_standable(w, int(math.floor(p.pos[0])), int(math.floor(p.pos[1])), int(math.floor(p.pos[2])), 2)
        p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
        Q2.pos = [p.pos[0] + 1.2, p.pos[1], p.pos[2] + 0.4]
        p.hotbar = 7
        s._handle(conn, {"t": "collar", "id": Q2.id})
        post = None
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (0, 2)):
            x, y, z = c[0] + dx, c[1] + 1, c[2] + dz
            if w.get(x, y, z) == 0 and w.get(x + 1, y, z) == 0:
                w.set(x, y, z, X.stone, 0, X.cause)
                post = (x, y, z)
                break
        hooked = False
        if post is not None and Q2.d.get("collar"):
            s._handle(conn, {"t": "collar_hook", "x": post[0], "y": post[1], "z": post[2], "face": 5})
            hooked = bool((Q2.d.get("collar") or {}).get("hook"))
            tk(200)
            s._handle(conn, {"t": "collar_unhook", "id": Q2.id})
            back = p.leash == Q2.id
            sl = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "npc_collar"), None)
            if sl is not None and sl != 7:
                p.inv.slots[7], p.inv.slots[sl] = p.inv.slots[sl], p.inv.slots[7]
            p.hotbar = 7
            Q2.pos = [p.pos[0] + 1.2, p.pos[1], p.pos[2] + 0.4]
            s._handle(conn, {"t": "collar", "id": Q2.id})
            tk(5)
            check(hooked and back and not Q2.d.get("collar"), "the chain fixed to a hook, taken back and the collar off, as before")
            check(not Q2.d.get("trauma"), "the chain on a hook feeds no trauma")
            w.set(post[0], post[1], post[2], 0, 0, X.cause)
        else:
            note("no post for the hook: the chain check is skipped")
    # ---- the capsule and being locked in: set down out of a capsule inside a sealed box, then a wall opened
    spot2 = flat_spot(w, B, nav, p.pos[0] - 16, p.pos[2] + 10, 5, X.houses + [(X.M1[0], X.M1[2]), (X.S1[0], X.S1[2])])
    m2 = use(next((o for o in adults(k=18) if not o.d.get("trauma")), None))
    if spot2 is None or m2 is None:
        note("no spot or nobody for the sealed box: that check is skipped")
        return
    x1, y1, z1 = spot2
    build_room(w, B, p.id, x1, y1, z1, inner=3, wall="stone", door=None)
    c = nav.nearest_standable(w, int(m2.pos[0]) + 1, int(m2.pos[1]), int(m2.pos[2]), 2)
    p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
    mgr.brains[m2.id].finish(mgr, interrupted=True)
    s._handle(conn, {"t": "capsule", "op": "capture", "id": m2.id})
    p.pos = [x1 + 1.5, y1 + 4.5, z1 - 3.5]
    s._handle(conn, {"t": "capsule", "op": "release", "x": x1 + 1, "y": y1, "z": z1 + 1, "id": m2.id})
    m2 = mgr.active.get(m2.id)
    if not check(m2 is not None and math.dist(m2.pos, (x1 + 1.5, y1, z1 + 1.5)) < 1.5, "someone set down out of a capsule inside a sealed stone box"):
        return
    cur = mgr.brains[m2.id].current
    check(cur is not None and cur.name == "disoriented" and m2.d.get("placed"), "dazed and out of place, as before (%s)" % (cur.name if cur else None))
    b2 = 0.0
    for k in range(1600):
        s._tick(0.05)
        b2 = max(b2, (m2.d.get("captive") or {}).get("b", 0.0))
        if b2 > 0.65 and k > 400:
            break
    check(b2 > 0.65 and not m2.d.get("trauma"), "they believe they are held (%.2f) - and nothing is fed to the trauma model" % b2)
    for y in (y1, y1 + 1):
        s.break_block(x1 + 3, y, z1 + 1, cause=("player", p.id), drop=False)
    out_t = None
    for k in range(1200):
        s._tick(0.05)
        if out_t is None and m2.pos[0] > x1 + 3.2:
            out_t = k
        if out_t is not None and k > out_t + 40:
            break
    check(out_t is not None and any(m.get("kind") == "escape" for m in m2.mind.memories[-8:]),
          "a wall opened: they get out, relieved, and remember it, as before (after %.1f s)" % ((out_t or 0) * 0.05))
    check(not m2.d.get("trauma"), "getting out of being locked in and the capsule feed no trauma either")


def sec_nobody_else():
    mgr, w = X.mgr, X.w
    M1 = X.M1
    far = next((o for o in mgr.active.values() if o.alive and not o.d.get("display") and not o.d.get("display_seen")
                and not o.d.get("device_nudge") and not o.d.get("trauma") and math.dist(o.pos, (M1[0], X.gy, M1[2])) > 60 and o.id in mgr.brains), None)
    if far is None:
        note("nobody far from it all: that check is skipped")
        return
    names = {c[1].name for c in mgr.brains[far.id].candidates(mgr)}
    check(not names & {"intercede", "examine", "free_field", "displayed"}, "someone far from it all is offered none of the stand's actions")


SECTIONS = [("the starter kit", sec_kit), ("placing", sec_placing), ("putting someone in", sec_putting_in),
            ("a collared person; sight through the field; the rescue plumbing", sec_collar_sight_rescue), ("never both", sec_never_both),
            ("stasis", sec_stasis), ("the sheath and the safety rules", sec_safety), ("settings", sec_settings), ("the room", sec_room),
            ("walkers", sec_walkers), ("five held at once", sec_cost), ("every way out", sec_ways_out), ("the background", sec_background),
            ("the mind over a run", sec_mind_run), ("two temperaments", sec_temperaments), ("reactions to the settings", sec_reactions),
            ("others see them", sec_witnesses), ("sight while turning", sec_sight), ("conversation", sec_conversation),
            ("the plain and the mature lines", sec_mature_lines), ("time held; back after a long absence", sec_time_held),
            ("release and its aftermath", sec_release), ("a rescue", sec_rescue), ("the trauma the field leaves", sec_trauma),
            ("scope: the collar, the chain, being locked in and the capsule feed no trauma", sec_scope),
            ("nobody else", sec_nobody_else)]


def run_section(name, fn):
    print("-- " + name, flush=True)
    try:
        fn()
    except Exception:
        traceback.print_exc()
        check(False, "%s: the checks ran to the end" % name)


def server_part(seed, data):
    if setup(seed, data) is None:
        return False
    for name, fn in SECTIONS:
        if name == "the mind over a run":
            print("-- four more stands for the mind", flush=True)
            if not mind_ground():
                return True
        run_section(name, fn)
    return True


# ================================================================================================== 3. save and reload
def before_save():
    """What the reload must keep: someone held at S1 (and their meters, place, settings, limits), someone held under the
    sheath at S4, an empty stand with its own settings at S3, a preset, exactly one stand in the pack."""
    from sentient.items import items as I
    p, w, ds, mgr, s = X.p, X.w, X.ds, X.mgr, X.s
    S1, S3, S4 = X.S1, X.S3, X.S4
    from sentient.items import clothing as C
    late_morning()
    hid = (w.get_tile(*S1) or {}).get("occ")
    if not hid or hid not in mgr.active:
        o = use(adults(k=20)[0])
        catch_put(o, S1)
        hid = o.id
    hn = mgr.active.get(hid)
    for k in range(1600):                                  # (held long enough to know it, and who did it)
        cap = (hn.d.get("captive") or {}) if hn is not None else {}
        if cap.get("b", 0.0) > 0.45 and cap.get("by"):
            break
        s._tick(0.05)
    for c in (S3, S4):
        occ = (w.get_tile(*c) or {}).get("occ")
        if occ and occ in mgr.active:
            ds.release(mgr.active[occ], "menu")
    u = use(adults(k=20)[0])
    for slot in ("outer_top", "inner_top", "jacket", "outer_bottom"):
        if slot in u.outfit:
            s._handle(X.conn, {"t": "npc_admin", "id": u.id, "op": "toggle_slot", "slot": slot})
    nu = catch_put(u, S4) if C.modesty_state(u.outfit) > 0.25 else None
    X.sheathed = nu.id if nu is not None and nu.d["display"].get("sheath") else None
    check(X.sheathed is not None, "someone held under the sheath for the reload (%s)" % u.name)
    stand_at(S3)
    send_cfg(S3, {"veil": 0.55, "color": "#a070ff"})
    stand_at(S1)
    s._handle(X.conn, {"t": "display_preset", "op": "save", "name": "Kept", "x": S1[0], "y": S1[1], "z": S1[2]})
    tk(40)
    hn = mgr.active.get(hid)
    sl = [i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "b:display_stand"]
    for i in sl[1:]:
        p.inv.slots[i] = None
    if not sl:
        p.inv.add(I.make("b:display_stand", 1))
    exp = {"hid": hid, "meters": body_snap(hn.body), "pos": list(hn.pos), "cfg": dict(tcfg(S1)), "v": w.get_tile(*S1)["v"],
           "lim": dict(hn.d["display"]["lim"]), "b": (hn.d.get("captive") or {}).get("b", 0.0), "cfg3": dict(tcfg(S3)),
           "sheathed": X.sheathed, "lim4": dict(mgr.active[X.sheathed].d["display"]["lim"]) if X.sheathed else None}
    return exp


def reload_part(exp):
    from sentient.world import blocks as B
    app = X.app
    S1, S3, S4 = X.S1, X.S3, X.S4
    name = app.session.meta["name"]
    app.unload()
    app.load_world(name)
    while not (app.job.get("done") or app.job.get("error")):
        time.sleep(0.2)
    if not check(not app.job.get("error"), "the world loads again (%s)" % app.job.get("error")):
        return False
    X.s, X.conn, X.ws = join(app, around=3)
    s = X.s
    X.p, X.w, X.mgr, X.ds = s.player, s.world, s.npcs, s.displays
    p, w, mgr, ds = X.p, X.w, X.mgr, X.ds
    hid = exp["hid"]
    for k in range(200):
        s._tick(0.05)
        if hid in mgr.active:
            break
    tk(10)
    hn = mgr.active.get(hid)
    check(w.get(*S1) == B.DISPLAY_STAND and tcfg(S1) == exp["cfg"] and w.get_tile(*S1)["v"] == exp["v"], "the stand, its settings and its version")
    check(hn is not None and hn.d.get("display") and math.dist(hn.pos, exp["pos"]) < 0.05, "the occupant floating in the same place (%.3f m)"
          % (math.dist(hn.pos, exp["pos"]) if hn is not None else -1))
    if hn is not None:
        dd = body_diff(exp["meters"], body_snap(hn.body))
        check(dd[0] < 1e-6, "their meters exactly as they were (largest change %.2g at %s)" % dd)
        cap = hn.d.get("captive") or {}
        check(abs(cap.get("b", 0.0) - exp["b"]) < 0.15 and cap.get("by") == p.id, "still sure they are held (%.2f vs %.2f), and by whom" % (cap.get("b", 0), exp["b"]))
        check(mgr.brains[hid].current is not None and mgr.brains[hid].current.name == "displayed", "in the Displayed action")
        check(bool((snap_of(hid) or {}).get("disp")), "the field block in their snapshot")
        check(hn.d["display"]["lim"] == exp["lim"], "the room limits kept")
    check(S1 in ds.stands and ds.stands[S1].get("occ") == hid and ds.stands[S1].get("col"), "the registry back, with its colour")
    if exp["sheathed"]:
        for k in range(200):
            if exp["sheathed"] in mgr.active:
                break
            s._tick(0.05)
        ns = mgr.active.get(exp["sheathed"])
        check(ns is not None and ns.d.get("display") and ns.d["display"].get("sheath") and (snap_of(ns.id) or {}).get("disp", {}).get("sh") == 1,
              "the one held under the sheath: still sheathed")
    check(tcfg(S3) == exp["cfg3"] and not (w.get_tile(*S3) or {}).get("occ"), "an empty stand keeps its settings")
    check(p.kit == 4 and sum(1 for it in p.inv.slots if it and it.get("k") == "b:display_stand") == 1, "kit 4 and exactly one stand in the pack (none granted again)")
    check("Kept" in p.display_presets, "the player's presets kept")
    if getattr(X, "held5", None):
        check(not mgr.index[X.held5].get("display") and not (mgr.load_record(X.held5) or {}).get("display"),
              "the person whose stand was broken while they were away is not held after the reload")
    invariants("reload")
    if hn is not None:
        hn.d["display"]["at"] = "garbage"
        hn.disp_rt = None
        tk(3)
        check(not hn.d.get("display") and hid not in ds.held_ids and not mgr.index[hid].get("display"), "a damaged record (no cell) is let go cleanly")
        invariants("damaged")
    return True


def browser_stage():
    """A stage for the browser, far from anyone who would come to free a captive: two people held (one under the sheath),
    an empty stand, someone in the canister.  Returns the browser's settings, or None."""
    from sentient.ai import nav
    from sentient.items import clothing as C
    from sentient.persist import writer
    from sentient.sim import display_cfg as DC
    from sentient.world import blocks as B
    from test_captivity import flat_spot
    app, s, p, w, mgr = X.app, X.s, X.p, X.w, X.mgr
    late_morning()
    s._handle(X.conn, {"t": "creative", "on": True})
    home = list(p.pos)
    a = use(next((o for o in adults(k=22) if o.sex == "f"), None) or adults(k=22)[0])
    u = use(adults(k=22)[0])
    c3 = use(adults(k=22)[0])
    for slot in ("outer_top", "inner_top", "jacket", "outer_bottom"):
        if slot in u.outfit:
            s._handle(X.conn, {"t": "npc_admin", "id": u.id, "op": "toggle_slot", "slot": slot})
    expo = C.modesty_state(u.outfit)
    caught = [catch(o) for o in (a, u, c3)]
    if not check(all(caught), "three people caught for the browser's stage"):
        return None
    marks = [(t["x"], t["z"], t.get("r", 60)) for t in s.towns] + [(sm["pos"][0], sm["pos"][2], 0) for sm in mgr.index.values()
                                                                    if sm.get("alive") and sm.get("pos") and (sm["pos"][0] or sm["pos"][2])]
    cands = []
    for r in (200, 240, 280, 320, 400, 480, 560, 640):
        for k in range(16):
            ang = k * math.pi / 8
            x, z = home[0] + math.cos(ang) * r, home[2] + math.sin(ang) * r
            if not (80 < x < 2048 - 80 and 80 < z < 2048 - 80):
                continue
            cands.append((min(math.hypot(mx - x, mz - z) - mr for mx, mz, mr in marks), x, z))

    def biome(c):
        try:
            return s.wm.biome_name_at(int(c[1]), int(c[2])), s.wm.column(int(c[1]), int(c[2]))[0]
        except Exception:
            return "", 64

    def wet(c):                                     # (no stage on the water)
        return any(k in biome(c)[0] for k in ("ocean", "river", "lake", "swamp", "beach"))

    def cold(c):                                    # (snow on the ground - lasting snow up high - is a poor backdrop for a field of light)
        name, hgt = biome(c)
        return hgt > 78 or any(k in name for k in ("snow", "tundra", "ice", "glacier", "frozen", "taiga", "alpine", "peak", "mountain", "highland"))
    cands = [c for c in cands if c[0] > 110 and not wet(c)]
    cands.sort(key=lambda c: (cold(c), -c[0]))
    if not check(bool(cands), "a stage far from anyone (%.0f m from the nearest town or person)" % (cands[0][0] if cands else -1)):
        return None
    water = {B.bid(k) for k in ("water", "lava") if k in B.BY_NAME} if hasattr(B, "BY_NAME") else set()
    spot = None
    for dmin, x, z in cands[:4]:
        p.pos = [x, 120.0, z]
        p.vel = [0.0, 0.0, 0.0]
        cx, cz = int(x) >> 4, int(z) >> 4
        for dx in range(-5, 6):
            for dz in range(-5, 6):
                w.request(cx + dx, cz + dz)
        for dx in range(-5, 6):
            for dz in range(-5, 6):
                w.wait_chunk(cx + dx, cz + dz, 60)
        spot = flat_spot(w, B, nav, x, z, 14)
        if spot is None:                           # (no level ground: a platform cut into whatever is there)
            sy = w.surface_y(int(x), int(z))
            spot = (int(x), sy + 1, int(z)) if sy is not None else None
        if spot is not None and w.get(spot[0], spot[1] - 1, spot[2]) not in water:
            break
        spot = None
    if not check(spot is not None, "open ground there (%s)" % (spot,)):
        return None
    gx, gy, gz = spot
    floor(gx, gy, gz, -4, 18, high=12)
    S1, S2, S3 = (gx + 2, gy, gz + 2), (gx + 10, gy, gz + 2), (gx + 2, gy, gz + 10)
    for c in (S1, S2, S3):
        give_stand()
        p.pos = [c[0] + 0.5, c[1], c[2] + 4.5]                     # (south of it: the stand faces south, toward the camera)
        s._handle(X.conn, {"t": "place", "x": c[0], "y": c[1], "z": c[2], "face": 1, "hit": [c[0] + 0.5, c[1], c[2] + 0.5], "pos": list(p.pos)})
        tk(1)
    p.pos = [S1[0] + 0.5, S1[1], S1[2] + 4.5]
    na = put_in(S1, a.id)
    p.pos = [S2[0] + 0.5, S2[1], S2[2] + 4.5]
    nu = put_in(S2, u.id)
    p.pos = [S1[0] + 0.5, S1[1], S1[2] + 4.5]
    tk(200)
    ok = na is not None and na.d.get("display") and nu is not None and nu.d.get("display") and nu.d["display"].get("sheath") \
        and any(c["id"] == c3.id for c in p.capsules) and expo > DC.SHEATH_EXPO
    if not check(ok, "the stage: %s held, %s held under the sheath, an empty stand, %s in the canister" % (a.name, u.name, c3.name)):
        return None
    note("the stage: %s holds %s, %s holds %s (sheathed), %s is empty" % (S1, a.name, S2, u.name, S3))
    cfg = {"data": X.data, "world": None, "stands": {"S1": list(S1), "S2": list(S2), "S3": list(S3)}, "held": {"S1": a.id, "S2": u.id},
           "capsule": c3.id, "names": {"S1": a.name, "S2": u.name}}
    app.unload()
    writer.flush()
    cfg["world"] = app.list_saves()[0]["dir"]
    return cfg


# ================================================================================================== 4. the browser
BROWSER_JS = r"""
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
const [ROOT, cfgPath, outDir, portArg] = process.argv.slice(2);
const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
const R = [];
const ok = (c, m) => { R.push([!!c, m]); console.error((c ? 'ok   ' : 'FAIL ') + m); };
let chromium;
try { ({ chromium } = createRequire(ROOT + '/tools/shots.mjs')('playwright')); } catch (e) { console.log(JSON.stringify({ skip: 'Playwright is not installed' })); process.exit(0); }
const port = +portArg, base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = async (p, body) => (await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})).json();
fs.mkdirSync(outDir, { recursive: true });
const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', cfg.data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
let log = '';
srv.stdout.on('data', (d) => { log += d; });
srv.stderr.on('data', (d) => { log += d; });
const done = async () => {
  try { await api('quit', {}); } catch (e) { /* gone */ }
  await sleep(400); try { srv.kill('SIGTERM'); } catch (e) { /* gone */ }
  fs.writeFileSync(outDir + '/server.log', log);
  console.log(JSON.stringify(R));
  process.exit(0);
};
for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
await api('load', { dir: cfg.world });
for (let i = 0; ; i++) { const st = await api('state'); if (st.job && st.job.done && st.session) break; if ((st.job && st.job.error) || i > 1200) { ok(false, 'the world loads: ' + JSON.stringify(st.job)); await done(); } await sleep(300); }
await api('settings', { graphics: { max_fps: 30, view_distance: 3 } });
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const errors = [];
const watch = (page) => {
  page.on('console', (m) => { if (m.type() === 'error' && !/GL Driver Message/.test(m.text())) errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e && e.stack || e)));
};
const S1 = cfg.stands.S1, id1 = cfg.held.S1, S2 = cfg.stands.S2, id2 = cfg.held.S2;
const top1 = S1[1] + 3 / 16;
try {
  // ============================================================================================= a player who accepted the notice
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
  await ctx.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } window.AudioContext = undefined; });
  const page = await ctx.newPage();
  watch(page);
  const G = (fn, arg) => page.evaluate(fn, arg);
  const send = (m) => G((m) => window.__boot.game.link.send(m), m);
  const setCfg = (S, c) => send({ t: 'display_cfg', x: S[0], y: S[1], z: S[2], cfg: c, final: true });
  const shot = async (n) => { await page.screenshot({ path: outDir + '/' + n + '.png', timeout: 240000 }).catch(() => null); };
  const pose = (pos, yaw, pitch, ui = false) => G(({ pos, yaw, pitch, ui }) => {
    const g = window.__boot.game; g.player.setPos(pos); g.player.vel = [0, 0, 0]; g.player.yaw = yaw; g.player.pitch = pitch;
    document.getElementById('ui').style.visibility = ui ? 'visible' : 'hidden';
  }, { pos, yaw, pitch, ui });
  const front = (S, d = 4.2) => pose([S[0] + 0.5, S[1] + 0.25, S[2] + 0.5 + d], 0, 0.04);
  const side = (S, d = 4.2) => pose([S[0] + 0.5 + d, S[1] + 0.25, S[2] + 0.5], Math.PI / 2, 0.04);
  const state = (id) => G((id) => {
    const g = window.__boot.game, e = g.entities.map.get(id);
    if (!e || !e.model) return null;
    const m = e.model, j = m.j;
    e.obj.updateMatrixWorld(true);
    const V = e.obj.position.constructor;
    const low = Math.min(...['ankleL', 'ankleR', 'kneeL', 'kneeR', 'hips'].map((k) => j[k].getWorldPosition(new V()).y));
    const wrist = j.elbowL.localToWorld(new V(0, -m.B.lowerArm + 1.5, 0)).toArray();
    return { t: performance.now(), disp: e.last.disp, act: e.last.act, cur: { shLZ: m.cur.shLZ, hipLX: m.cur.hipLX, hipRX: m.cur.hipRX, hipLZ: m.cur.hipLZ, hipRZ: m.cur.hipRZ },
      yaw: e.dispYaw, low, wrist, light: m.lightF };
  }, id);
  // the stand drawn with its visuals and without them: how much of its projected area the field changes, and the hue
  // of the light it adds (over the changed pixels where no channel is clipped by a bright sky)
  const fieldPixels = (S, sheathOnly = false) => G(({ S, sheathOnly }) => {
    const g = window.__boot.game, cam = g.camera, r = g.renderer, gl = r.getContext(), D = g.displays;
    g.player._camera && g.player._camera(0);
    cam.updateMatrixWorld();
    const st = D.standAt(...S), V = cam.position.constructor, W = gl.drawingBufferWidth, H = gl.drawingBufferHeight;
    const rr = Math.max(0.6, (st && st.r) || 0.6), hh = Math.max(2, (st && st.h) || 2.6), y0 = S[1] + 3 / 16;
    const pts = [];
    for (const dx of [-rr, rr]) for (const dz of [-rr, rr]) for (const dy of [0, hh]) pts.push(new V(S[0] + 0.5 + dx, y0 + dy, S[2] + 0.5 + dz).project(cam));
    let x0 = Math.min(...pts.map((p) => (p.x + 1) / 2 * W)), x1 = Math.max(...pts.map((p) => (p.x + 1) / 2 * W));
    let ya = Math.min(...pts.map((p) => (1 - p.y) / 2 * H)), yb = Math.max(...pts.map((p) => (1 - p.y) / 2 * H));
    x0 = Math.max(0, Math.floor(x0)); x1 = Math.min(W, Math.ceil(x1)); ya = Math.max(0, Math.floor(ya)); yb = Math.min(H, Math.ceil(yb));
    const w = x1 - x0, h = yb - ya;
    if (w < 8 || h < 8) return { n: 0, area: 0, nu: 0, hue: -1 };
    const grab = () => { r.render(g.scene, cam); const b = new Uint8Array(w * h * 4); gl.readPixels(x0, H - yb, w, h, gl.RGBA, gl.UNSIGNED_BYTE, b); return b; };
    const objs = sheathOnly ? [...D.sheaths.values()].map((s) => s.grp) : [D.group];
    const a = grab(); for (const o of objs) o.visible = false; const b = grab(); for (const o of objs) o.visible = true;
    const hueOf = (r_, g_, b_) => { const mx = Math.max(r_, g_, b_), mn = Math.min(r_, g_, b_), dd = mx - mn; if (dd <= 0) return 0;
      const hh = mx === r_ ? 60 * (((g_ - b_) / dd + 6) % 6) : mx === g_ ? 60 * ((b_ - r_) / dd + 2) : 60 * ((r_ - g_) / dd + 4); return (hh + 360) % 360; };
    let n = 0, sr = 0, sg = 0, sb = 0, nu = 0;
    for (let i = 0; i < a.length; i += 4) {
      const dr = a[i] - b[i], dg = a[i + 1] - b[i + 1], db = a[i + 2] - b[i + 2];
      if (Math.max(Math.abs(dr), Math.abs(dg), Math.abs(db)) > 24) {
        n++;
        if (Math.max(a[i], a[i + 1], a[i + 2]) < 250) { nu++; sr += dr; sg += dg; sb += db; }
      }
    }
    return { n, nu, area: w * h, hue: hueOf(Math.max(0, sr), Math.max(0, sg), Math.max(0, sb)) };
  }, { S, sheathOnly });
  const hueNear = (h, want) => Math.min(Math.abs(h - want), 360 - Math.abs(h - want)) <= 25;
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 180000 });
  await G(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
  await G(() => {
    const g = window.__boot.game; g.link.send({ t: 'creative', on: true }); g.player.noclip = true; g.player.fly = true; g.player.renderViewmodel = () => {};
    g.link.send({ t: 'chat', text: '/time 12' }); g.link.send({ t: 'weather_set', kind: 'clear', seconds: 1200, depth: 0, wet: 0 });   // (no snow on the stage)
  });
  await front(S1);
  const ready = await page.waitForFunction(({ S1, id1 }) => {
    const g = window.__boot.game, w = g.world, [x, y, z] = S1;
    for (let dx = -1; dx <= 1; dx++) for (let dz = -1; dz <= 1; dz++) { const c = w.chunk((x >> 4) + dx, (z >> 4) + dz); if (!c || !c.ids || !c.meshes.length || c.dirty || c.meshing) return false; }
    const e = g.entities.map.get(id1);
    return !!(e && e.model && e.last && e.last.disp && g.displays && g.displays.standAt(...S1));
  }, { S1, id1 }, { timeout: 420000, polling: 500 }).then(() => true, () => false);
  ok(ready, 'the world, the stand and the person held in it reach the browser');
  await setCfg(S1, { rot: 0, face: 180 });
  await sleep(5000);
  let s = await state(id1);
  ok(s && s.disp && s.low > top1 + 0.5, 'the person floats: the lowest of their feet, knees and hips ' + (s ? (s.low - top1).toFixed(2) : '?') + ' m above the plate (height 0.8)');
  ok(s && s.disp && Array.isArray(s.disp.cur) && s.disp.cur.length === 4 && typeof s.disp.m === 'string', 'the snapshot carries the field\'s own values and the mode (' + JSON.stringify(s && s.disp && [s.disp.m, s.disp.cur]) + ')');
  // ---- noon: front and side
  await sleep(1500);
  let px = await fieldPixels(S1);
  await shot('field_front');
  ok(px.area > 400 && px.n >= px.area * 0.015 && hueNear(px.hue, 189), 'from the front at noon the field changes ' + px.n + ' of ' + px.area + ' pixels round the stand, and the light it adds is the field\'s cyan (hue ' + px.hue.toFixed(0) + ', #63e6ff is 189)');
  await side(S1);
  await sleep(2500);
  px = await fieldPixels(S1);
  await shot('field_side');
  ok(px.area > 400 && px.n >= px.area * 0.015 && hueNear(px.hue, 189), 'from the side: ' + px.n + ' of ' + px.area + ' pixels, hue ' + px.hue.toFixed(0));
  // ---- the turn, on the server's clock
  await setCfg(S1, { rot: 30 });
  await sleep(3500);
  const rates = [];
  for (let k = 0; k < 4; k++) {
    const a = await state(id1); await sleep(500); const b = await state(id1);
    let dy = b.yaw - a.yaw; while (dy > Math.PI) dy -= 2 * Math.PI; while (dy < -Math.PI) dy += 2 * Math.PI;
    rates.push(dy / ((b.t - a.t) / 1000));
  }
  rates.sort((a, b) => a - b);
  const rate = (rates[1] + rates[2]) / 2, want = -30 * Math.PI / 180;
  ok(Math.abs(rate - want) <= Math.abs(want) * 0.3, 'rotation 30 deg/s: the body turns at ' + rate.toFixed(3) + ' rad/s (' + want.toFixed(3) + ' expected, clockwise from above; median of four half-seconds)');
  await setCfg(S1, { rot: 0, face: 180 });
  await sleep(4000);
  // ---- night: the field lights the person
  await G(() => window.__boot.game.link.send({ t: 'chat', text: '/time 0' }));
  await front(S1);
  await sleep(4000);
  s = await state(id1);
  await shot('field_night');
  ok(s && s.light >= 0.45, 'at night the field lights the person (their light ' + (s ? s.light.toFixed(2) : '?') + ', at least 0.45)');
  await G(() => window.__boot.game.link.send({ t: 'chat', text: '/time 12' }));
  // ---- the colour, the spread, the hip bend, the envelope
  await front(S1);
  await setCfg(S1, { color: '#ff5d5d', field: '#ff5d5d' });
  await sleep(4000);
  px = await fieldPixels(S1);
  await shot('field_colour');
  ok(px.n >= px.area * 0.015 && hueNear(px.hue, 0), 'energy and field colour #ff5d5d: the light the field adds turns red (hue ' + px.hue.toFixed(0) + ')');
  await setCfg(S1, { color: '#63e6ff', field: '#63e6ff', arm: 0.8 });
  await sleep(3500);
  s = await state(id1);
  await shot('field_spread');
  ok(s && s.cur.shLZ < -1.2, 'arm spread 80%: the arms drawn out to ' + (s ? (-s.cur.shLZ).toFixed(2) : '?') + ' rad (more than 1.2)');
  await setCfg(S1, { arm: 0.35, hip: 40 });
  await side(S1);
  await sleep(3500);
  let hx = 0;
  for (let k = 0; k < 6; k++) { const q = await state(id1); hx = Math.max(hx, (q.cur.hipLX + q.cur.hipRX) / 2); await sleep(150); }
  await shot('field_hip_side');
  ok(hx > 0.6, 'ankle cuffs +40: the thighs drawn forward, seen from the side (' + hx.toFixed(2) + ' rad)');
  await setCfg(S1, { leg: 1, hip: 45 });
  await sleep(3500);
  let hz = 0;
  for (let k = 0; k < 10; k++) { const q = await state(id1); hz = Math.max(hz, Math.abs(q.cur.hipLZ), Math.abs(q.cur.hipRZ)); await sleep(100); }
  ok(hz <= 0.25 + 0.01, 'leg spread 100% with the hips bent 45: each leg at most ' + hz.toFixed(3) + ' rad out (the envelope: 0.25)');
  await setCfg(S1, { leg: 0.25, hip: 10, arm: 0.35 });
  // ---- a real struggle: the cuffs pulled tighter, the person flinches and fights them; the cuffs follow the limbs
  await front(S1);
  await sleep(4000);
  await G(({ id1 }) => {
    const g = window.__boot.game, ents = g.entities;
    if (!window.__sgHook) {
      window.__sgHook = true;
      const orig = ents.onSnapshot.bind(ents);
      ents.onSnapshot = (m) => {
        try { for (const x of m.list || []) if (x.id === id1 && x.disp) { const v = +x.disp.sg || 0; if (v > window.__sgMax) { window.__sgMax = v; window.__sgAt = performance.now(); } window.__modes.add(x.disp.m); } } catch (e) { /* */ }
        return orig(m);
      };
    }
    window.__sgMax = 0; window.__sgAt = null; window.__modes = new Set();
  }, { id1 });
  const t0 = await G(({ S1 }) => { window.__boot.game.link.send({ t: 'display_cfg', x: S1[0], y: S1[1], z: S1[2], cfg: { arm: 1, leg: 1 }, final: true }); return performance.now(); }, { S1 });
  const wr = [];
  for (let k = 0; k < 16; k++) { const q = await state(id1); wr.push(q); await sleep(200); }
  let move = 0, bestK = 0;
  for (let k = 1; k < wr.length; k++) {
    const a = wr[k - 1].wrist, b = wr[k].wrist, gap = (wr[k].t - wr[k - 1].t) / 1000;
    const d = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) * (0.2 / Math.max(0.2, gap));
    if (d > move) { move = d; bestK = k; }
  }
  await shot('field_struggle');
  const sg = await G(() => ({ max: window.__sgMax, at: window.__sgAt, modes: [...window.__modes] }));
  ok(sg.max > 0.6 && sg.at !== null && sg.at - t0 <= 1500, 'the cuffs pulled tighter: the person flinches - the struggle the server sends reaches ' + sg.max.toFixed(2) + ' within ' + (sg.at !== null ? ((sg.at - t0) / 1000).toFixed(2) : '?') + ' s (modes ' + sg.modes.join(', ') + ')');
  ok(move > 0.05, 'and the wrist cuff follows the struggling arm: it moves ' + move.toFixed(3) + ' m in 0.2 s (more than 5 cm)');
  await setCfg(S1, { arm: 0.35, leg: 0.25 });
  // ---- the sheath: someone held underdressed is covered by the field's light
  await front(S2);
  const shReady = await page.waitForFunction(({ id2 }) => { const g = window.__boot.game, e = g.entities.map.get(id2); return !!(e && e.model && e.last && e.last.disp && e.last.disp.sh === 1 && g.displays.sheaths.has(id2)); }, { id2 }, { timeout: 120000, polling: 500 }).then(() => true, () => false);
  ok(shReady, 'someone held underdressed: the snapshot says so (sh 1) and the sheath is built');
  await setCfg(S2, { rot: 0, face: 180 });
  await sleep(3000);
  const shPx = await fieldPixels(S2, true);
  await shot('field_sheath');
  ok(shPx.n > 200, 'the sheath covers them: with it drawn or hidden, ' + shPx.n + ' pixels over their body change');
  await G(({ id2 }) => window.__boot.game.link.send({ t: 'npc_interact', id: id2 }), { id2 });
  const menu = await page.waitForFunction(() => { const w = window.__boot.game.ui.find('npc'); return !!(w && w.obj); }, null, { timeout: 15000 }).then(() => true, () => false);
  await sleep(600);
  const port = await G(() => { const w = window.__boot.game.ui.find('npc'); return w && w.obj ? { model: !!w.obj.portrait.model, bg: w.obj.canvas.style.background, menu: w.obj.msg.menu } : null; });
  ok(menu && port && !port.model && /radial-gradient/.test(port.bg), 'their NPC menu shows the field\'s light instead of their body');
  ok(port && port.menu.includes('release') && port.menu.includes('field') && !port.menu.includes('hug') && !port.menu.includes('flirt'), 'the held menu: Release from the field, Field settings - no hug, no flirt (' + (port && port.menu.join(', ')) + ')');
  await G(() => window.__boot.game.ui.closeAll());
  // ---- the panel
  await pose([S1[0] + 0.5, S1[1], S1[2] + 3.6], 0, -0.28, true);
  await sleep(1500);
  await send({ t: 'use_block', x: S1[0], y: S1[1], z: S1[2] });
  const open = await page.waitForSelector('#display-panel', { timeout: 30000 }).then(() => true, () => false);
  ok(open, 'right-click on the plate opens the settings panel');
  const mx = await G(() => ({ tilt: (document.querySelector('#display-panel [data-k=tilt]') || {}).max, hip: (document.querySelector('#display-panel [data-k=hip]') || {}).max }));
  ok(mx.tilt === '20' && mx.hip === '45', 'its Tilt and Ankle cuffs sliders end at 20 and 45 (the envelope)');
  const v0 = await G(({ S1 }) => window.__boot.game.displays.standAt(...S1).v, { S1 });
  let filled = true;
  try { await page.fill('#display-panel [data-k=arm]', '70'); } catch (e) { filled = false; }
  if (!filled) await G(() => { const r = document.querySelector('#display-panel [data-k=arm]'); r.value = '70'; r.dispatchEvent(new Event('input', { bubbles: true })); r.dispatchEvent(new Event('change', { bubbles: true })); });
  const got = await page.waitForFunction(({ S1, v0 }) => { const st = window.__boot.game.displays.standAt(...S1); return st.v > v0 && Math.abs(st.cfg.arm - 0.7) < 1e-9; }, { S1, v0 }, { timeout: 2000 }).then(() => true, () => false);
  ok(got, 'the Arm spread slider moved: the server\'s stand has 0.7 within a second or so (its display_state, a newer version)' + (filled ? '' : ' (set by script)'));
  await page.click('#display-panel .dp-swatches button[data-col="#b388ff"]').catch(() => null);
  await sleep(3000);
  await shot('panel');
  const comfort = await G(() => (document.querySelector('#display-panel .dp-mtxt') || {}).textContent || '');
  ok(/%/.test(comfort), 'the panel\'s live comfort meter: ' + comfort);
  await page.focus('#display-panel [data-k=leg]');
  await page.keyboard.press('Escape');
  await sleep(500);
  ok(await G(() => !document.querySelector('#display-panel')), 'Escape (even inside a slider) closes the panel');
  // ---- J at the occupied stand with a capsule chosen: refused, nothing changes
  const by = cfg.capsule;
  const caught = await page.waitForFunction((by) => (window.__boot.game.capsules || []).some((c) => c.id === by), by, { timeout: 20000 }).then(() => true, () => false);
  await pose([S1[0] + 0.5, S1[1] - 0.6, S1[2] + 3.2], 0, -0.33, true);
  await sleep(1200);
  await G(() => {
    const g = window.__boot.game, notes = [];
    const orig = g.ui.notify.bind(g.ui);
    g.ui.notify = (k, txt) => { notes.push(txt); return orig(k, txt); };
    window.__notes = notes;
    g._capsule();
  });
  await sleep(1500);
  const heard = await G(() => window.__notes.slice());
  const still = await G(({ S1, by }) => { const g = window.__boot.game; return { occ: g.displays.standAt(...S1).occ, inCan: (g.capsules || []).some((c) => c.id === by) }; }, { S1, by });
  ok(caught && heard.some((t) => /already holds/.test(t)) && still.occ === id1 && still.inCan,
    'J at the occupied stand with a capsule chosen: "' + (heard.find((t) => /already holds/.test(t)) || heard.join(' | ') || '-') + '" - the stand keeps its occupant, the capsule its person');
  await ctx.close();
  // ============================================================================================= a fresh browser: the 18+ notice
  const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 720 } });
  await ctx2.addInitScript(() => { window.AudioContext = undefined; });
  const p2 = await ctx2.newPage();
  watch(p2);
  await p2.goto(base + '/');
  await p2.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 180000 });
  const shown = await p2.waitForSelector('#mature-notice', { timeout: 20000 }).then(() => true, () => false);
  await sleep(600);
  await p2.screenshot({ path: outDir + '/mature_notice.png' }).catch(() => null);
  const text = await p2.evaluate(() => (document.querySelector('#mature-notice') || {}).innerText || '');
  ok(shown && /violence, injury and death/.test(text) && /captivity and restraint/.test(text) && /psychological distress/.test(text) && /There is no sexual content\./.test(text),
    'a fresh browser: the 18+ notice on the start menu - violence, injury and death; captivity and restraint; psychological distress; no sexual content');
  await p2.locator('button', { hasText: 'Continue' }).first().click({ force: true, timeout: 5000 }).catch(() => null);
  await p2.evaluate((dir) => window.__boot.menu.load(dir), cfg.world);
  await sleep(2500);
  ok(await p2.evaluate(() => !window.__boot.game), 'Continue and Play wait for it: no game starts');
  await p2.click('#mature-ack');
  const started = await p2.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 }).then(() => true, () => false);
  ok(started && await p2.evaluate(() => localStorage.getItem('sentient_mature_ok') === '1' && !document.querySelector('#mature-notice')), 'accepting it starts the game and is remembered in this browser');
  await p2.reload();
  await p2.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 180000 });
  await sleep(1500);
  ok(await p2.evaluate(() => !document.querySelector('#mature-notice')), 'after a reload the notice is not shown again');
  await ctx2.close();
} catch (e) {
  ok(false, 'the browser checks ran: ' + String(e && e.stack || e).slice(0, 800));
}
ok(!errors.length, 'no console errors' + (errors.length ? ': ' + [...new Set(errors)].slice(0, 5).join(' | ').slice(0, 900) : ''));
await browser.close();
await done();
"""

SHOTS = ("field_front", "field_side", "field_night", "field_colour", "field_spread", "field_hip_side", "field_struggle", "field_sheath",
         "panel", "mature_notice")


def browser_part(cfg, keep, shots_to=None):
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the browser check is skipped)")
        return
    tmp = tempfile.mkdtemp(prefix="display_browser_")
    out_dir = os.path.join(cfg["data"], "shots")
    os.makedirs(out_dir, exist_ok=True)
    try:
        with open(os.path.join(tmp, "cfg.json"), "w") as f:
            json.dump(cfg, f)
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write(BROWSER_JS)
        port = 18000 + os.getpid() % 2000
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), ROOT, os.path.join(tmp, "cfg.json"), out_dir, str(port)], capture_output=True,
                           text=True, timeout=3600, cwd=ROOT)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser check ran (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return
        if isinstance(res, dict) and res.get("skip"):
            print("     (%s: the browser check is skipped)" % res["skip"])
            return
        for good, what in res:
            check(good, what)
        have = [n for n in SHOTS if os.path.exists(os.path.join(out_dir, n + ".png"))]
        check(len(have) == len(SHOTS), "the screenshots: %s" % ", ".join(n + ".png" for n in have))
        if shots_to:
            os.makedirs(shots_to, exist_ok=True)
            for n in have:
                shutil.copy(os.path.join(out_dir, n + ".png"), os.path.join(shots_to, n + ".png"))
            print("     screenshots copied to %s" % shots_to)
        print("     screenshots in %s" % out_dir if keep else "     (screenshots: run with --keep to keep them, or --shots=DIR)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    seed = int(args[0]) if args else 777
    keep = "--keep" in sys.argv
    shots_to = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--shots=")), None)
    t0 = time.time()
    print("-- part 1: the pose maths (Node)", flush=True)
    node_part()
    print("-- part 2: the server", flush=True)
    data = tempfile.mkdtemp(prefix="display_")
    X.data = data
    X.app = None
    cfg = None
    try:
        ran = server_part(seed, data)
        if ran and X.app is not None and X.app.session is not None:
            print("-- part 3: save and reload", flush=True)
            exp = None
            try:
                exp = before_save()
            except Exception:
                traceback.print_exc()
                check(False, "what the reload must keep was set up")
            if exp is not None:
                try:
                    reload_part(exp)
                except Exception:
                    traceback.print_exc()
                    check(False, "the reload checks ran to the end")
            if "--no-browser" not in sys.argv and X.app.session is not None:
                print("-- a stage for the browser", flush=True)
                try:
                    cfg = browser_stage()
                except Exception:
                    traceback.print_exc()
                    check(False, "the browser's stage was set up")
        if X.app is not None and X.app.session is not None:
            X.app.unload()
        if cfg:
            print("-- part 4: the browser", flush=True)
            browser_part(cfg, keep, shots_to)
    finally:
        if X.app is not None:
            try:
                if X.app.session is not None:
                    X.app.unload()
            except Exception:
                pass
        try:
            from sentient.persist import writer
            writer.flush()
        except Exception:
            pass
        if not keep:
            shutil.rmtree(data, ignore_errors=True)
        else:
            print("     the world is kept in %s" % data)
    print("%s in %ds" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    for f in FAILS:
        print("  FAILED: " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
