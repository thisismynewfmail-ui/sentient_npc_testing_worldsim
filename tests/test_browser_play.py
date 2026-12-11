"""Playing in the real browser (headless Chromium driven by Playwright; skipped when Node.js or Playwright is missing):

  * things on the ground: blocks broken with the attack button, items dropped with Q (one) and Shift+Q (the stack),
    then walked over (and sprinted over) - after every step the items the browser draws are exactly the ones the
    server still holds: nothing picked up is left floating, nothing is missing;
  * a pillar: looking straight down, holding jump and the use button, the player builds a pillar of at least eight
    blocks and stands on top of it - the blocks are there on the server, one under the other;
  * and the page logs no errors.

    python tests/test_browser_play.py [--draw] [--keep]

Starts its own server on a free port with a temporary data folder, makes a world, and enters it like a player.
--draw renders the frames (slower with software rendering; drawing changes nothing the test checks) and saves a
picture of the pillar to the data folder; --keep keeps that folder.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


JS = r"""
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
const { chromium } = createRequire(process.cwd() + '/')('playwright');
const [ROOT, DATA, PORT, DRAW] = process.argv.slice(2);
const base = 'http://127.0.0.1:' + PORT;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = async (p, body) => (await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})).json();
const out = { errors: [], steps: [], attempts: {} };
const log = (...a) => console.error(...a);

