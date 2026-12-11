"""The interface of Rust & Bloom: the icons (web/js/icons.js), the map's pictures and its key (mapicons.js, map.js), the
HUD (ui.js), the overseer's view (admin.js) and every window.

  * the icons (in Node, on the browser's own code): every icon is a well-formed SVG whose gradients are all defined;
    every icon named in the code (icon('...'), 'ri-...') is one; every notice kind, every weather the server can
    describe (by day and by night) and every season has one;
  * the map's pictures (in Node): every kind of settlement the world can make (ruins included), every site of the lost
    age, every road material, every kind and state of a party of explorers has its own picture and a line in the map
    key; every drawing function runs for every kind and state on a canvas without an error;
  * in the browser (headless Chromium, a small world of its own): the HUD's instruments - the dial's three rings with
    the health in its heart, six needs with gauges that follow the server, the mode buttons, the purse, the compass with
    the day wheel and the weather, the portrait drawn; the tray with no box round it, every need named in full and its
    figure on the plate (not over the fill), large enough to read at 1280 x 720, the wellbeing gauge's mood word and
    colour; F4 folds the needs away into the dial (and the rings draw back,
    the creative face turns) and back again; F6 flies the camera out of your eyes to the overseer's view - starting
    where your eyes are, continuous, ending at the overseer's place with its field of view - and back, ending exactly in
    your eyes, the tools sliding in and out; the mode buttons do the same when clicked; the conditions over the tray
    (all fourteen that can be at once), a notice of every kind, the weather pod for every weather; the map's key in every tab, every
    picture its own size (not stretched), a right-click over the key setting and taking away the marker, the zoom
    buttons; the address book above the key (a place bookmarked from its panel, listed with its picture, a click on it opening
    its panel, taken out again); your map in survival - only the towns you have been to or seen, an unseen town not there to click - and every
    town and site in creative mode; the key's switches: a kind alone (its count, its chip, the badge, the tab's dot, the
    rest hidden), hovering an entry, "Show all", the roads' lengths and a road kind alone, a double-click for one kind; every window and every tab opened (inventory, journal, settings, pause, death, a conversation, F2
    inspection, shop, exchange, realtor, party, container, station, creature, reading, writing, the sign editor, the
    Display Stand's panel, the travel screen) - and every icon in the page a known one; the sign editor called Sign; a question asked in the game's
    own style (dialog.js), which Escape answers without closing the window behind it; no console errors.

    python tests/test_hud.py [--no-browser] [--keep] [--shots=DIR]
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# ===================================================================================================== Node: icons and pictures
NODE_JS = r"""
const out = {};
const icons = await import('./icons.mjs');
out.names = icons.ICON_NAMES;
out.svgs = Object.fromEntries(icons.ICON_NAMES.map((n) => [n, icons.iconSvg(n)]));
out.kind = icons.KIND_ICON;
out.weather = {};
for (const l of LABELS) for (const night of [false, true]) out.weather[l + '|' + night] = icons.weatherIcon(l, night);
out.season = icons.SEASON_ICON;
const M = await import('./mapicons.mjs');
out.map = { towns: M.TOWN_KINDS.map((x) => x[0]), townGlyphs: M.TOWN_GLYPHS, sites: M.SITE_KINDS.map((x) => x[0]), siteGlyphs: M.SITE_GLYPHS,
  roads: M.ROAD_KINDS.map((x) => x[0]), exps: M.EXP_KINDS.map((x) => x[0]), states: M.EXP_STATES.map((x) => x[0]), life: M.LIFE_KINDS.map((x) => x[0]) };
// every drawing, for every kind and state, on a canvas that only counts what is drawn
let calls = 0;
const grad = { addColorStop() {} };
const g = new Proxy({}, {
  get(t, k) {
    if (k === 'createLinearGradient' || k === 'createRadialGradient') return () => grad;
    if (k === 'measureText') return () => ({ width: 30 });
    if (k in t) return t[k];
    return () => { calls++; };
  },
  set(t, k, v) { t[k] = v; return true; },
});
const errors = [];
const run = (what, fn) => { try { fn(); } catch (e) { errors.push(what + ': ' + (e && e.message)); } };
const id = (v) => v;
const seg = [[0, 0], [10, 4], [20, -2], [30, 0]];
for (const [k] of M.TOWN_KINDS) for (const state of [null, 'ruined', 'hidden']) run('town ' + k + ' ' + state, () => M.drawTown(g, k, 10, 10, { state, ring: '#c94f4f', k: 0.8 }));
run('waystone', () => M.drawWaystone(g, 10, 10, 9));
run('selection', () => M.drawSelection(g, 10, 10, 9, 1.5));
for (const [k] of M.SITE_KINDS) for (const sel of [false, true]) run('site ' + k, () => M.drawSite(g, k, 10, 10, sel));
for (const [m] of M.ROAD_KINDS) for (const sc of [0.05, 0.5, 4]) run('road ' + m + ' ' + sc, () => M.strokeRoads(g, [seg], m, sc, id, id));
run('roads', () => M.drawRoads(g, [{ pts: seg, mat: 'asphalt' }, { pts: seg, mat: 'cobble_road' }, { pts: seg, mat: 'gravel' }, { pts: seg, mat: 'path' }, { pts: seg, mat: 'unknown' }], 1, id, id));
run('rivers', () => M.drawRivers(g, [{ pts: seg, w: 2 }, { pts: seg, w: 14 }, { pts: seg }], 1.5, id, id));
for (const ok of [true, false]) run('route', () => M.drawRoute(g, seg, id, id, ok, 2));
run('player', () => M.drawPlayer(g, 10, 10, 0.7, Math.PI / 2));
run('pin', () => M.drawPin(g, 10, 10));
run('marker', () => M.drawMarkerPin(g, 10, 10, 0.4));
for (const [k] of M.LIFE_KINDS) run('dot ' + k, () => M.drawDot(g, k, 10, 10));
for (const [k] of M.EXP_KINDS) for (const [st] of M.EXP_STATES) run('explorers ' + k + ' ' + st, () => M.drawExplorer(g, k, st, 10, 10, { pulse: 0.3, hot: true, dir: [1, 0] }));
run('label', () => M.drawLabel(g, 'Ashford', 10, 10, { font: 'bold 12px Georgia' }));
run('rose', () => M.drawCompassRose(g, 40, 40, 20));
run('grid', () => M.drawGrid(g, 800, 600, 1000, 1000, 0.5, 4096));
for (const sc of [0.01, 0.1, 1, 8]) run('scale ' + sc, () => { out.scaleM = out.scaleM || []; out.scaleM.push(M.drawScaleBar(g, 400, 580, sc)); });
run('halo', () => M.drawHalo(g, 10, 10, 9, 0.5));
run('bookmark', () => M.drawBookmarkTab(g, 10, 10, 0.9));
run('spot', () => M.drawSpot(g, 10, 10));
run('line glow', () => M.drawLineGlow(g, [seg, [[0, 0]], []], id, id, 4, 0.5));
out.lineLength = M.lineLength([[0, 0], [3, 4], [3, 10]]);
out.draw = { errors, calls };
// how you are, as your live portrait shows it (selfstate.js): one state at a time over an otherwise healthy body
const S = await import('./selfstate.mjs');
const base = { health: 1, hunger: 0.9, thirst: 0.9, energy: 0.9, temp: 37, hygiene: 0.9, bladder: 0.1, stamina: 1, conscious: 1 };
const st = (o, wb = 0.9, prev = null) => {
  const r = S.selfState(Object.assign({}, base, o), wb, prev);
  return { expr: r.s.expr[0], em: r.s.em && r.s.em[0], lids: r.s.lids, anim: r.s.anim, breath: r.s.breath, speech: r.s.speech, cold: r.s.cold, pain: r.s.pain,
    sit: r.s.sit, why: r.why.map((w) => w[0]), fx: Object.keys(r.fx).filter((k) => r.fx[k]), mood: r.mood, out: r.out, drunk: r.drunk };
};
out.self = {
  well: st({}, 0.92), content: st({}, 0.7), low: st({}, 0.2), miserable: st({}, 0.05),
  hungry: st({ hunger: 0.05 }), thirsty: st({ thirst: 0.05 }), tired: st({ energy: 0.08 }), cold: st({ temp: 35.0, wet: 0.9 }), hot: st({ temp: 38.9 }),
  pain: st({ pain: 0.8 }), bleeding: st({ bleed: 0.8, health: 0.25 }), drowning: st({ breath: 0.2 }), sick: st({ nausea: 0.8 }), drunk: st({ bac: 0.18 }),
  winded: st({ stamina: 0.04 }), dazed: st({ conscious: 0.5 }), asleep: st({ sleeping: true }), outcold: st({ conscious: 0.1 }), dead: st({ alive: false }),
  bladder: st({ bladder: 0.95 }), dirty: st({ hygiene: 0.05 }), drawn: st({ drawn: true }), seated: st({ sitting: true }),
  // two close feelings (a little cold, rather tired): the one shown keeps its place unless the other is clearly stronger
  keepA: st({ temp: 35.9, energy: 0.22 }, 0.9, 'worried'), keepB: st({ temp: 35.9, energy: 0.22 }, 0.9, 'sleepy'), noPrev: st({ temp: 35.9, energy: 0.22 }),
};
console.log(JSON.stringify(out));
"""


def node_modules(tmp):
    """The browser's own modules as .mjs files in tmp, their imports pointed at each other and at three.js."""
    three = os.path.join(ROOT, "web", "lib", "three.module.min.js").replace("\\", "/")
    for name in sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "web", "js")) if f.endswith(".js")):
        with open(os.path.join(ROOT, "web", "js", name + ".js"), "r", encoding="utf-8") as f:
            txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
        with open(os.path.join(tmp, name + ".mjs"), "w", encoding="utf-8") as f:
            f.write(txt.replace("from 'three'", "from 'file://%s'" % three))


