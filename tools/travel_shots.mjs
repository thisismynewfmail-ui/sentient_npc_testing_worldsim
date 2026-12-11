// Screenshots of fast travel: the world map with the travel panel and the explorers away from home moving on it,
// the screen while on the road, and where you arrive.
//
//   node tools/travel_shots.mjs --data <dir> [--seed 1234] [--size 2048] [--port 8791] [--out <dir>] [--fps 8]
//                               [--view 4] [--width 1280] [--height 760]
//
// Starts the server with its own data folder, makes a world (or loads the one there) and - over a plain WebSocket,
// before any browser - visits two towns (admin teleport, so they count as visited) and sends explorers out far away,
// letting the clock run a while so they spread along their routes. Then, in headless Chromium (retried if it crashes,
// as software rendering on a busy machine can), it sends one more expedition out in the world near you, opens the map
// on a visited town's travel panel with an expedition under the mouse, travels there and photographs the journey and
// the arrival. Prints any browser console errors. The data folder is kept for another run.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('playwright');

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, arr) => {
  if (v.startsWith('--')) a.push([v.slice(2), arr[i + 1] && !arr[i + 1].startsWith('--') ? arr[i + 1] : true]);
  return a;
}, []));
const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
const port = +(args.port || 8791);
const data = path.resolve(args.data || path.join(ROOT, '.travel_shots'));
const out = path.resolve(args.out || path.join(data, 'shots'));
const W = +(args.width || 1280), H = +(args.height || 760);
fs.mkdirSync(out, { recursive: true });
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(p, body) {
  const r = await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  return r.json();
}

async function main() {
  const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  srv.stdout.on('data', (d) => { log += d; });
  srv.stderr.on('data', (d) => { log += d; });
  const stop = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
  process.on('exit', stop);
  for (let i = 0; i < 100; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
  const saves = (await api('saves')).saves || [];
  const have = saves.find((s) => s.name === 'Travel');
  if (have) await api('load', { dir: have.dir });
  else await api('new', { name: 'Travel', seed: String(args.seed || 1234), size: +(args.size || 2048), party: true, start: 'town', player_name: 'Wanderer' });
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world job failed: ' + st.job.error + '\n' + log.slice(-3000));
    if (st.job && st.job.done && st.session) break;
    await sleep(500);
  }
  // a light client: few chunks, few frames (software rendering on a busy machine crashes easily)
  await api('settings', { graphics: { max_fps: +(args.fps || 8), view_distance: +(args.view || 4) } });
  const info = await api('worldmap.json');
  // the world made ready over a plain WebSocket, before any browser: the towns visited (going there), explorers sent
  // out (far away; the clock runs fast a while to spread them along their routes)
  const tr = await api('travel');
  const home = info.towns.find((t) => t.id === tr.here) || info.towns[0];
  const others = info.towns.filter((t) => t.id !== home.id && !t.destroyed).sort((a, b) => Math.hypot(a.x - home.x, a.z - home.z) - Math.hypot(b.x - home.x, b.z - home.z));
  const near = others[1] || others[0];
  const far = others[Math.min(others.length - 1, Math.floor(others.length * 0.55))];
  const ws = new WebSocket(`ws://127.0.0.1:${port}/ws`);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  const wsend = (m) => ws.send(JSON.stringify(m));
  wsend({ t: 'join' });
  await sleep(1500);
  wsend({ t: 'admin', op: 'time', hour: 9.5 });
  for (const t of [near, far]) { wsend({ t: 'admin', op: 'tp_town', id: t.id }); await sleep(2500); }
  wsend({ t: 'admin', op: 'tp_town', id: home.id });
  await sleep(3000);
  for (let i = 0; i < 5; i++) { wsend({ t: 'explorers_admin', op: 'launch', near: false }); await sleep(300); }
  wsend({ t: 'admin', op: 'scale', v: 40 });
  await sleep(9000);
  wsend({ t: 'admin', op: 'scale', v: 1 });
  wsend({ t: 'admin', op: 'time', hour: 10.5 });
  await sleep(500);
  ws.close();
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      await shoot({ home, far, attempt });
      break;
    } catch (e) {
      console.log(`attempt ${attempt} failed: ${String(e).split('\n')[0]}`);
      if (attempt === 3) throw e;
      await sleep(5000);
    }
  }
  stop();
  process.exit(0);
}

async function shoot({ home, far, attempt }) {
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  try {
    await shootIn(browser, { home, far, attempt });
  } finally {
    await browser.close().catch(() => {});
  }
}