const srv = spawn('python3', ['main.py', '--no-browser', '--port', PORT, '--data', DATA], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
let srvLog = '';
srv.stdout.on('data', (d) => { srvLog += d; });
srv.stderr.on('data', (d) => { srvLog += d; });
const stopAll = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
process.on('exit', stopAll);
let browser = null;
try {
  for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
  await api('new', { name: 'Play', seed: '1234', size: 2048, party: false, start: 'town', player_name: 'Tester' });
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world: ' + st.job.error);
    if (st.job && st.job.done && st.session) break;
    await sleep(500);
  }
  // a light page: few frames, a short view, no clouds, shadows or particles (software rendering on a shared machine)
  await api('settings', { graphics: { max_fps: 20, view_distance: 2, clouds: false, shadows: false, sun_shadows: false, cloud_shadows: false,
    glow: false, ambient_particles: false, weather_particles: false, ground_fx: false, npc_detail: 'low' } });
  // low ground away from the towns with open sky (no people to paint, nothing overhead, earth that breaks quickly)
  const info = await api('worldmap.json');
  let spot = null;
  for (let r = 150; r < 900 && !spot; r += 40) for (let a = 0; a < 16 && !spot; a++) {
    const x = Math.round(info.spawn[0] + Math.cos(a * 0.39) * r), z = Math.round(info.spawn[2] + Math.sin(a * 0.39) * r);
    if (x < 40 || z < 40 || x > info.size - 40 || z > info.size - 40) continue;
    if (info.towns.some((t) => Math.hypot(t.x - x, t.z - z) < t.r + 120)) continue;
    const col = await api('debug/column?x=' + x + '&z=' + z);
    if (col.h === undefined || col.water || col.h < 52 || col.h > 80) continue;
    spot = [x + 0.5, col.h + 1.5, z + 0.5];
  }
  if (!spot) throw new Error('no open spot found');
  out.spot = spot;
  // each part in a page of its own, opened again once if it is killed for memory (other browsers share the machine)
  for (const [name, fn, at] of [['items', items, spot], ['pillar', pillar, [spot[0] + 9, spot[1], spot[2] + 9]]]) {
    for (let attempt = 1; attempt <= 2; attempt++) {
      out.attempts[name] = attempt;
      try { const page = await open(at); await fn(page); delete out['fatal_' + name]; break; } catch (e) {
        out['fatal_' + name] = String(e.stack || e);
        log(name, 'attempt', attempt, String(e).slice(0, 300));
        if (!/crash|closed/i.test(String(e))) break;
      } finally { if (browser) await browser.close().catch(() => null); browser = null; }
    }
  }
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

// a fresh page in the game, the player standing at `at` (moved there with /tp), the ground around loaded
async function open(at) {
  browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--disable-accelerated-2d-canvas'] });
  const page = await browser.newPage({ viewport: { width: 480, height: 270 } });
  // headless Chromium has no sound card: the game's Web Audio would swell the page by gigabytes in a minute; and with
  // nothing drawn, the chunk meshers in their workers are work for nothing (the game plays on the block data)
  await page.addInitScript((draw) => {
    window.AudioContext = undefined; window.webkitAudioContext = undefined;
    Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 2 });
    if (!draw) window.Worker = class { postMessage() {} terminate() {} };
  }, DRAW === '1');
  page.on('console', (m) => { if (m.type() === 'error') out.errors.push(m.text()); });
  page.on('pageerror', (e) => out.errors.push('pageerror: ' + String(e)));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 180000 });
  await page.evaluate(() => { window.__boot.startGame(); });
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
  if (DRAW !== '1') await page.evaluate(() => { const g = window.__boot.game; g.renderer.render = () => {}; g.player.renderViewmodel = () => {}; });
  // over the spot, flying (no fall), until its chunks are in; then onto the real surface there - the world map's height
  // is the land before rivers, boulders and the rest are carved in, so it can be inside a hill
  await page.evaluate((s) => { const g = window.__boot.game; g.player.fly = true; g.link.send({ t: 'chat', text: '/tp ' + s[0] + ' 120 ' + s[2] }); }, at);
  await page.waitForFunction((s) => Math.hypot(window.__boot.game.player.pos[0] - s[0], window.__boot.game.player.pos[2] - s[2]) < 2, at, { timeout: 60000 });
  await page.waitForFunction(() => {
    const g = window.__boot.game, w = g.world, [cx, cz] = [Math.floor(g.player.pos[0]) >> 4, Math.floor(g.player.pos[2]) >> 4];
    for (let dx = -1; dx <= 1; dx++) for (let dz = -1; dz <= 1; dz++) { const c = w.chunk(cx + dx, cz + dz); if (!c || !c.ids) return false; }
    return true;
  }, null, { timeout: 240000, polling: 500 });
  const ground = await page.evaluate(() => {
    // the nearest column whose top is earth, sand or rock (not a tree or water), with level ground round it
    const g = window.__boot.game, w = g.world, p = g.player, B = g.reg.blocks;
    const top = (x, z) => { for (let y = 126; y > 1; y--) { const id = w.get(x, y, z); if (id > 0) return [y, id]; } return [0, 0]; };
    const x0 = Math.floor(p.pos[0]), z0 = Math.floor(p.pos[2]);
    for (let r = 0; r <= 8; r++) for (let dx = -r; dx <= r; dx++) for (let dz = -r; dz <= r; dz++) {
      if (Math.max(Math.abs(dx), Math.abs(dz)) !== r) continue;
      const [y, id] = top(x0 + dx, z0 + dz);
      const b = B[id];
      if (!b || !b.solid || /leaves|log|water|lava|ice/.test(b.name)) continue;
      let flat = true;
      for (const [ex, ez] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) if (Math.abs(top(x0 + dx + ex, z0 + dz + ez)[0] - y) > 1) flat = false;
      if (flat) return [x0 + dx + 0.5, y + 1.02, z0 + dz + 0.5];
    }
    return null;
  });
  if (!ground) throw new Error('no ground to stand on near ' + at);
  await page.evaluate((s) => { const g = window.__boot.game; g.link.send({ t: 'chat', text: '/tp ' + s.join(' ') }); }, ground);
  await page.waitForFunction((s) => Math.abs(window.__boot.game.player.pos[1] - s[1]) < 0.5, ground, { timeout: 60000 });
  await page.evaluate(() => { window.__boot.game.player.fly = false; });
  await page.waitForFunction(() => window.__boot.game.player.onGround, null, { timeout: 60000, polling: 300 });
  await page.evaluate(() => {
    const g = window.__boot.game;
    window.__t = {
      down(c) { g.input.down.add(c); g.input.pressed.add(c); },
      up(c) { g.input.down.delete(c); g.input.released.add(c); },
      // what the browser draws: the items in the entity map - and every object in the entities' group must belong to
      // an entity in the map (anything else would be drawn with nothing behind it)
      drawn() {
        const E = g.entities, ids = [], objs = new Set();
        for (const e of E.map.values()) { objs.add(e.obj); if (e.last && e.last.type === 'item') ids.push(e.id); }
        return { ids: ids.sort(), stray: E.group.children.filter((o) => !objs.has(o)).length };
      },
    };
  });
  return page;
}