def weather_labels():
    """Every weather the server can describe (sim/weather.py describe)."""
    with open(os.path.join(ROOT, "sentient", "sim", "weather.py"), "r", encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("def describe(self, st):"):]
    body = body[:body.index("\n    def ", 10)]
    return sorted(set(re.findall(r'"([A-Z][a-z]+(?: [a-z]+)?)"', body)))


def road_materials():
    """Every road material the world maps lay (world/worldmap.py, worldmap2.py)."""
    mats = set()
    for fn in ("worldmap.py", "worldmap2.py"):
        with open(os.path.join(ROOT, "sentient", "world", fn), "r", encoding="utf-8") as f:
            for line in f:
                if re.match(r"\s*mat = \"", line):
                    mats.update(re.findall(r'"([a-z_]+)"', line))
    return mats


def icons_named_in_code():
    """Icon names written into the code: icon('...'), 'ri ri-...', and the icon of every window (panel(..., {icon: '...'}))."""
    names = {}
    for fn in sorted(os.listdir(os.path.join(ROOT, "web", "js"))):
        if not fn.endswith(".js"):
            continue
        with open(os.path.join(ROOT, "web", "js", fn), "r", encoding="utf-8") as f:
            # (comments out: they name icons by way of example)
            src = "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in f.read().split("\n"))
        for pat in (r"\bicon\(\s*'([a-z0-9_]+)'", r"\bri-([a-z0-9_]+)\b", r"\bicon:\s*'([a-z0-9_]+)'"):
            for m in re.findall(pat, src):
                names.setdefault(m, fn)
    return names


def node_part(node):
    from sentient.world.options import SETTLEMENT_KINDS, LOST_KINDS
    from sentient.world.history import TOWN_RADIUS
    from sentient.sim.explorers import AWAY
    tmp = tempfile.mkdtemp(prefix="hud_node_")
    try:
        node_modules(tmp)
        labels = weather_labels()
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write("const LABELS = %s;\n" % json.dumps(labels) + NODE_JS)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=120, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "icons.js and mapicons.js ran in Node (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    names = set(res["names"])
    # -- the icons: well-formed, every gradient they use defined
    bad, undefined = [], []
    for n, svg in res["svgs"].items():
        try:
            root = ET.fromstring(svg)
        except ET.ParseError as e:
            bad.append("%s (%s)" % (n, e))
            continue
        ids = {el.get("id") for el in root.iter() if el.get("id")}
        refs = set(re.findall(r"url\(#([A-Za-z0-9_]+)\)", svg))
        if refs - ids:
            undefined.append("%s: %s" % (n, sorted(refs - ids)))
    check(len(names) >= 150 and not bad, "%d icons, every one a well-formed SVG (%s)" % (len(names), bad[:5]))
    check(not undefined, "every gradient an icon paints with is defined in it (%s)" % undefined[:5])
    named = icons_named_in_code()
    missing = {k: v for k, v in named.items() if k not in names}
    check(not missing, "every icon the code names is one (%d named; missing: %s)" % (len(named), missing))
    check(all(v in names for v in res["kind"].values()), "every kind of notice has its icon (%s)"
          % [k for k, v in res["kind"].items() if v not in names])
    wx = res["weather"]
    check(len(labels) >= 10 and all(v in names for v in wx.values()),
          "every weather the server describes has its icon, by day and by night (%d: %s)" % (len(labels), labels))
    check(len(set(wx[l + "|false"] for l in labels)) >= 8, "... and they differ (%s)" % sorted(set(wx.values())))
    check(all(wx[l + "|false"] != wx[l + "|true"] for l in ("Clear", "Cloudy")), "a clear or cloudy night shows the moon, not the sun")
    check(all(s in names for s in res["season"]) and len(res["season"]) == 4, "the four seasons have theirs (%s)" % res["season"])
    # -- the map's pictures: every kind there is, in the key
    mp = res["map"]
    kinds = {k for k, _ in SETTLEMENT_KINDS} | set(TOWN_RADIUS)
    check(kinds <= set(mp["towns"]) and set(mp["towns"]) <= set(mp["townGlyphs"]),
          "every kind of settlement the world makes has its medallion and a line in the key (%s; missing %s)"
          % (len(kinds), sorted(kinds - set(mp["towns"]))))
    lost = {k for k, _ in LOST_KINDS}
    check(lost <= set(mp["sites"]) and set(mp["sites"]) <= set(mp["siteGlyphs"]),
          "every site of the lost age has its plaque and a line in the key (missing %s)" % sorted(lost - set(mp["sites"])))
    mats = road_materials()
    check(len(mats) >= 4 and mats <= set(mp["roads"]), "every road material is drawn its own way and keyed (%s)" % sorted(mats))
    check(set(AWAY) <= set(mp["states"]) and {"expedition", "work", "outing"} <= set(mp["exps"]),
          "every state and kind of explorers away from home is keyed (%s)" % (sorted(AWAY),))
    check({"npc", "party", "animal", "hostile"} <= set(mp["life"]), "people, companions, animals and hostile creatures are keyed")
    dr = res["draw"]
    check(not dr["errors"] and dr["calls"] > 500, "every map picture draws for every kind and state (%d strokes; %s)" % (dr["calls"], dr["errors"][:4]))
    check(abs(res.get("lineLength", 0) - 11) < 1e-6, "the key measures a road's length (%s)" % res.get("lineLength"))
    se = res.get("self") or {}
    g = lambda k, f: (se.get(k) or {}).get(f)
    check(g("well", "expr") == "happy" and g("well", "mood") == "Thriving" and not g("well", "why") and g("content", "expr") == "content"
          and g("low", "expr") == "sad" and g("miserable", "expr") == "crying",
          "your portrait: beneath it all your mood - thriving happy, content, struggling sad, miserable in tears (%s)"
          % [g(k, "expr") for k in ("well", "content", "low", "miserable")])
    check(g("hungry", "why")[:1] == ["food"] and g("hungry", "expr") == "sad" and g("thirsty", "why")[:1] == ["water"]
          and g("tired", "expr") == "sleepy" and g("tired", "lids") < 0.7 and g("tired", "why")[:1] == ["energy"]
          and g("bladder", "why")[:1] == ["bladder"] and g("dirty", "why")[:1] == ["hygiene"],
          "... hungry or thirsty sad, tired heavy-lidded, each need its bubble (%s)" % {k: (g(k, "expr"), (g(k, "why") or [None])[0]) for k in ("hungry", "thirsty", "tired", "bladder", "dirty")})
    check(g("cold", "expr") == "worried" and g("cold", "cold") > 0.4 and {"cold", "wet"} <= set(g("cold", "fx") or []) and g("cold", "why")[:1] == ["cold"]
          and g("hot", "why")[:1] == ["hot"] and "hot" in (g("hot", "fx") or []),
          "... cold - worried, shivering, the cameo frosted (and soaked) - and hot (%s, %s)" % (g("cold", "fx"), g("hot", "fx")))
    check(g("pain", "expr") == "pain" and g("pain", "pain") > 0.7 and g("bleeding", "expr") == "scared" and "danger" in (g("bleeding", "fx") or [])
          and g("drowning", "expr") == "scared" and g("drowning", "why")[:1] == ["air"],
          "... in pain (hunched), bleeding badly or drowning afraid, the cameo pulsing red in danger")
    check(g("sick", "expr") == "disgusted" and "sick" in (g("sick", "fx") or []) and g("drunk", "expr") == "dreamy" and g("drunk", "drunk") > 0.5
          and g("drunk", "lids") < 1 and g("drawn", "expr") == "angry" and g("seated", "sit"),
          "... sick, drunk (swaying, heavy-lidded), a weapon drawn, seated (%s)" % [g(k, "expr") for k in ("sick", "drunk", "drawn")])
    check((g("winded", "breath") or [0])[0] > 3 and g("winded", "speech") == 1 and g("dazed", "anim") == "dizzy" and g("dazed", "why")[:1] == ["spark"],
          "... out of breath panting, dazed with a hand to the head (%s, %s)" % (g("winded", "breath"), g("dazed", "anim")))
    check(g("asleep", "lids") == 0 and g("asleep", "out") and g("asleep", "why")[:1] == ["sleep"] and "sleep" in (g("asleep", "fx") or [])
          and g("asleep", "anim") == "look_down" and g("outcold", "out") and g("outcold", "lids") == 0
          and g("dead", "out") and "dead" in (g("dead", "fx") or []) and g("dead", "lids") == 0,
          "... asleep or out cold the eyes shut and the head bowed (upright), dead grey")
    check(g("keepA", "expr") == "worried" and g("keepB", "expr") == "sleepy" and g("noPrev", "expr") == "sleepy",
          "... two close feelings: the one shown keeps its place (no flicker) unless the other is clearly stronger (%s)"
          % [g(k, "expr") for k in ("keepA", "keepB", "noPrev")])
    used = {w for v in se.values() for w in (v.get("why") or [])} | {"sun"}
    check(used <= names, "... every thought bubble's icon is a real one (%s)" % sorted(used - names))
    sm = res.get("scaleM") or []
    check(len(sm) == 4 and all(isinstance(v, (int, float)) and v > 0 for v in sm) and sm == sorted(sm, reverse=True),
          "the scale bar picks a round length for any zoom, shorter as you zoom in (%s)" % sm)


