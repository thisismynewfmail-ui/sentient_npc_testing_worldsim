// Name tags and speech bubbles in a live game, in the browser (Playwright + Chromium):
//
//   node tests/labels_browser.mjs [--port 8824] [--data <dir>] [--keep] [--shots <dir>]      (5-10 minutes)
//
// Starts the server on its own port with its own data folder, makes two small worlds (or reuses them with --data),
// enters the first by a double click on Continue (one game must start, not two) and checks, in real play:
//   * a person dragged behind a stone wall built through the server (real blocks) and made to speak shows no speech
//     bubble and no name tag; behind a glass wall both show; with the wall dug away (in the open) both show;
//   * animals and other creatures (a deer, a wolf, a rad hound, a skeleton) carry no name tag;
//   * after walking far away nothing seen before stays in the client's list (the skeleton, whose model used to fail
//     to free itself, included: everything after it stayed - ghost items, frozen people and their tags);
//   * Save & quit to the menu leaves no tag or bubble on the screen, and in the other world loaded from the menu every
//     tag and bubble on the screen belongs to someone there and people's looks are their own (the server's);
//   * the server loading another world under a running game (another tab) forgets the old world's people and looks;
//   * no browser console errors.
// Prints ok / FAIL lines and exits 1 on a failure. --shots saves pictures of the three walls. Uses the full Chromium
// (new headless) when it is installed: the headless shell swells to gigabytes on a busy machine and is killed.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('playwright');
const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, arr) => {
  if (v.startsWith('--')) a.push([v.slice(2), arr[i + 1] && !arr[i + 1].startsWith('--') ? arr[i + 1] : true]);
  return a;
}, []));
const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
const port = +(args.port || 8824);
const data = path.resolve(args.data || fs.mkdtempSync(path.join(os.tmpdir(), 'labels-')));
const shots = args.shots ? path.resolve(args.shots) : null;
if (shots) fs.mkdirSync(shots, { recursive: true });
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const FAILS = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) FAILS.push(what); };
const t0 = Date.now();
const note = (s) => console.log(`     [${((Date.now() - t0) / 1000).toFixed(0)}s] ${s}`);

async function api(p, body) {
  const r = await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  return r.json();
}
async function waitWorld() {
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world job failed: ' + st.job.error);
    if (st.job && st.job.done && st.session) return st;
    await sleep(500);
  }
}
async function ensureWorld(name, seed) {
  const saves = (await api('saves')).saves || [];
  const have = saves.find((s) => s.name === name);
  if (have) { await api('load', { dir: have.dir }); await waitWorld(); return have.dir; }
  const r = await api('new', { name, seed: String(seed), size: 2048, party: false, start: 'town', player_name: 'Tester' });
  await waitWorld();
  return r.dir;
}