async function serverItems() { return (await api('debug/probe')).items.map((i) => i.id).sort(); }

// after every step: what is drawn is what the server holds. A page that is behind (a busy machine) shows the world as
// it was a moment ago - so wait for it to catch up (up to 45 s); anything still drawn after that is a ghost
async function compare(page, label) {
  let d, s, same = false;
  const t0 = Date.now();
  while (!same && Date.now() - t0 < 45000) {
    d = await page.evaluate(() => window.__t.drawn());
    s = await serverItems();
    same = JSON.stringify(d.ids) === JSON.stringify(s) && d.stray === 0;
    if (!same) await sleep(300);
  }
  const ghosts = d.ids.filter((i) => !s.includes(i)), missing = s.filter((i) => !d.ids.includes(i));
  out.steps.push({ label, drawn: d.ids.length, server: s.length, ghosts, missing, same, stray: d.stray, wait: Math.round((Date.now() - t0) / 100) / 10 });
  log(label, JSON.stringify(out.steps[out.steps.length - 1]));
}

// ---- things on the ground: break blocks, drop things, walk and sprint over them
async function items(page) {
  out.steps = [];
  await page.evaluate(() => { const g = window.__boot.game; const i = g.inv.slots.findIndex((s) => s && /pickaxe$/.test(s.k)); if (i >= 0 && i < 9) g.selectHotbar(i); });
  let broken = 0;
  for (const [dx, dy, dz] of [[2, -1, 0], [-2, -1, 0], [0, -1, 2], [0, -1, -2], [2, -1, 2]]) {
    const cell = await page.evaluate(([dx, dy, dz]) => {
      const g = window.__boot.game, p = g.player;
      const bx = Math.floor(p.pos[0]) + dx, by = Math.floor(p.pos[1]) + dy, bz = Math.floor(p.pos[2]) + dz;
      if (!(g.world.get(bx, by, bz) > 0)) return null;
      const vx = bx + 0.5 - p.pos[0], vy = by + 0.5 - (p.pos[1] + p.eye), vz = bz + 0.5 - p.pos[2];
      p.yaw = Math.atan2(-vx, -vz); p.pitch = Math.atan2(vy, Math.hypot(vx, vz));
      return [bx, by, bz];
    }, [dx, dy, dz]);
    if (!cell) continue;
    await page.evaluate(() => window.__t.down('Mouse0'));
    const t0 = Date.now();
    while (Date.now() - t0 < 40000) {
      await sleep(200);
      if (await page.evaluate((c) => window.__boot.game.world.get(c[0], c[1], c[2]) === 0, cell)) { broken++; break; }
    }
    await page.evaluate(() => window.__t.up('Mouse0'));
  }
  out.broken = broken;
  await sleep(1500);
  await compare(page, 'blocks broken');
  // Q drops one, Shift+Q the whole stack
  for (const [slot, stack] of [[0, false], [2, true], [1, false]]) {
    await page.evaluate(([slot]) => { const g = window.__boot.game; g.selectHotbar(slot); g.player.pitch = 0; g.player.yaw += 1.6; }, [slot]);
    if (stack) await page.keyboard.down('ShiftLeft');
    await page.keyboard.press('KeyQ');
    if (stack) await page.keyboard.up('ShiftLeft');
    await sleep(700);
  }
  await sleep(1500);
  await compare(page, 'items dropped');
  out.droppedOnServer = (await serverItems()).length;
  // walk (and sprint) onto each thing lying near, one after another
  for (let k = 0; k < 12; k++) {
    const target = await page.evaluate(() => {
      const g = window.__boot.game, p = g.player;
      let best = null;
      for (const e of g.entities.map.values()) if (e.last && e.last.type === 'item' && e.pos) { const d = Math.hypot(e.pos[0] - p.pos[0], e.pos[2] - p.pos[2]); if (d < 12 && (!best || d < best[0])) best = [d, e.id]; }
      return best && best[1];
    });
    if (!target) break;
    if (k % 2) await page.keyboard.down('ShiftLeft');
    await page.keyboard.down('KeyW');
    const t0 = Date.now();
    while (Date.now() - t0 < 12000) {
      const left = await page.evaluate((id) => {
        const g = window.__boot.game, p = g.player, e = g.entities.map.get(id);
        if (!e || !e.pos) return false;
        p.yaw = Math.atan2(-(e.pos[0] - p.pos[0]), -(e.pos[2] - p.pos[2]));      // keep heading for it
        return true;
      }, target);
      if (!left) break;
      await sleep(150);
    }
    await page.keyboard.up('KeyW');
    if (k % 2) await page.keyboard.up('ShiftLeft');
    await compare(page, 'walked onto ' + target);
  }
  out.leftOnServer = (await serverItems()).length;
}