# ===================================================================================================== the browser
JS = r"""
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
const { chromium } = createRequire(process.cwd() + '/')('playwright');
const [ROOT, DATA, PORT, SHOTS] = process.argv.slice(2);
const base = 'http://127.0.0.1:' + PORT;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = async (p, body) => (await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})).json();
const out = { errors: [] };
const srv = spawn('python3', ['main.py', '--no-browser', '--port', PORT, '--data', DATA], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
let srvLog = '';
srv.stdout.on('data', (d) => { srvLog += d; });
srv.stderr.on('data', (d) => { srvLog += d; });
const stopAll = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
process.on('exit', stopAll);
let browser = null;
try {
  for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
  await api('new', { name: 'Hud', seed: '4242', size: 2048, party: true, start: 'town', player_name: 'Tester' });
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world: ' + st.job.error);
    if (st.job && st.job.done && st.session) break;
    await sleep(500);
  }
  await api('settings', { graphics: { max_fps: 20, view_distance: 2, clouds: false, sun_shadows: false, cloud_shadows: false, glow: false,
    ambient_particles: false, weather_particles: false, ground_fx: false, npc_detail: 'low' } });
  browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  page.on('console', (m) => { if (m.type() === 'error') out.errors.push(m.text()); });
  page.on('pageerror', (e) => out.errors.push('pageerror: ' + String(e.stack || e)));
  await page.addInitScript(() => {
    try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ }
    window.AudioContext = undefined; window.webkitAudioContext = undefined;
  });
  const G = (fn, arg) => page.evaluate(fn, arg);
  const shot = async (name) => { if (SHOTS) await page.screenshot({ path: SHOTS + '/' + name + '.png' }).catch(() => null); };
  await page.goto(base);
  await page.waitForFunction(() => window.__boot && window.__boot.menu && document.querySelector('#menu .menu-btns'), null, { timeout: 180000 });
  out.menu = await G(() => ({ logo: (document.querySelector('#menu .logo-txt') || {}).textContent || '', buttons: document.querySelectorAll('#menu .menu-btns .btn .ri').length }));
  await shot('menu');
  await G(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready && window.__boot.game.hud, null, { timeout: 180000 });
  await sleep(4000);
  // ---- the instruments
  out.hud = await G(() => {
    const g = window.__boot.game, q = (s) => document.querySelectorAll(s).length, u = g.hud;
    const bar = (k) => parseFloat(document.querySelectorAll('#meters .need .fill')[k].style.width);
    const c = document.querySelector('#meters .portrait canvas');
    let painted = 0;
    try { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) painted++; } catch (e) { painted = -1; }
    return { arcs: q('#meters .dial .arc-v'), needs: q('#meters .need'), modes: q('#meters .mode-btn'), pods: q('#topbar .pod'), marks: q('#compass .strip .cm'),
      hotbar: q('#hotbar .hslot'), liveOn: document.querySelector('.mode-btn[data-kind=live]').classList.contains('on'),
      hp: document.querySelector('#meters .dial-core .hp').textContent, health: Math.round(u.health * 100),
      food: bar(0), hunger: u.hunger * 100, water: bar(1), thirst: u.thirst * 100,
      wallet: document.querySelector('#meters .wallet .amt').textContent, walletV: g.inv.wallet, painted,
      clock: document.querySelector('#topbar .pod-clock .pod-main').textContent, weather: document.querySelector('#topbar .pod-weather .pod-main').textContent,
      heading: document.querySelector('#topbar .heading').textContent };
  });
  // the tray: no box round it; every need named and its figure on the dark plate (never over the coloured fill), both
  // big enough to read at this size (on the screen: the HUD's scale counted)
  out.tray = await G(() => {
    const tray = document.querySelector('#meters .tray'), cs = getComputedStyle(tray);
    const hs = parseFloat(getComputedStyle(document.getElementById('hud')).getPropertyValue('--hs')) || 1;
    const px = (el) => parseFloat(getComputedStyle(el).fontSize) * hs;
    const labs = [...document.querySelectorAll('#meters .need .lab')], vals = [...document.querySelectorAll('#meters .need .val')];
    return { box: cs.backgroundImage === 'none' && parseFloat(cs.borderTopWidth) === 0 && cs.boxShadow === 'none', hs: Math.round(hs * 1000) / 1000,
      compact: document.getElementById('hud').classList.contains('compact'), labels: labs.map((l) => l.textContent),
      whole: labs.every((l) => l.offsetWidth > 0 && l.scrollWidth <= l.clientWidth + 1), outside: vals.every((v) => !v.closest('.tube') && v.textContent.length > 0),
      valPx: Math.min(...vals.map(px)), labPx: Math.min(...labs.map(px)), vals: vals.map((v) => v.textContent),
      wb: document.querySelector('#meters .wb .word').textContent, wbVal: document.querySelector('#meters .wb .val').textContent,
      mood: tray.style.getPropertyValue('--mood') };
  });
  await shot('hud');
  // a wider window: room in the tray for your portrait - drawn as soon as it shows
  await page.setViewportSize({ width: 1600, height: 900 });
  await sleep(2000);
  out.wide = await G(async () => {
    const c = document.querySelector('#meters .portrait canvas');
    let painted = 0;
    try { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) painted++; } catch (e) { painted = -1; }
    const hud = document.getElementById('hud'), g = window.__boot.game, sv = g.ui.selfView, cam = document.querySelector('#meters .portrait');
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const r = { compact: hud.classList.contains('compact'), shown: c.clientWidth > 0, painted, live: !!(sv && sv.pt) };
    if (!r.live) return r;
    // live: drawn frame after frame while it shows - and not once while the tray is folded away
    const d0 = sv.pt.drawn; await wait(1600); r.frames = sv.pt.drawn - d0;
    hud.classList.add('creative'); await wait(200); const f0 = sv.pt.drawn; await wait(900); r.folded = sv.pt.drawn - f0; hud.classList.remove('creative');
    // how you are: in pain, asleep (the state given straight to it; the next message from the server puts it back)
    sv.update(Object.assign({}, g.hud, { pain: 0.85 }), 0.4);
    r.pain = { expr: sv.res.s.expr[0], bubble: sv._bubble, title: cam.title };
    sv.update(Object.assign({}, g.hud, { sleeping: true }), 0.4);
    r.sleep = { lids: sv._compose().lids, bubble: sv._bubble, dim: cam.classList.contains('p-sleep') };
    sv.update(g.hud, 0.9);
    // what happens to you: a discovery (surprise), a meal (a bite, chewing), a blow (a flinch, a red flash), words said
    g.ui.notify('discovery', 'You have come upon a stone circle.');
    r.surprised = sv.cur && sv.cur.name;
    sv.react('eat');
    const ce = sv._compose();
    r.eat = { pose: ce.pose, chew: ce.speech };
    sv.react('hurt', 1);
    r.hurt = { cur: sv.cur && sv.cur.name, flinch: sv.flinch, flash: cam.classList.contains('p-hit') };
    sv.speak('Good morning!');
    r.speech = sv._compose().speech;
    r.hover = getComputedStyle(cam).pointerEvents;
    return r;
  });
  await shot('hud_wide');
  await page.setViewportSize({ width: 1280, height: 720 });
  await sleep(800);
  // ---- F4: the needs fold away into the dial, and back
  await G(() => window.__boot.game.link.send({ t: 'creative', on: true }));
  await page.waitForFunction(() => window.__boot.game.creative, null, { timeout: 30000 });
  // (the fold is a CSS transition: on a busy software-rendered page its frames can come late - wait for it to end)
  await page.waitForFunction(() => getComputedStyle(document.querySelector('#meters .tray')).opacity === '0'
    && parseFloat(getComputedStyle(document.querySelector('#meters .dial .arc-v.hp')).strokeDashoffset) > 99.5, null, { timeout: 15000 }).catch(() => null);
  await sleep(300);
  out.creative = await G(() => {
    const cs = (s) => getComputedStyle(document.querySelector(s));
    return { cls: document.getElementById('hud').classList.contains('creative'), tray: cs('#meters .tray').opacity, conds: cs('#meters .conds').opacity,
      arc: parseFloat(cs('#meters .dial .arc-v.hp').strokeDashoffset), btn: document.querySelector('.mode-btn[data-kind=creative]').classList.contains('on'),
      badge: !document.getElementById('creativebadge').classList.contains('hidden'), canister: !document.getElementById('canister').classList.contains('hidden'),
      face: cs('#meters .dial-core .f-cre').transform, card: document.getElementById('modecard').textContent };
  });
  await shot('creative');
  await G(() => window.__boot.game.link.send({ t: 'creative', on: false }));
  await page.waitForFunction(() => !window.__boot.game.creative, null, { timeout: 30000 });
  await page.waitForFunction(() => getComputedStyle(document.querySelector('#meters .tray')).opacity === '1'
    && [...document.querySelectorAll('#meters .need')].every((n) => getComputedStyle(n).opacity === '1'), null, { timeout: 15000 }).catch(() => null);
  await sleep(300);
  out.survival = await G(() => {
    const cs = (s) => getComputedStyle(document.querySelector(s));
    return { cls: document.getElementById('hud').classList.contains('creative'), tray: cs('#meters .tray').opacity,
      needs: [...document.querySelectorAll('#meters .need')].map((n) => getComputedStyle(n).opacity), arc: parseFloat(cs('#meters .dial .arc-v.hp').strokeDashoffset),
      health: window.__boot.game.hud.health, btn: document.querySelector('.mode-btn[data-kind=creative]').classList.contains('on') };
  });
  // ---- F6: out of your eyes and back, the camera sampled every frame
  await G(() => {
    const g = window.__boot.game;
    window.__cam = [];
    const loop = () => {
      const c = g.admin.camOn ? g.admin.camera : g.camera;
      window.__cam.push({ t: performance.now(), adm: g.admin.camOn, dir: g.admin.fly ? g.admin.fly.dir : 0, x: c.position.x, y: c.position.y, z: c.position.z, fov: c.fov });
      if (window.__camOn) requestAnimationFrame(loop);
    };
    window.__camOn = true;
    requestAnimationFrame(loop);
  });
  await sleep(400);
  out.eye0 = await G(() => { const c = window.__boot.game.camera; return [c.position.x, c.position.y, c.position.z, c.fov]; });
  await G(() => window.__boot.game.input.emit('action', 'admin', null));
  out.f6in = await G(() => { const a = window.__boot.game.admin; return { active: a.active, camOn: a.camOn, dir: a.fly && a.fly.dir, body: document.body.classList.contains('admin'),
    tools: !!document.getElementById('admintools'), bar: !!document.getElementById('adminbar'), over: document.querySelector('.mode-btn[data-kind=overseer]').classList.contains('on') }; });
  await page.waitForFunction(() => !window.__boot.game.admin.fly, null, { timeout: 30000 });       // (landed: the flight's time is the frames')
  await sleep(300);
  out.overseer = await G(() => { const a = window.__boot.game.admin, c = a.camera; return { fly: !!a.fly, d: c.position.distanceTo(a.focus), dist: a.dist, fov: c.fov,
    drop: a.armDrop(), vm: window.__boot.game.player.vmRoot.visible, speeds: document.querySelectorAll('#adminbar .speed button').length,
    speedOn: document.querySelectorAll('#adminbar .speed button.on').length, cut: a.cutAt() }; });
  await shot('overseer');
  await G(() => window.__boot.game.input.emit('action', 'admin', null));
  out.f6out = await G(() => { const a = window.__boot.game.admin; return { active: a.active, camOn: a.camOn, dir: a.fly && a.fly.dir, body: document.body.classList.contains('admin'),
    live: document.querySelector('.mode-btn[data-kind=live]').classList.contains('on') }; });
  await page.waitForFunction(() => !window.__boot.game.admin.camOn, null, { timeout: 30000 });
  await sleep(700);
  out.back = await G(() => { const g = window.__boot.game, a = g.admin, c = g.camera;
    return { camOn: a.camOn, tools: !!document.getElementById('admintools'), eye: [c.position.x, c.position.y, c.position.z, c.fov], vm: g.player.vmRoot.visible, drop: a.armDrop(), cut: a.cutAt() }; });
  // the mode buttons do the same when clicked (with the mouse free)
  await G(() => window.__boot.game.input.unlock());
  await sleep(300);
  await G(() => document.querySelector('.mode-btn[data-kind=overseer]').dispatchEvent(new MouseEvent('mousedown', { bubbles: true })));
  out.clickOver = await G(() => window.__boot.game.admin.active);
  await page.waitForFunction(() => !window.__boot.game.admin.fly, null, { timeout: 30000 });
  await G(() => document.querySelector('.mode-btn[data-kind=live]').dispatchEvent(new MouseEvent('mousedown', { bubbles: true })));
  out.clickLive = await G(() => window.__boot.game.admin.active);
  await page.waitForFunction(() => !window.__boot.game.admin.camOn, null, { timeout: 30000 });
  out.cam = await G(() => { window.__camOn = false; return window.__cam; });
  // ---- the conditions, every notice kind, every weather
  out.conds = await G(async () => {
    const g = window.__boot.game, I = await import('/js/icons.js');
    const u = Object.assign({}, g.hud, { pain: 0.5, bleed: 0.7, breath: 0.2, shock: 2, conscious: 0.5, bac: 0.2, nausea: 0.7, temp: 34, wet: 0.8, drawn: true,
      sitting: true, sleeping: true, god: true, creative: false, effects: ['haste'] });
    g.ui.updateHud(u, g.env.clock, g.env.weather);
    const chips = [...document.querySelectorAll('#meters .cond')].map((c) => c.textContent);
    const urgent = document.querySelectorAll('#meters .cond.urgent').length;
    for (const k of Object.keys(I.KIND_ICON)) g.ui.notify(k, 'A notice of the kind ' + k);
    const wx = [];
    for (const l of ['Clear', 'Cloudy', 'Overcast', 'Fog', 'Rain', 'Heavy rain', 'Thunderstorm', 'Sleet', 'Snowfall', 'Heavy snow', 'Blizzard'])
      for (const night of [false, true]) { g.ui._weather({ label: l, temp: 5, speed: 9 }, { sun: night ? -0.5 : 0.6, light: night ? 0.1 : 1 }); wx.push(g.ui.wxIcon.className); }
    g.ui.updateHud(g.hud, g.env.clock, g.env.weather);
    return { chips, urgent, wx, notes: document.querySelectorAll('#notify .note .note-ic').length };
  });
  await shot('conditions');
  // ---- the map and its key
  await G(() => window.__boot.game.openMap());
  await page.waitForFunction(() => document.querySelector('#mapwin .mapkey'), null, { timeout: 20000 });
  await sleep(1500);
  out.map = await G(async () => {
    const g = window.__boot.game, m = g.ui.find('map').obj, key = document.querySelector('#mapwin .mapkey');
    const res = { tabs: {}, sizes: [] };
    if (key.classList.contains('closed')) key.querySelector('.mk-head').click();
    for (const k of ['towns', 'places', 'routes', 'life', 'realms']) {
      key.querySelector('.mk-tab[data-k=' + k + ']').click();
      await new Promise((r) => setTimeout(r, 150));
      res.tabs[k] = key.querySelectorAll('.mk-row').length;
      for (const c of key.querySelectorAll('.mk-row canvas')) { const b = c.getBoundingClientRect(); res.sizes.push(Math.round(b.width) + 'x' + Math.round(b.height)); }
    }
    res.civs = ((g.mapInfo && g.mapInfo.civs) || []).length;
    key.querySelector('.mk-tab[data-k=towns]').click();
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    // survival: your map - the towns you have been to or seen, nothing else (every town is known to the game)
    const tr = await (await fetch('/api/travel')).json();
    const found = new Set([...(tr.discovered || []), ...(tr.visited || [])]);
    const on = m._mapTowns();
    res.your = { all: g.mapInfo.towns.length, onMap: on.length, onlyFound: on.every((t) => found.has(t.id)), found: found.size,
      here: tr.here ? on.some((t) => t.id === tr.here) : on.some((t) => (tr.visited || []).includes(t.id)) };
    const unseen = g.mapInfo.towns.find((t) => !found.has(t.id));
    if (unseen) {
      const cx = m.cx, cz = m.cz, sc = m.scale;
      m.cx = unseen.x; m.cz = unseen.z; m.scale = 1; m.draw();
      res.your.unseenClick = !!m._placeAt(m.canvas.clientWidth / 2, m.canvas.clientHeight / 2);
      m.cx = cx; m.cz = cz; m.scale = sc; m.draw();
    }
    // the key's switches: the kind of your home town alone, the counts, the filter's chips, "Show all"
    const home = on.find((t) => t.id === tr.here) || on[0];
    if (home) {
      const r = key.querySelector('.mk-row.sw[data-cat=town][data-val=' + home.type + ']');
      const n0 = r.querySelector('.mk-n').textContent;
      r.click(); await wait(150);
      const bar = key.querySelector('.mk-filter');
      res.sw = { kind: home.type, count: n0, want: String(on.filter((t) => t.type === home.type).length), on: r.classList.contains('on'), bar: !bar.classList.contains('hidden'),
        chip: (bar.querySelector('.mk-chip') || {}).textContent || '', badge: !key.querySelector('.mk-badge').classList.contains('hidden'),
        dot: key.querySelector('.mk-tab[data-k=towns]').classList.contains('has'), shown: Object.assign({}, m.shown),
        onlyKind: m._mapTowns().filter((t) => m._passTown(t)).every((t) => t.type === home.type), sitesHidden: m._sites().every((q) => !m._passSite(q)),
        offRows: key.querySelectorAll('.mk-row.sw.off').length + key.querySelectorAll('.mk-row.sw.none').length };
      // hover: every such place glows (the preview) - drawn without a fault
      r.dispatchEvent(new MouseEvent('mouseenter')); await wait(120);
      res.sw.hover = m.keyHover && m.keyHover.val === home.type;
      r.dispatchEvent(new MouseEvent('mouseleave'));
      key.querySelector('.mk-all').click(); await wait(150);
      res.sw.cleared = Object.values(m.filter).every((v) => v.size === 0) && bar.classList.contains('hidden') && key.querySelector('.mk-badge').classList.contains('hidden');
    }
    // the address book: your town bookmarked from its panel (the toggle under its name), listed above the key with its
    // picture, a click there opening its panel as a click on the map does, taken out again from the panel
    const waitFor = async (fn, ms = 15000) => { const t0 = performance.now(); while (!fn() && performance.now() - t0 < ms) await wait(120); return fn(); };
    if (home) {
      for (const b of g.bookmarks || []) g.link.send({ t: 'map_bookmark', remove: b.id });
      await waitFor(() => !(g.bookmarks || []).length);
      await m.select(home); await wait(300);
      const tg = m.side.querySelector('.bm-toggle');
      const bk = { toggle: !!tg, under: !!(tg && tg.closest('.bm-row') && tg.closest('.bm-row').previousElementSibling && tg.closest('.bm-row').previousElementSibling.classList.contains('tkind')), off: tg ? tg.textContent : '' };
      if (tg) tg.click();
      bk.added = await waitFor(() => (g.bookmarks || []).some((b) => b.id === home.id));
      await wait(300);
      const rows = [...document.querySelectorAll('#mapwin .mapbook .mb-row')];
      const cv = rows[0] && rows[0].querySelector('canvas');
      bk.rows = rows.length; bk.name = rows[0] ? rows[0].querySelector('.mb-name').textContent : ''; bk.sub = rows[0] ? rows[0].querySelector('.mb-sub').textContent : '';
      bk.pic = cv ? Math.round(cv.getBoundingClientRect().width) + 'x' + Math.round(cv.getBoundingClientRect().height) : '';
      bk.count = document.querySelector('#mapwin .mb-count').textContent;
      const kb2 = document.querySelector('#mapwin .mapbook').getBoundingClientRect(), kk = key.getBoundingClientRect();
      bk.above = kb2.bottom <= kk.top + 1 && Math.abs(kb2.width - kk.width) < 1 && Math.abs(kb2.left - kk.left) < 1;
      bk.on = (m.side.querySelector('.bm-toggle') || {}).textContent;
      await m.select(null); await wait(200);
      if (rows[0]) rows[0].click();
      await wait(500);
      bk.opened = !!(m.sel && m.sel.id === home.id) && !m.side.classList.contains('hidden') && document.querySelector('#mapwin .mb-row').classList.contains('sel');
      const tg2 = m.side.querySelector('.bm-toggle');
      if (tg2) tg2.click();
      bk.removed = await waitFor(() => !(g.bookmarks || []).some((b) => b.id === home.id));
      await wait(300);
      bk.empty = !!document.querySelector('#mapwin .mapbook .mb-empty');
      res.book = bk;
    }
    // the roads: how long each kind is, a switch of its own (the towns stay)
    key.querySelector('.mk-tab[data-k=routes]').click(); await wait(120);
    res.roads = [...key.querySelectorAll('.mk-row.sw[data-cat=line]')].map((x) => x.querySelector('.mk-n').textContent);
    const road = key.querySelector('.mk-row.sw[data-cat=line]:not(.none)');
    if (road) {
      road.click(); await wait(120);
      res.roadOnly = { towns: m._mapTowns().every((t) => m._passTown(t)), others: [...key.querySelectorAll('.mk-row.sw[data-cat=line]')].filter((x) => x !== road && !x.classList.contains('none')).every((x) => x.classList.contains('off')) };
      road.click(); await wait(120);
    }
    key.querySelector('.mk-tab[data-k=towns]').click(); await wait(120);
    // creative mode (F4): every town and site on the map - and a double-click shows a kind alone
    g.link.send({ t: 'creative', on: true });
    for (let i = 0; i < 80 && !(g.creative && m.creative && m.places.some((q) => q.kind === 'site')); i++) await wait(150);
    await wait(600);
    const hiddenN = m.places.filter((q) => q.kind === 'town').length;
    res.creative = { onMap: m._mapTowns().length, want: g.mapInfo.towns.length + hiddenN, hidden: hiddenN, sites: m._sites().length };
    const vil = [...key.querySelectorAll('.mk-row.sw[data-cat=town]')].find((x) => !x.classList.contains('none') && x.dataset.val !== (home && home.type));
    if (vil) {
      vil.dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); await wait(150);
      res.creative.solo = { kind: vil.dataset.val, only: [...m.filter.town].join(','), shown: m.shown.towns, want: m._mapTowns().filter((t) => t.type === vil.dataset.val).length };
      key.querySelector('.mk-all').click(); await wait(120);
    }
    g.link.send({ t: 'creative', on: false });
    for (let i = 0; i < 80 && (g.creative || m.creative); i++) await wait(150);
    await wait(600);
    res.back = { onMap: m._mapTowns().length };
    const kb = key.getBoundingClientRect();
    const rc = (on) => key.dispatchEvent(new MouseEvent('mousedown', { button: 2, clientX: kb.left + kb.width / 2, clientY: kb.top + kb.height / 2, bubbles: true }));
    rc(); res.markerSet = !!g.marker;
    await new Promise((r) => setTimeout(r, 300));
    rc(); res.markerGone = !g.marker;
    const s0 = m.scale;
    document.querySelectorAll('#mapwin .mapzoom .btn')[0].click();
    res.zoom = m.scale / s0;
    key.querySelector('.mk-head').click(); res.closed = key.classList.contains('closed');
    key.querySelector('.mk-head').click(); res.opened = !key.classList.contains('closed');
    return res;
  });
  await shot('map');
  await G(() => window.__boot.game.ui.closeAll());
  await sleep(400);
  // ---- every window, every tab - and every icon in each of them a known one
  const steps = [
    ['inventory', () => window.__boot.game.input.emit('action', 'inventory', null)],
    ['journal', () => window.__boot.game.input.emit('action', 'journal', null)],
    ['settings', () => window.__boot.game.openSettings()],
    ['pause', async () => { const P = await import('/js/panels.js'); const g = window.__boot.game; g.openWin(P.pauseWindow(g)); }],
    ['death', async () => { const P = await import('/js/panels.js'); const g = window.__boot.game; g.openWin(P.deathWindow(g, 'a test'), { sticky: true }); }],
    ['npc', () => { const g = window.__boot.game; const e = [...g.entities.map.values()].find((x) => x.last && x.last.type === 'npc' && !x.last.dead);
      g.link.emit('npc_menu', { id: e ? e.id : 'n0', name: e ? e.last.name : 'Someone', menu: ['talk', 'trade', 'give', 'compliment', 'insult', 'flirt', 'ask_follow', 'dismiss', 'hug', 'touch_arm', 'push', 'attack', 'thoughts', 'inventory', 'favorite', 'release', 'field'],
        rel: { like: 0.3, trust: 0.2, familiarity: 0.4, romance: 0.1, fear: 0.1 }, emotions: [['joy', 0.5]], activity: 'walking' }); }],
    ['inspect', () => { const g = window.__boot.game; const e = [...g.entities.map.values()].find((x) => x.last && x.last.type === 'npc' && !x.last.dead); if (e) g.link.send({ t: 'npc_inspect', id: e.id }); }],
    ['shop', () => window.__boot.game.link.emit('shop', { view: { key: 'x', name: 'The Brass Kettle', type: 'general_store', standing: 'stranger', intimacy: 0.1, cash: 340, accepts: ['*'], sell_rate: 0.5,
      items: [{ i: 0, item: { k: 'bread', n: 6 }, price: 2.5 }] } })],
    ['market', () => window.__boot.game.link.emit('market', { view: { wallet: 10, value: 5, sentiment: 0.1, portfolio: [], companies: [{ t: 'KTW', name: 'Kettenwerk Iron', sector: 'mining', town: 'K', price: 12.4, hist: [10, 11, 12.4] }], events: [] } })],
    ['realty', () => window.__boot.game.link.emit('realty', { town: 'Ashford', wallet: 100, home: null, houses: [{ key: 'h1', name: 'Rose Cottage', kind: 'cottage', beds: 1, rooms: 3, beauty: 0.6, price: 400, x: 10, z: 10 }],
      lots: [{ key: 'l1', w: 9, d: 9, price: 50, build: [100, 200, 400], x: 12, z: 12 }], building: [] })],
    ['party', () => { const g = window.__boot.game; g._wantParty = true; g.link.emit('party', { members: [], pets: [], tags: { friend: 0.5 }, rep: [] }); }],
    ['container', () => window.__boot.game.link.emit('container', { title: 'Chest', inv: [null, { k: 'bread', n: 2 }], owner: null, own: true })],
    ['station', () => window.__boot.game.link.emit('station', { label: 'Workbench', tier: 1, station: 'workbench', pos: [0, 0, 0], owner: null, fee: 0, upgrade: { tier: 2, need: { iron_ingot: 2 } }, own: true })],
    ['creature', () => window.__boot.game.creatureMenu({ last: { name: 'Biscuit', sp: 'dog', hp: 1, owner: 'player', id: 'c1' } })],
    ['read', () => window.__boot.game.openRead('A letter', 'Dear friend...')],
    ['write', () => window.__boot.game.openWrite(0, { k: 'book_blank', n: 1 })],
    ['sign', () => { const g = window.__boot.game, p = g.player.pos; g.link.emit('sign_edit', { x: Math.floor(p[0]), y: Math.floor(p[1]) + 1, z: Math.floor(p[2]), text: 'Hello', block: 'sign' }); }],
    ['display', async () => { const g = window.__boot.game, p = g.player.pos; const DP = await import('/js/display_pose.js');
      const X = Math.floor(p[0]) + 1, Y = Math.floor(p[1]), Z = Math.floor(p[2]);
      // (the panel closes itself when the block under it is no stand: the stand the faked message names is put there - in
      // the client's world only, and taken away again once the window is closed)
      const real = g.world.get; window.__hudRealGet = real;
      g.world.get = (x, y, z) => (x === X && y === Y && z === Z ? g.displays.standId : real.call(g.world, x, y, z));
      g.link.emit('display_open', { pos: [X, Y, Z], v: 1, occ: null, name: null, cfg: DP.cleanCfg({}).cfg, presets: [], pf: 1, creative: true }); }],
    ['travel', () => { const g = window.__boot.game, p = g.player.pos;
      g.travel.onMessage({ phase: 'depart', to: 'Ashford', from: 'Here', start: [p[0], p[2]], goal: [p[0] + 300, p[2]], route: [[p[0], p[2]], [p[0] + 300, p[2]]], size: 2048, label: '3 hours', pace: 'on foot', party: ['A'], pets: [] });
      g.travel.onMessage({ phase: 'road', p: 0.5, pos: [p[0] + 150, p[2]], doing: 'On the road' }); }],
  ];
  out.windows = {};
  out.icons = { n: 0, bad: [] };
  const audit = () => G(async () => {
    const I = await import('/js/icons.js');
    const known = new Set(I.ICON_NAMES);
    const bad = [];
    let n = 0;
    for (const el of document.querySelectorAll('i.ri')) {
      n++;
      const m = [...el.classList].find((c) => c.startsWith('ri-'));
      if (!m || !known.has(m.slice(3))) bad.push(el.className);
    }
    return { n, bad };
  });
  for (const [name, fn] of steps) {
    try {
      await G(fn);
      await sleep(name === 'inspect' ? 2500 : 900);
      out.windows[name] = await G(async () => {
        const win = [...document.querySelectorAll('.win, #adminpanel')].pop();
        const r = { open: !!win, title: win ? ((win.querySelector('.ptitle .ttl') || win.querySelector('h1') || win.querySelector('.ttl') || {}).textContent || '') : '', titleIcon: !!(win && win.querySelector('.ptitle .ti, #deathscreen > .ri, .kick .ri')), tabs: 0 };
        const tabs = win ? [...win.querySelectorAll('.tabs .tab')] : [];
        r.tabs = tabs.length;
        for (const t of tabs) { t.click(); await new Promise((res) => setTimeout(res, 120)); }
        return r;
      });
      await shot('win_' + name);
      const a = await audit();
      out.icons.n += a.n;
      for (const b of a.bad) if (!out.icons.bad.includes(b)) out.icons.bad.push(b);
      if (name === 'travel') await G(() => window.__boot.game.travel.dispose());
      await G(() => window.__boot.game.ui.closeAll());
      if (name === 'display') await G(() => { const w = window.__boot.game.world, real = window.__hudRealGet; if (!real) return; if (real === Object.getPrototypeOf(w).get) delete w.get; else w.get = real; delete window.__hudRealGet; });
      await sleep(250);
    } catch (e) { out.windows[name] = { error: String(e).slice(0, 300) }; }
  }
  // ---- a question in the game's own style (dialog.js): Escape (a real key press) answers it - and closes nothing behind it
  out.dialog = await G(async () => {
    const g = window.__boot.game, wait = (ms) => new Promise((r) => setTimeout(r, ms));
    g.openSettings();
    await wait(400);
    [...document.querySelectorAll('#settings .btn.danger')].pop().click();
    await wait(300);
    const card = document.querySelector('.rb-dialog');
    return { shown: !!card, title: card ? card.querySelector('.ttl').textContent : '', icon: !!(card && card.querySelector('.ptitle .ti')), buttons: card ? card.querySelectorAll('.btn').length : 0 };
  });
  await page.keyboard.press('Escape');
  await sleep(400);
  Object.assign(out.dialog, await G(() => {
    const r = { gone: !document.querySelector('.rb-dialog'), settingsStill: !!document.getElementById('settings') };
    window.__boot.game.ui.closeAll();
    return r;
  }));
} catch (e) {
  out.fatal = String(e.stack || e);
}
if (browser) await browser.close().catch(() => null);
await api('quit', {}).catch(() => null);
await sleep(500);
stopAll();
out.serverErrors = srvLog.split('\n').filter((l) => /Traceback|Error/.test(l)).slice(0, 10);
console.log(JSON.stringify(out));
process.exit(0);
"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def browser_part(node, keep, shots):
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, text=True, cwd=ROOT)
    if probe.returncode != 0:
        print("     (the browser part skipped: Playwright is not installed for Node)")
        return
    data = tempfile.mkdtemp(prefix="hud_")
    tmp = tempfile.mkdtemp(prefix="hud_js_")
    try:
        with open(os.path.join(tmp, "hud.mjs"), "w", encoding="utf-8") as f:
            f.write(JS)
        if shots:
            os.makedirs(shots, exist_ok=True)
        r = subprocess.run([node, os.path.join(tmp, "hud.mjs"), ROOT, data, str(free_port()), shots or ""],
                           capture_output=True, text=True, timeout=1500, cwd=ROOT)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser ran (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return
        if res.get("fatal"):
            check(False, "the browser ran (%s)" % res["fatal"][:900])
        mn = res.get("menu") or {}
        check("RUST" in mn.get("logo", "") and "BLOOM" in mn.get("logo", "") and mn.get("buttons", 0) >= 4,
              "the start menu says Rust & Bloom, every button with its icon (%s)" % mn)
        hd = res.get("hud") or {}
        check(hd.get("arcs") == 3 and hd.get("needs") == 6 and hd.get("modes") == 3 and hd.get("pods") == 2 and hd.get("hotbar") == 9 and hd.get("marks", 0) >= 40,
              "the HUD: three rings on the dial, six needs, three mode buttons, the compass with its two pods, nine hotbar slots (%s)"
              % {k: hd.get(k) for k in ("arcs", "needs", "modes", "pods", "hotbar", "marks")})
        check(hd.get("hp") == str(hd.get("health")) and abs(hd.get("food", -1) - hd.get("hunger", -9)) < 0.6 and abs(hd.get("water", -1) - hd.get("thirst", -9)) < 0.6,
              "the dial's number is your health and the needs' bars follow the server (%s/%s, food %s/%s, water %s/%s)"
              % (hd.get("hp"), hd.get("health"), hd.get("food"), round(hd.get("hunger", 0), 1), hd.get("water"), round(hd.get("thirst", 0), 1)))
        check(hd.get("liveOn") and re.match(r"^-?¤[\d.,]+$", hd.get("wallet", "")) is not None,
              "you are Live, and your purse shows what you carry (%s, %s)" % (hd.get("wallet"), hd.get("walletV")))
        ty, wd = res.get("tray") or {}, res.get("wide") or {}
        check(wd.get("live") and wd.get("frames", 0) > 0 and wd.get("folded") == 0,
              "your portrait is live: drawn frame after frame while it shows (%s in 1.6 s here), not once while the tray is folded away (%s)"
              % (wd.get("frames"), wd.get("folded")))
        pn, sl = wd.get("pain") or {}, wd.get("sleep") or {}
        check(pn.get("expr") == "pain" and pn.get("bubble") == "pain" and "pain" in (pn.get("title") or "") and sl.get("lids") == 0 and sl.get("bubble") == "sleep" and sl.get("dim"),
              "... its face and its thought bubble follow how you are (in pain: %s; asleep: %s)" % (pn, sl))
        ea, hu = wd.get("eat") or {}, wd.get("hurt") or {}
        check(wd.get("surprised") == "surprised" and ea.get("pose") == "bite" and ea.get("chew") == 1 and hu.get("cur") == "hurt" and hu.get("flinch", 0) > 0.9
              and hu.get("flash") and wd.get("speech") == 1 and wd.get("hover") == "auto",
              "... and what happens to you: a discovery surprises it, a meal goes to its mouth, a blow makes it flinch (the cameo flashing), it says what you say; the mouse over it while free (%s)"
              % {k: wd.get(k) for k in ("surprised", "eat", "hurt", "speech", "hover")})
        check((ty.get("compact") or hd.get("painted", 0) > 200) and not wd.get("compact") and wd.get("shown") and wd.get("painted", 0) > 200,
              "your portrait is drawn in the tray - left out of a narrow window's (%s), drawn as soon as there is room (%s)"
              % ("compact" if ty.get("compact") else "%s pixels" % hd.get("painted"), wd))
        check(ty.get("box") and ty.get("labels") == ["Food", "Water", "Energy", "Warmth", "Hygiene", "Bladder"] and ty.get("whole") and ty.get("outside"),
              "the tray has no box round it; every need is named in full, its figure on the plate beside the name, not over the fill (%s)"
              % {k: ty.get(k) for k in ("box", "labels", "whole", "outside", "vals")})
        check(ty.get("valPx", 0) >= 10.5 and ty.get("labPx", 0) >= 8.0,
              "... large enough to read at 1280 x 720 (figures %.1f px, names %.1f px on the screen; scale %s%s)"
              % (ty.get("valPx", 0), ty.get("labPx", 0), ty.get("hs"), ", compact: no portrait" if ty.get("compact") else ""))
        check(ty.get("wb") in ("Thriving", "Content", "Getting by", "Uneasy", "Struggling", "Miserable") and re.match(r"^\d+%$", ty.get("wbVal", "")) and ty.get("mood"),
              "the wellbeing gauge says how it is going in a word and a figure, its colour on the tray (%s, %s, %s)" % (ty.get("wb"), ty.get("wbVal"), ty.get("mood")))
        check(re.match(r"^\d\d:\d\d$", hd.get("clock", "")) is not None and hd.get("weather") and re.match(r"^[NESW]{1,2} \d+°$", hd.get("heading", "")) is not None,
              "the day wheel's time, the weather and your heading (%s, %s, %s)" % (hd.get("clock"), hd.get("weather"), hd.get("heading")))
        cr, sv = res.get("creative") or {}, res.get("survival") or {}
        check(cr.get("cls") and cr.get("tray") == "0" and cr.get("conds") == "0" and abs(cr.get("arc", 0) - 100) < 0.5,
              "F4: the needs fold away into the dial and the rings draw back (%s)" % {k: cr.get(k) for k in ("cls", "tray", "conds", "arc")})
        check(cr.get("btn") and cr.get("badge") and cr.get("canister") and "Creative" in (cr.get("card") or ""),
              "... the creative button lit, the badge, the canister and a card saying so (%s)" % {k: cr.get(k) for k in ("btn", "badge", "canister", "card")})
        check(not sv.get("cls") and sv.get("tray") == "1" and all(o == "1" for o in sv.get("needs", [])) and not sv.get("btn")
              and sv.get("arc", 100) < 100 - 100 * (sv.get("health", 1) - 0.01),
              "... and back in survival they unfold again, every need in its place, the rings back (%s)" % sv)
        f6i, ov, f6o, bk = res.get("f6in") or {}, res.get("overseer") or {}, res.get("f6out") or {}, res.get("back") or {}
        check(f6i.get("active") and f6i.get("camOn") and f6i.get("dir") == 1 and f6i.get("body") and f6i.get("tools") and f6i.get("bar") and f6i.get("over"),
              "F6: the overseer's view - a flight out begins, the tools come, the Overseer button is lit (%s)" % f6i)
        check(not ov.get("fly") and abs(ov.get("d", 0) - ov.get("dist", -1)) < 0.6 and abs(ov.get("fov", 0) - 55) < 0.5 and ov.get("drop") == 1 and not ov.get("vm"),
              "... it lands in the overseer's place, its field of view narrowed, the arm in your hand out of sight (%s)" % ov)
        check(ov.get("speeds") == 5 and ov.get("speedOn") == 1 and ov.get("cut", 1e9) < 1e6, "... the speed buttons (one lit) and the cutaway (%s)" % ov)
        check(not f6o.get("active") and f6o.get("camOn") and f6o.get("dir") == -1 and not f6o.get("body") and f6o.get("live"),
              "F6 again: the flight back into your eyes begins, the Live button lit (%s)" % f6o)
        e0, eb = res.get("eye0") or [0, 0, 0, 0], bk.get("eye") or [9, 9, 9, 9]
        check(not bk.get("camOn") and not bk.get("tools") and bk.get("vm") and bk.get("drop") == 0 and bk.get("cut") is None,
              "... it lands, the tools gone, the arm back, no cutaway (%s)" % {k: bk.get(k) for k in ("camOn", "tools", "vm", "drop", "cut")})
        cam = res.get("cam") or []
        outs = [c for c in cam if c["adm"]]
        first_out = next((c for c in cam if c["adm"] and c["dir"] == 1), None)
        last_in = None
        for i in range(1, len(cam)):
            if cam[i - 1]["adm"] and not cam[i]["adm"]:
                last_in = cam[i - 1]
                break
        flight = max((((c["x"] - e0[0]) ** 2 + (c["y"] - e0[1]) ** 2 + (c["z"] - e0[2]) ** 2) ** 0.5 for c in outs), default=0)
        jumps = [((cam[i]["x"] - cam[i - 1]["x"]) ** 2 + (cam[i]["y"] - cam[i - 1]["y"]) ** 2 + (cam[i]["z"] - cam[i - 1]["z"]) ** 2) ** 0.5 for i in range(1, len(cam))]
        d0 = ((first_out["x"] - e0[0]) ** 2 + (first_out["y"] - e0[1]) ** 2 + (first_out["z"] - e0[2]) ** 2) ** 0.5 if first_out else 99
        check(first_out is not None and d0 < 0.35 * max(1, flight) and flight > 5,
              "the flight starts in your eyes (%.2f blocks from them, the flight %.1f blocks long)" % (d0, flight))
        check(jumps and max(jumps) < max(3.0, 0.36 * flight), "... and moves on without a jump at any frame (%.2f at most, over %d frames)" % (max(jumps or [0]), len(cam)))
        dl = (((last_in["x"] - eb[0]) ** 2 + (last_in["y"] - eb[1]) ** 2 + (last_in["z"] - eb[2]) ** 2) ** 0.5) if last_in else 99
        check(last_in is not None and dl < 0.6 and abs(eb[3] - e0[3]) < 0.5 and ((eb[0] - e0[0]) ** 2 + (eb[2] - e0[2]) ** 2) ** 0.5 < 0.6,
              "the flight back ends exactly in your eyes, with your own field of view (%.2f blocks off; fov %.1f)" % (dl, eb[3]))
        check(res.get("clickOver") is True and res.get("clickLive") is False, "the Overseer and Live buttons, clicked with the mouse free, do the same")
        cd = res.get("conds") or {}
        check(len(cd.get("chips", [])) == 14 and cd.get("urgent", 0) == 4,
              "fourteen conditions at once over the tray (freezing and overheating are never both), the dangerous four urgent (%d, %d urgent: %s)" % (len(cd.get("chips", [])), cd.get("urgent", 0), cd.get("chips")))
        check(cd.get("notes", 0) >= 7, "a notice of every kind, each with its icon (%s shown at once)" % cd.get("notes"))
        wx = cd.get("wx") or []
        check(len(wx) == 22 and len(set(wx)) >= 10, "the weather pod has an icon for every weather by day and night (%d different)" % len(set(wx)))
        mp = res.get("map") or {}
        tabs = mp.get("tabs") or {}
        check(tabs.get("towns") == 17 and tabs.get("places") == 10 and tabs.get("routes") == 7 and tabs.get("life") == 13 and tabs.get("realms") == mp.get("civs"),
              "the map's key: 13 settlements and 4 marks, 6 sites and 4 marks, 4 roads, a river and 2 journeys, 13 for life, every realm known (%s, %s realms)" % (tabs, mp.get("civs")))
        sizes = set(mp.get("sizes") or [])
        check(sizes and sizes <= {"30x24", "64x20"}, "every picture in the key its own size, none stretched (%s)" % sorted(sizes))
        yr = mp.get("your") or {}
        check(yr.get("onMap", 0) >= 1 and yr.get("onlyFound") and yr.get("here") and yr.get("onMap", 0) < yr.get("all", 0) and yr.get("unseenClick") is False,
              "survival: your map shows only the towns you have been to or seen (%d of %d, your town among them), an unseen town is not there to click (%s)"
              % (yr.get("onMap", 0), yr.get("all", 0), yr))
        sw = mp.get("sw") or {}
        check(sw.get("count") == sw.get("want") and sw.get("on") and sw.get("bar") and sw.get("badge") and sw.get("dot") and sw.get("onlyKind") and sw.get("sitesHidden")
              and (sw.get("shown") or {}).get("sites") == 0 and (sw.get("shown") or {}).get("exps") == 0 and sw.get("offRows", 0) >= 12,
              "the key: a click shows that kind alone (%s: %s on your map), the rest of the land's places hidden, its chip, the badge and the tab's dot (%s)"
              % (sw.get("kind"), sw.get("count"), {k: sw.get(k) for k in ("on", "bar", "chip", "badge", "dot", "shown", "offRows")}))
        check(sw.get("hover") and sw.get("cleared"), "... hovering an entry lights its places; \"Show all\" brings everything back (%s)" % {k: sw.get(k) for k in ("hover", "cleared")})
        bk = mp.get("book") or {}
        check(bk.get("toggle") and bk.get("under") and "Bookmark" in (bk.get("off") or "") and bk.get("added") and bk.get("rows") == 1 and bk.get("count") == "1"
              and bk.get("name") and bk.get("sub") and bk.get("pic") == "30x30" and bk.get("above") and "Bookmarked" in (bk.get("on") or ""),
              "the address book: a place bookmarked with the toggle under its name in its panel is listed above the key, as wide, with its picture and a line about it (%s)"
              % {k: bk.get(k) for k in ("name", "sub", "pic", "above", "on")})
        check(bk.get("opened") and bk.get("removed") and bk.get("empty"),
              "... a click on it opens its panel as a click on the map does; the toggle takes it out again (%s)" % {k: bk.get(k) for k in ("opened", "removed", "empty")})
        ro = mp.get("roadOnly") or {}
        check(len(mp.get("roads") or []) == 5 and all(re.match(r"^[\d.]+ (k?m)$", x) for x in mp.get("roads") or []) and ro.get("towns") and ro.get("others"),
              "the routes: how long each kind of road and the rivers are; a road kind alone leaves the towns drawn (%s, %s)" % (mp.get("roads"), ro))
        cv = mp.get("creative") or {}
        so = cv.get("solo") or {}
        check(cv.get("onMap") == cv.get("want") and cv.get("sites", 0) > 0 and (mp.get("back") or {}).get("onMap") == yr.get("onMap"),
              "creative mode: every town on the map (%d, %d of them hidden peoples'), every site (%d) - and back in survival your map again (%s)"
              % (cv.get("onMap", 0), cv.get("hidden", 0), cv.get("sites", 0), (mp.get("back") or {}).get("onMap")))
        check(so.get("only") == so.get("kind") and so.get("shown") == so.get("want") and so.get("want", 0) > 0,
              "... a double-click shows one kind alone (%s: %s of them)" % (so.get("kind"), so.get("shown")))
        check(mp.get("markerSet") and mp.get("markerGone"), "a right-click over the key sets the marker there, another takes it away")
        check(abs((mp.get("zoom") or 0) - 1.25) < 0.01 and mp.get("closed") and mp.get("opened"), "the zoom button zooms in; the key folds and opens (%s)" % mp)
        wins = res.get("windows") or {}
        want_tabs = {"inventory": 3, "journal": 5, "settings": 7, "inspect": 6}
        badw = {k: v for k, v in wins.items() if v.get("error") or not v.get("open") or not v.get("titleIcon") or (k in want_tabs and v.get("tabs") != want_tabs[k])}
        check(len(wins) == 19 and not badw, "every window opens with its icon, every tab of them opened too (%d windows; %s)" % (len(wins), badw))
        check((wins.get("sign") or {}).get("title") == "Sign", "the sign editor is called Sign (%r)" % (wins.get("sign") or {}).get("title"))
        ic = res.get("icons") or {}
        check(ic.get("n", 0) > 400 and not ic.get("bad"), "every icon in every window is a known one (%d seen; %s)" % (ic.get("n", 0), ic.get("bad")))
        dg = res.get("dialog") or {}
        check(dg.get("shown") and dg.get("icon") and dg.get("buttons") == 2 and dg.get("gone") and dg.get("settingsStill"),
              "a question asked in the game's own style; Escape answers it and closes nothing behind it (%s)" % dg)
        errors = [e for e in res.get("errors", []) if "GL Driver Message" not in e]
        check(not errors, "no errors in the page (%s)" % errors[:5])
        check(not res.get("serverErrors"), "no errors on the server (%s)" % res.get("serverErrors"))
        if shots:
            print("     pictures: %s" % shots)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if not keep:
            shutil.rmtree(data, ignore_errors=True)


def main():
    t0 = time.time()
    node = shutil.which("node")
    if not node:
        print("skipped: Node.js is not installed")
        return 0
    shots = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--shots=")), "")
    node_part(node)
    if "--no-browser" not in sys.argv:
        browser_part(node, "--keep" in sys.argv, shots)
    print("\n%d failure(s)  (%.0f s)" % (len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