async function main() {
  const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  srv.stdout.on('data', (d) => { log += d; });
  srv.stderr.on('data', (d) => { log += d; });
  const stopSrv = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
  process.on('exit', stopSrv);
  for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
  const dirB = await ensureWorld('Labels B', 2222);
  note('world B ready');
  const dirA = await ensureWorld('Labels A', 1111);
  note('world A ready (running)');
  // a light client: a low frame cap, a short view, no clouds or particles (none of which the labels depend on)
  await api('settings', { graphics: { max_fps: 8, view_distance: 3, clouds: false, cloud_shadows: false, weather_particles: false, ambient_particles: false, glow: false } });

  let browser;
  const launchArgs = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--disable-accelerated-2d-canvas'];
  try { browser = await chromium.launch({ channel: 'chromium', args: launchArgs }); } catch (e) { browser = await chromium.launch({ args: launchArgs }); }
  const page = await browser.newPage({ viewport: { width: 960, height: 540 } });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e.stack || e)));
  // (a chunk asked for while a world is being saved, unloaded or loaded is answered 404 - there is no world just then -
  // and the browser asks for /favicon.ico; neither is an error of the game's)
  page.on('response', (r) => { if (r.status() >= 400 && !r.url().endsWith('/favicon.ico') && !(r.status() === 404 && r.url().includes('/chunk?'))) errors.push('HTTP ' + r.status() + ' ' + r.url()); });
  const G = (fn, arg) => page.evaluate(fn, arg);
  const send = (m) => G((m) => window.__boot.game.link.send(m), m);
  try {
    await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
    await page.goto(base + '/');
    await page.waitForFunction(() => window.__boot && window.__boot.menu && document.querySelector('#menu button'), null, { timeout: 180000 });
    // ---- into the world: a double click on Continue starts one game, not two
    await page.locator('button', { hasText: 'Continue' }).dblclick();
    await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
    await sleep(3000);
    const layers = await G(() => ({ huds: document.querySelectorAll('#hud').length, labels: document.querySelectorAll('#labels').length }));
    check(layers.huds === 1 && layers.labels === 1, 'a double click on Continue starts one game (HUDs ' + layers.huds + ', label layers ' + layers.labels + ')');
    await send({ t: 'creative', on: true });
    await send({ t: 'admin', op: 'time', hour: 12, forward: false });
    await page.waitForFunction(() => [...window.__boot.game.entities.map.values()].filter((e) => e.model && e.last.type === 'npc').length >= 2, null, { timeout: 180000, polling: 1000 });

    // ---- a flat strip near the town's centre: 15 x 3 of solid ground with open air above it
    const spot = await G(() => {
      const g = window.__boot.game, w = g.world, B = g.reg.blocks;
      const p = g.player.pos.map(Math.floor);
      const solid = (id) => id > 0 && B[id].solid && (B[id].shape === 'cube' || B[id].shape === 'station');
      const open = (id) => id === 0 || (id > 0 && B[id].replaceable && !B[id].solid && B[id].shape !== 'liquid');
      const groundAt = (x, z) => { for (let y = p[1] + 6; y > p[1] - 8; y--) { const id = w.get(x, y, z); if (id < 0) return null; if (solid(id)) return y; if (!open(id)) return null; } return null; };
      for (let r = 0; r <= 48; r++) for (let dx = -r; dx <= r; dx++) for (let dz = -r; dz <= r; dz++) {
        if (Math.max(Math.abs(dx), Math.abs(dz)) !== r) continue;
        const cx = p[0] + dx, cz = p[2] + dz, gy = groundAt(cx, cz);
        if (gy === null) continue;
        let ok = true;
        for (let x = cx - 7; x <= cx + 7 && ok; x++) for (let z = cz - 1; z <= cz + 1 && ok; z++) {
          if (!solid(w.get(x, gy, z))) ok = false;
          for (let y = gy + 1; y <= gy + 4 && ok; y++) if (!open(w.get(x, y, z))) ok = false;
        }
        if (ok) return { cx, cz, gy };
      }
      return null;
    });
    check(!!spot, 'found a flat open strip to build on ' + JSON.stringify(spot));
    if (!spot) throw new Error('no flat spot');
    const { cx, cz, gy } = spot;
    const stand = [cx + 0.5, gy + 1, cz + 0.5];
    const look = (yaw) => G(({ p, yaw }) => { const g = window.__boot.game; g.player.noclip = true; g.player.fly = true; g.player.setPos(p); g.player.yaw = yaw; g.player.pitch = 0; }, { p: stand, yaw });
    await look(-Math.PI / 2);
    await send({ t: 'admin', op: 'tp', pos: stand });
    await sleep(1500);
    // ---- real blocks through the server: a stone wall three blocks east, a glass wall three blocks west
    const place = async (block, cells) => {
      const k = 'b:' + block;                             // (block items are "b:<block>")
      await send({ t: 'creative_give', k, n: 64 });
      await page.waitForFunction((k) => window.__boot.game.inv.slots.some((s) => s && s.k === k), k, { timeout: 30000, polling: 200 });
      const slot = await G((k) => window.__boot.game.inv.slots.findIndex((s) => s && s.k === k), k);
      if (slot !== 0) await send({ t: 'inv', op: 'move', a: slot, b: 0 });
      await send({ t: 'hotbar', i: 0 });
      await page.waitForFunction((k) => { const s = window.__boot.game.inv.slots[0]; return s && s.k === k; }, k, { timeout: 30000, polling: 200 });
      // (a block is not placed where someone stands: try the missing ones again while people walk on)
      for (let tries = 0; tries < 25; tries++) {
        const missing = await G(({ cells, block }) => { const g = window.__boot.game; const id = g.reg.blocks.findIndex((b) => b.name === block); return cells.filter(([x, y, z]) => g.world.get(x, y, z) !== id); }, { cells, block });
        if (!missing.length) return;
        for (const [x, y, z] of missing) await send({ t: 'place', x, y, z, face: 1, hit: [x + 0.5, y, z + 0.5] });
        await sleep(1200);
      }
      throw new Error('could not place every ' + block + ' block');
    };
    const wallCells = (x) => { const c = []; for (let z = cz - 1; z <= cz + 1; z++) for (let y = gy + 1; y <= gy + 3; y++) c.push([x, y, z]); return c; };
    await place('stone', wallCells(cx + 3));
    await place('glass', wallCells(cx - 3));
    note('built a stone wall at x ' + (cx + 3) + ' and a glass wall at x ' + (cx - 3));

    // ---- someone to talk: the nearest person on their feet, dragged to a spot and let go (they speak up)
    const who = await G(() => {
      const ps = [...window.__boot.game.entities.map.values()].filter((e) => e.model && e.last.type === 'npc' && !e.last.dead && !e.last.sleep && !e.last.uncon && !e.last.sit);
      ps.sort((a, b) => a.dist - b.dist);
      return ps.length ? ps[0].id : null;
    });
    check(!!who, 'someone to talk to (' + who + ')');
    const speakAt = async (pos, yaw, label) => {
      await look(yaw);
      for (let i = 0; i < 6; i++) { await send({ t: 'npc_drag', id: who, pos }); await sleep(300); }
      await G((id) => window.__boot.game.entities.speech.delete(id), who);
      await send({ t: 'npc_drag', id: who, pos, release: true });
      await page.waitForFunction((id) => window.__boot.game.entities.speech.has(id), who, { timeout: 15000, polling: 100 });
      await sleep(900);                                   // a look or two along the line of sight, and the fade
      const r = await G((id) => {
        const g = window.__boot.game, e = g.entities.map.get(id);
        const shown = (el) => !!(el && el.isConnected && el.style.display !== 'none' && +el.style.opacity > 0.5);
        const v = e && e.pos ? new (e.obj.position.constructor)(e.pos[0], e.pos[1] + 2, e.pos[2]).project(g.camera) : null;
        return { inView: !!(v && v.z < 1 && Math.abs(v.x) < 1 && Math.abs(v.y) < 1), dist: e && e.dist, bubble: shown(e && e.bubble), tag: shown(e && e.label),
          text: g.entities.speech.get(id) && g.entities.speech.get(id).text, pos: e && e.pos && e.pos.map((x) => +x.toFixed(1)) };
      }, who);
      if (shots) {
        await G(() => { document.getElementById('ui').style.visibility = 'visible'; });
        await page.screenshot({ path: path.join(shots, label + '.png') });
      }
      return r;
    };
    const east = [cx + 6.5, gy + 1.02, cz + 0.5], west = [cx - 5.5, gy + 1.02, cz + 0.5];
    let r = await speakAt(east, -Math.PI / 2, 'behind_stone');
    check(r.inView && r.dist > 4 && !r.bubble && !r.tag, 'behind a stone wall: no speech bubble, no name tag ' + JSON.stringify(r));
    r = await speakAt(west, Math.PI / 2, 'behind_glass');
    check(r.inView && r.bubble && r.tag, 'behind a glass wall: the speech bubble and the name tag show ' + JSON.stringify(r));
    for (const c of wallCells(cx + 3)) await send({ t: 'dig', x: c[0], y: c[1], z: c[2] });
    await page.waitForFunction((cells) => cells.every(([x, y, z]) => window.__boot.game.world.get(x, y, z) === 0), wallCells(cx + 3), { timeout: 30000, polling: 250 });
    r = await speakAt(east, -Math.PI / 2, 'in_the_open');
    check(r.inView && r.bubble && r.tag, 'in the open (the stone wall dug away): the speech bubble and the name tag show ' + JSON.stringify(r));

    // ---- animals and other creatures carry no name tag (watched for a while: they wander, flee and attack)
    const kinds = ['cow', 'pig', 'deer', 'wolf', 'rad_hound', 'skeleton'];
    await G(({ p }) => { const g = window.__boot.game; g.player.setPos(p); g.player.yaw = -Math.PI / 2; g.player.pitch = -0.35; }, { p: stand });
    for (const sp of kinds) { await send({ t: 'admin', op: 'spawn', sp }); await sleep(200); }
    await page.waitForFunction((kinds) => kinds.every((sp) => [...window.__boot.game.entities.map.values()].some((e) => e.last.sp === sp && e.model)), kinds, { timeout: 60000, polling: 500 });
    const cr = { seen: [], tagged: [], speciesTags: [] };
    for (let i = 0; i < 40; i++) {
      const s = await G(() => {
        const g = window.__boot.game, list = [...g.entities.map.values()].filter((e) => e.last.type === 'creature' && e.pos);
        const inView = (e) => { const v = new (e.obj.position.constructor)(e.pos[0], e.pos[1] + 1, e.pos[2]).project(g.camera); return v.z < 1 && Math.abs(v.x) < 1 && Math.abs(v.y) < 1; };
        const species = new Set(list.map((e) => e.last.sp.replace(/_/g, ' ')));
        const texts = [...document.querySelectorAll('.nametag')].filter((el) => el.style.display !== 'none').map((el) => el.textContent);
        return { inRange: list.filter((e) => e.dist < 14 && inView(e)).map((e) => e.last.sp), tagged: list.filter((e) => e.label && e.label.style.display !== 'none').map((e) => e.last.sp),
          speciesTags: texts.filter((t) => [...species].some((sp) => t.startsWith(sp))) };
      });
      for (const k of s.inRange) if (!cr.seen.includes(k)) cr.seen.push(k);
      cr.tagged.push(...s.tagged); cr.speciesTags.push(...s.speciesTags);
      if (cr.seen.length >= 4 && i >= 12) break;
      await sleep(250);
    }
    check(cr.seen.length >= 2 && !cr.tagged.length && !cr.speciesTags.length, 'no name tag over animals and creatures, watched in view within tag range (' + JSON.stringify(cr) + ')');

    // ---- far away: nothing seen before stays in the client's list (the skeleton included)
    const before = await G(() => [...window.__boot.game.entities.map.keys()]);
    const far = [stand[0] + 320, gy + 40, stand[2] + 320];
    await G((p) => window.__boot.game.player.setPos(p), far);
    await send({ t: 'admin', op: 'tp', pos: far });
    await sleep(6000);
    const left = await G((before) => { const m = window.__boot.game.entities.map; return before.filter((id) => m.has(id)).map((id) => id + ':' + (m.get(id).last.sp || m.get(id).last.type)); }, before);
    check(left.length === 0, 'far away, nothing seen before stays behind (' + before.length + ' were in view; left: ' + JSON.stringify(left) + ')');
    await G((p) => window.__boot.game.player.setPos(p), stand);
    await send({ t: 'admin', op: 'tp', pos: stand });
    await page.waitForFunction(() => [...window.__boot.game.entities.map.values()].filter((e) => e.model && e.last.type === 'npc').length >= 2, null, { timeout: 60000, polling: 500 });
    await G((id) => { window.__boot.game.entities.say(id, 'Remember me?'); }, who);
    await sleep(800);

    // ---- Save & quit to the menu: nothing stays on the screen
    const namesA = await G(() => [...window.__boot.game.entities.map.values()].filter((e) => e.last.type === 'npc').map((e) => e.last.name));
    await G(() => window.__boot.game.quitToMenu());
    await page.waitForFunction(() => !window.__boot.game && document.getElementById('menu'), null, { timeout: 120000, polling: 500 });
    await sleep(1500);
    const onMenu = await G(() => [...document.querySelectorAll('.nametag, .bubble')].filter((el) => el.isConnected && el.style.display !== 'none').map((el) => el.textContent));
    check(onMenu.length === 0, 'on the menu after Save & quit: no tag or bubble on the screen (' + JSON.stringify(onMenu) + ')');

    // ---- the other world, loaded from the menu: every tag and bubble belongs to someone there; looks are their own
    await G((dir) => window.__boot.menu.load(dir), dirB);
    await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 240000, polling: 1000 });
    await send({ t: 'creative', on: true });
    await page.waitForFunction(() => [...window.__boot.game.entities.map.values()].filter((e) => e.model && e.last.type === 'npc').length >= 2, null, { timeout: 180000, polling: 1000 });
    await sleep(3000);
    const owned = async () => G(() => {
      const g = window.__boot.game, mine = new Set();
      for (const e of g.entities.map.values()) { if (e.label) mine.add(e.label); if (e.bubble) mine.add(e.bubble); }
      const all = [...document.querySelectorAll('.nametag, .bubble')];
      return { all: all.length, stray: all.filter((el) => !mine.has(el)).map((el) => el.textContent), layers: document.querySelectorAll('#labels').length };
    });
    let o = await owned();
    check(o.stray.length === 0 && o.layers === 1, 'in world B: every tag and bubble belongs to someone in it (' + o.all + ' elements, strays ' + JSON.stringify(o.stray) + ', label layers ' + o.layers + ')');
    const looks = async () => {
      const apps = await G(() => { const E = window.__boot.game.entities; return [...E.map.values()].filter((e) => e.last.type === 'npc' && E.apps.has(e.id)).slice(0, 8).map((e) => [e.id, E.apps.get(e.id)]); });
      let same = 0, diff = [];
      for (const [id, app] of apps) {
        const d = await api('npc?id=' + encodeURIComponent(id));
        const sa = d && d.appearance;
        const k = (a) => a && JSON.stringify([a.sex, a.h, a.skin, a.hair, a.eye, a.seed]);
        if (sa && k(sa) === k(app)) same++; else diff.push(id);
      }
      return { n: apps.length, same, diff };
    };
    let lk = await looks();
    check(lk.n >= 2 && lk.same === lk.n, "in world B people's looks are their own, as the server has them (" + JSON.stringify(lk) + ')');

    // ---- the server switches worlds under the running game (another tab loads world A): the old people and looks go
    // (the looks world B's people had here, by id: in world A the same ids are other people)
    const appsB = await G(() => { const E = window.__boot.game.entities; const out = Object.fromEntries([...E.apps].map(([id, a]) => [id, a])); E.apps.set('__probe', {}); return out; });   // (the probe goes once the old world is forgotten)
    await api('load', { dir: dirA });
    await waitWorld();
    // go where some of those ids live in world A (the game in this tab is still where it was in B)
    const towns = (await api('worldmap.json')).towns || [];
    const shared = [];
    for (const id of Object.keys(appsB).slice(0, 40)) {
      const d = await api('npc?id=' + encodeURIComponent(id));
      if (d && !d.error && d.town) shared.push([id, d.town]);
    }
    const byTown = {};
    for (const [, t] of shared) byTown[t] = (byTown[t] || 0) + 1;
    const townName = Object.keys(byTown).sort((a, b) => byTown[b] - byTown[a])[0];
    const townA = towns.find((t) => t.name === townName) || towns[0];
    if (townA) await send({ t: 'admin', op: 'tp_town', id: townA.id });
    const want = shared.filter(([, t]) => t === townName).map(([id]) => id);
    await page.waitForFunction((want) => { const E = window.__boot.game.entities; return !E.apps.has('__probe') && want.some((id) => E.map.has(id) && E.map.get(id).model); },
      want, { timeout: 180000, polling: 1000 });
    await sleep(3000);
    const both = await G((want) => { const E = window.__boot.game.entities; return want.filter((id) => E.map.has(id) && E.apps.has(id)).map((id) => [id, E.apps.get(id)]); }, want);
    const sw = { ids: both.length, worldA: 0, staleFromB: 0, differFromB: 0 };
    const key = (a) => a && JSON.stringify([a.sex, a.h, a.skin, a.hair, a.eye, a.seed]);
    for (const [id, app] of both) {
      const d = await api('npc?id=' + encodeURIComponent(id));
      if (key(d.appearance) === key(app)) sw.worldA++;
      if (key(appsB[id]) === key(app) && key(appsB[id]) !== key(d.appearance)) sw.staleFromB++;
      if (key(appsB[id]) !== key(d.appearance)) sw.differFromB++;
    }
    o = await owned();
    check(sw.ids >= 1 && sw.differFromB >= 1 && sw.worldA === sw.ids && sw.staleFromB === 0 && o.stray.length === 0,
      'world switched under the game: people whose ids were someone else in world B wear their own world-A looks, and no stray labels ('
      + JSON.stringify(sw) + ', strays ' + JSON.stringify(o.stray) + ')');
    await G(() => window.__boot.game.quitToMenu());
    await page.waitForFunction(() => !window.__boot.game && document.getElementById('menu'), null, { timeout: 120000, polling: 500 });
    await sleep(1000);
    const end = await G(() => [...document.querySelectorAll('.nametag, .bubble')].filter((el) => el.isConnected && el.style.display !== 'none').length);
    check(end === 0, 'back on the menu: nothing on the screen (' + end + ')');
    void namesA;
  } catch (e) {
    check(false, 'the scenario ran to the end (' + String(e && e.stack || e).slice(0, 600) + ')');
  } finally {
    check(errors.length === 0, 'no browser console errors' + (errors.length ? ': ' + [...new Set(errors)].slice(0, 6).map((x) => x.split('\n')[0]).join(' | ') : ''));
    await browser.close();
  }
  if (!args.keep) { await api('quit', {}).catch(() => null); await sleep(500); }
  stopSrv();
  if (!args.data && !args.keep) fs.rmSync(data, { recursive: true, force: true });
  console.log(FAILS.length ? FAILS.length + ' FAILED' : 'ALL OK', `in ${((Date.now() - t0) / 1000).toFixed(0)}s`);
  if (FAILS.length && log) console.log('server log (end):\n' + log.slice(-1500));
  process.exit(FAILS.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