// ---- the pillar: look straight down, hold jump and use
async function pillar(page) {
  await page.evaluate(() => window.__boot.game.link.send({ t: 'chat', text: '/give b:cobblestone 64' }));
  await page.waitForFunction(() => window.__boot.game.inv.slots.some((s) => s && s.k === 'b:cobblestone' && s.n >= 20), null, { timeout: 30000 });
  await page.evaluate(() => {
    const g = window.__boot.game, i = g.inv.slots.findIndex((s) => s && s.k === 'b:cobblestone' && s.n >= 20);
    if (i > 8) g.link.send({ t: 'inv', op: 'move', a: i, b: 4 });
  });
  await page.waitForFunction(() => { const g = window.__boot.game; const s = g.inv.slots.slice(0, 9).findIndex((x) => x && x.k === 'b:cobblestone' && x.n >= 20); if (s >= 0) g.selectHotbar(s); return s >= 0; }, null, { timeout: 30000 });
  // stand where the sky is open (a tree's canopy over your head stops the jump), on solid ground
  const open = await page.evaluate(() => {
    const g = window.__boot.game, w = g.world, p = g.player, solid = (id) => id > 0 && g.reg.blocks[id].solid;
    const x0 = Math.floor(p.pos[0]), y0 = Math.floor(p.pos[1] + 0.01), z0 = Math.floor(p.pos[2]);
    for (let r = 0; r <= 6; r++) for (let dx = -r; dx <= r; dx++) for (let dz = -r; dz <= r; dz++) {
      if (Math.max(Math.abs(dx), Math.abs(dz)) !== r) continue;
      for (const dy of [0, 1, -1, 2, -2]) {
        const x = x0 + dx, y = y0 + dy, z = z0 + dz;
        if (!solid(w.get(x, y - 1, z))) continue;
        let clear = true;
        for (let k = 0; k < 13 && clear; k++) if (w.get(x, y + k, z) !== 0) clear = false;
        if (!clear) continue;
        p.setPos([x + 0.5, y, z + 0.5]);
        return [x, y, z];
      }
    }
    return null;
  });
  out.pillarCell = open;
  await sleep(1000);
  await page.waitForFunction(() => window.__boot.game.player.onGround, null, { timeout: 30000 });
  const base0 = await page.evaluate(() => { const p = window.__boot.game.player; p.pitch = -1.55; return p.pos.slice(); });
  out.pillarBase = base0;
  await page.keyboard.down('Space');
  await page.keyboard.down('KeyF');
  const tp = Date.now();
  while (Date.now() - tp < 240000) {
    await sleep(500);
    if (await page.evaluate((y0) => window.__boot.game.player.pos[1] >= y0 + 8.4, base0[1])) break;
  }
  await page.keyboard.up('KeyF');
  await page.keyboard.up('Space');
  await page.waitForFunction(() => window.__boot.game.player.onGround, null, { timeout: 30000 }).catch(() => null);
  await sleep(1500);
  out.pillarSeconds = (Date.now() - tp) / 1000;
  out.pillarTop = await page.evaluate(() => window.__boot.game.player.pos.slice());
  const bx = Math.floor(base0[0]), bz = Math.floor(base0[2]), by = Math.floor(base0[1] + 0.01);
  const cells = []; for (let k = 0; k < 14; k++) cells.push([bx, by + k, bz].join(','));
  const pr = await api('debug/probe?cells=' + cells.join(';'));
  out.column = pr.blocks.map((b) => b[3]);
  out.serverPlayer = pr.player;
  out.cobble = (await api('registry')).blocks.find((b) => b.name === 'cobblestone').id;
  if (DRAW === '1') {
    await page.evaluate(() => { const p = window.__boot.game.player; p.pitch = -0.6; p.yaw += 0.8; });
    await sleep(3000);
    await page.screenshot({ path: DATA + '/pillar.png', timeout: 240000 }).catch((e) => log('shot', e.message));
  }
  out.fps = await page.evaluate(() => Math.round(window.__boot.game.fps || 0));
}
"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    node = shutil.which("node")
    if not node:
        print("skipped: Node.js is not installed")
        return 0
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, text=True, cwd=ROOT)
    if probe.returncode != 0:
        print("skipped: Playwright is not installed for Node")
        return 0
    draw, keep = "--draw" in sys.argv, "--keep" in sys.argv
    data = tempfile.mkdtemp(prefix="browser_play_")
    tmp = tempfile.mkdtemp(prefix="browser_play_js_")
    t0 = time.time()
    try:
        with open(os.path.join(tmp, "play.mjs"), "w", encoding="utf-8") as f:
            f.write(JS)
        r = subprocess.run([node, os.path.join(tmp, "play.mjs"), ROOT, data, str(free_port()), "1" if draw else "0"],
                           capture_output=True, text=True, timeout=1500, cwd=ROOT)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser ran (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return 1
        for key in ("fatal", "fatal_items", "fatal_pillar"):
            if res.get(key):
                check(False, "the browser ran (%s: %s)" % (key, res[key][:800]))
        retried = {k: v for k, v in (res.get("attempts") or {}).items() if v > 1}
        if retried:
            print("     (opened again after the page was killed: %s)" % retried)
        steps = res.get("steps", [])
        check(res.get("broken", 0) >= 3, "blocks broken with the attack button (%d)" % res.get("broken", 0))
        check(res.get("droppedOnServer", 0) >= 3, "things lying on the ground after breaking and dropping (%d on the server)" % res.get("droppedOnServer", 0))
        bad = [st for st in steps if not st["same"]]
        slow = max([st.get("wait", 0) for st in steps] or [0])
        check(steps and not bad, "after every step the browser draws exactly what the server holds - no ghosts, nothing missing "
              "(%d steps, the page at most %.1f s behind%s)" % (len(steps), slow, "; " + json.dumps(bad[:3]) if bad else ""))
        picked = res.get("droppedOnServer", 0) - res.get("leftOnServer", 0)
        check(picked >= 3, "walking over them picked them up (%d of %d)" % (picked, res.get("droppedOnServer", 0)))
        col = res.get("column") or []
        cob = res.get("cobble")
        run = 0
        while run < len(col) and col[run] == cob:
            run += 1
        base, top = res.get("pillarBase"), res.get("pillarTop")
        # (the first block goes into the cell the feet were in - into a snow layer or tall grass there, replacing it)
        cell0 = int(base[1] + 0.01) if base else 0
        on_top = (top[1] - cell0) if base and top else 0
        check(run >= 8, "holding jump and use while looking down built a pillar of %d blocks on the server (in %.0f s)" % (run, res.get("pillarSeconds", 0)))
        check(abs(on_top - run) < 0.05,
              "and the player stands on top of it: feet %.2f above the pillar's foot (server sees %s)"
              % (on_top, [round(v, 2) for v in res.get("serverPlayer") or []]))
        errors = [e for e in res.get("errors", []) if "GL Driver Message" not in e]
        check(not errors, "no errors in the page (%s)" % errors[:5])
        check(not res.get("serverErrors"), "no errors on the server (%s)" % res.get("serverErrors"))
        if draw:
            print("     picture: %s" % os.path.join(data, "pillar.png"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if not keep and not draw:
            shutil.rmtree(data, ignore_errors=True)
    print("\n%d failure(s)  (%.0f s)" % (len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