async function shootIn(browser, { home, far, attempt }) {
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 120000 });
  await page.evaluate(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
  const send = (m) => page.evaluate((mm) => window.__boot.game.link.send(mm), m);
  const tr = await api('travel');
  if (tr.here !== home.id) { await send({ t: 'admin', op: 'tp_town', id: home.id }); await sleep(4000); }    // (a retry after the journey)
  await send({ t: 'explorers_admin', op: 'launch', ahead: 30, state: 'travelling' });
  await sleep(6000);
  // the map: centred between home and the explorers, the far town's travel panel open
  await page.evaluate(() => window.__boot.game.openMap());
  await page.waitForFunction(() => { const w = window.__boot.game.ui.find('map'); return w && w.obj._travelKnown; }, null, { timeout: 60000 });
  console.log('visited:', JSON.stringify((await api('travel')).visited), 'far:', far.id, far.name);
  await sleep(800);
  const away = await api('explorers/away');
  console.log('explorers away:', away.list.map((e) => `${e.leader} (${e.size}) ${e.state} -> ${e.to} @${e.pos}`).join(' | '));
  await page.evaluate(({ far, home, list }) => {
    const m = window.__boot.game.ui.find('map').obj;
    const xs = [home.x, far.x, ...list.map((e) => e.pos[0])], zs = [home.z, far.z, ...list.map((e) => e.pos[1])];
    const x0 = Math.min(...xs), x1 = Math.max(...xs), z0 = Math.min(...zs), z1 = Math.max(...zs);
    const w = m.canvas.clientWidth, hh = m.canvas.clientHeight;
    m.scale = Math.max(0.12, Math.min(1.2, Math.min((w - 420) / Math.max(200, x1 - x0 + 240), (hh - 80) / Math.max(200, z1 - z0 + 240))));
    m.cx = (x0 + x1) / 2 + 150 / m.scale; m.cz = (z0 + z1) / 2;
    m.draw();
    const t = window.__boot.game.mapInfo.towns.find((q) => q.id === far.id);
    m.select(t);
  }, { far, home, list: away.list });
  await page.waitForFunction(() => { const w = window.__boot.game.ui.find('map'); return w && w.obj.plan; }, null, { timeout: 60000 });
  await sleep(1200);
  // the mouse over an expedition, for its tooltip
  const pt = await page.evaluate(() => {
    const m = window.__boot.game.ui.find('map').obj;
    const r = m.canvas.getBoundingClientRect();
    const e = [...m.exps.values()].sort((a, b) => (a.d.active ? 1 : 0) - (b.d.active ? 1 : 0))[0];
    if (!e) return null;
    const [x, z] = m._expPos(e, performance.now());
    return [r.left + r.width / 2 + (x - m.cx) * m.scale, r.top + r.height / 2 + (z - m.cz) * m.scale];
  });
  if (pt) { await page.mouse.move(pt[0], pt[1]); await sleep(900); }
  await page.screenshot({ path: path.join(out, 'map_travel.png'), timeout: 180000 });
  console.log('map_travel.png', await page.evaluate(() => { const m = window.__boot.game.ui.find('map').obj; return JSON.stringify({ ok: m.plan.ok, label: m.plan.label, reason: m.plan.reason, exps: m.exps.size }); }));
  // the journey
  await page.click('#mapwin .tpanel .btn.go');
  await page.waitForFunction(() => window.__boot.game.travel.active, null, { timeout: 90000 });
  await sleep(1500);
  await page.screenshot({ path: path.join(out, 'travel_road.png'), timeout: 180000 });
  await page.waitForFunction(() => window.__boot.game.travel.arrived, null, { timeout: 90000 });
  await sleep(600);
  await page.screenshot({ path: path.join(out, 'travel_arrive.png'), timeout: 180000 });
  await page.waitForFunction(() => !window.__boot.game.travel.active, null, { timeout: 60000 });
  await sleep(3500);
  await page.screenshot({ path: path.join(out, 'arrived.png'), timeout: 180000 });
  console.log('arrived at', await page.evaluate(() => JSON.stringify(window.__boot.game.player.pos.map((v) => Math.round(v * 10) / 10))),
    `(attempt ${attempt})`);
  if (errors.length) console.log('browser errors:\n  ' + errors.slice(0, 20).join('\n  '));
  else console.log('no browser errors');
}

main().catch((e) => { console.error(e); process.exit(1); });
