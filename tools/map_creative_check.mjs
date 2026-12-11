// The world map and creative mode in the browser: checks and screenshots.
//
//   node tools/map_creative_check.mjs --data <dir> [--seed 1234] [--size 2048] [--port 8793] [--out <dir>] [--fps 8]
//                                     [--view 4] [--width 1280] [--height 760]
//
// Starts the server with its own data folder (making a world there, or loading the one it finds), opens the game in
// headless Chromium (retried if it crashes, as software rendering on a busy machine can) and checks:
//   * Escape with the map open closes the map and nothing else - no pause menu - and the pointer is never taken back
//     while Escape is still held (a browser lets a lock taken during the key-down go again as the key comes up: that is
//     imitated here, and so is a lost lock arriving while the key is down); the same for the inventory, the journal, the
//     chat box, the admin view and the pause menu itself;
//   * the map keeps its zoom and centre after closing and opening, and after a reload of the page (from the server);
//   * a right-click on the map sets the marker (the server keeps it) and a right-click again takes it away;
//   * the beacon over the marker: drawn on the ground near, at a sensible size on screen near and far, the distance under
//     it, the diamond on the compass;
//   * a double-press of Space flies in creative mode (and lands again), and does nothing in survival;
//   * creative mode's map: every site, every place clickable, "arrive at once";
//   * no browser console errors.
// Screenshots: map_marker.png, beacon_near.png, beacon_far.png, map_creative.png. Exits 1 if a check failed.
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
const port = +(args.port || 8793);
const data = path.resolve(args.data || path.join(ROOT, '.map_creative_check'));
const out = path.resolve(args.out || path.join(data, 'shots'));
const W = +(args.width || 1280), H = +(args.height || 760);
fs.mkdirSync(out, { recursive: true });
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const FAILS = [];
function check(ok, what) { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) FAILS.push(what); }

async function api(p, body) {
  const r = await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  return r.json();
}

async function main() {
  const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  srv.stdout.on('data', (d) => { log += d; });
  srv.stderr.on('data', (d) => { log += d; });
  // (one terminate request only: a second one arriving while the server's handler for the first is still running
  // can leave it stuck)
  let stopped = false;
  const stop = () => { if (stopped) return; stopped = true; try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
  process.on('exit', stop);
  for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
  const saves = (await api('saves')).saves || [];
  const have = saves.find((s) => s.name === 'MapCheck');
  if (have) await api('load', { dir: have.dir });
  else await api('new', { name: 'MapCheck', seed: String(args.seed || 1234), size: +(args.size || 2048), party: false, start: 'town', player_name: 'Cartographer' });
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world job failed: ' + st.job.error + '\n' + log.slice(-3000));
    if (st.job && st.job.done && st.session) break;
    await sleep(500);
  }
  await api('settings', { graphics: { max_fps: +(args.fps || 8), view_distance: +(args.view || 4), clouds: false, sun_shadows: false } });
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      await run(attempt);
      break;
    } catch (e) {
      console.log(`attempt ${attempt} failed: ${String(e).split('\n')[0]}`);
      if (attempt === 3) { FAILS.push('the browser run did not finish: ' + String(e).split('\n')[0]); break; }
      FAILS.length = 0;
      await sleep(5000);
    }
  }
  stop();
  console.log(`\n${FAILS.length} failure(s)`);
  for (const f of FAILS) console.log('  FAIL ' + f);
  process.exit(FAILS.length ? 1 : 0);
}

async function run(attempt) {
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  try {
    await runIn(browser, attempt);
  } finally {
    await browser.close().catch(() => {});
  }
}

async function enter(page) {
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 120000 });
  await page.evaluate(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
  await page.waitForFunction(() => { const g = window.__boot.game; const p = g.player.pos; return g.world.readyAround(p[0], p[2], 1); }, null, { timeout: 180000 });
  await page.evaluate(() => {
    const g = window.__boot.game;
    // what the game asks of the pointer lock, and whether Escape was down at the time
    window.__locks = [];
    const lk = g.input.lock.bind(g.input);
    g.input.lock = () => { window.__locks.push({ t: performance.now(), escDown: g.input.escDown }); lk(); };
    // a browser's own Escape: a pointer lock held as Escape comes up is let go
    window.addEventListener('keyup', (e) => { if (e.code === 'Escape' && document.pointerLockElement) document.exitPointerLock(); }, true);
  });
}

async function runIn(browser, attempt) {
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('response', (r) => { if (r.status() >= 400) errors.push(`HTTP ${r.status()} ${r.url()}`); });
  page.on('dialog', (d) => d.accept().catch(() => {}));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await enter(page);
  const G = (fn, arg) => page.evaluate(fn, arg);
  const send = (m) => G((mm) => window.__boot.game.link.send(mm), m);
  await send({ t: 'admin', op: 'time', hour: 12 });
  await send({ t: 'creative', on: false });
  await send({ t: 'map_marker', clear: true });           // (a world kept from an earlier run may have one)
  await sleep(1500);
  const state = () => G(() => { const g = window.__boot.game; return { ui: g.ui.windows.map((w) => w.kind), admin: !!g.admin.active, chat: !g.ui.chatIn.classList.contains('hidden') }; });
  const tap = async (code, hold = 110) => { await page.keyboard.down(code); await sleep(hold); await page.keyboard.up(code); };
  const canvasClick = async () => { await page.mouse.click(W / 2, H / 2); await sleep(500); };

  // ------------------------------------------------------------------ Escape: one press, one thing
  await canvasClick();
  for (const [what, open, kind] of [['the map', 'KeyM', 'map'], ['the inventory', 'Tab', 'inventory'], ['the journal', 'KeyJ', 'journal']]) {
    await G(() => { window.__locks.length = 0; });
    await tap(open);
    await page.waitForFunction((k) => window.__boot.game.ui.find(k), kind, { timeout: 30000 });
    await sleep(600);
    await page.keyboard.down('Escape');
    await sleep(140);
    const held = await G(() => window.__locks.filter((l) => l.escDown).length);
    await page.keyboard.up('Escape');
    await sleep(1600);
    const st = await state();
    const locks = await G(() => window.__locks);
    check(!st.ui.length, `Escape with ${what} open closes it (${JSON.stringify(st.ui)})`);
    check(!st.ui.includes('pause'), `... and no pause menu comes up after it`);
    check(held === 0 && locks.every((l) => !l.escDown) && locks.length >= 1, `... the pointer is taken back only once Escape is up (${locks.length} request(s), ${held} while held)`);
  }
  // the chat box (a text field): Escape closes it and nothing else
  await tap('KeyT');
  await sleep(500);
  await tap('Escape');
  await sleep(1400);
  let st = await state();
  check(!st.chat && !st.ui.length, `Escape in the chat box closes it and nothing else (${JSON.stringify(st)})`);
  // the admin view
  await tap('F6');
  await sleep(1200);
  await tap('Escape');
  await sleep(1400);
  st = await state();
  check(!st.admin && !st.ui.includes('pause'), `Escape leaves the admin view and nothing else (${JSON.stringify(st)})`);
  // the pause menu itself: Escape opens it, Escape closes it (it does not bounce back)
  await sleep(600);
  await tap('Escape');
  await sleep(900);
  const paused = (await state()).ui.includes('pause');
  await tap('Escape');
  await sleep(1600);
  st = await state();
  check(paused && !st.ui.length, `Escape closes the pause menu, which stays closed (${JSON.stringify(st.ui)})`);
  // a lost pointer lock arriving while the Escape that closed a window is still held: not a pause
  await tap('KeyM');
  await page.waitForFunction(() => window.__boot.game.ui.find('map'), null, { timeout: 30000 });
  await sleep(500);
  await page.keyboard.down('Escape');
  await sleep(100);
  await G(() => window.__boot.game.input.emit('lock', false));
  await sleep(100);
  await page.keyboard.up('Escape');
  await sleep(1400);
  st = await state();
  check(!st.ui.length, `a lost lock echoing the Escape that closed the map brings no pause menu (${JSON.stringify(st.ui)})`);

  // ------------------------------------------------------------------ the map keeps its view
  await tap('KeyM');
  await page.waitForFunction(() => { const w = window.__boot.game.ui.find('map'); return w && w.obj._travelKnown; }, null, { timeout: 60000 });
  await sleep(600);
  const box = await G(() => { const r = window.__boot.game.ui.find('map').obj.canvas.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
  await page.mouse.move(box.x + box.w * 0.4, box.y + box.h * 0.5);
  await page.mouse.wheel(0, -300); await sleep(250); await page.mouse.wheel(0, -300); await sleep(250); await page.mouse.wheel(0, -300); await sleep(400);
  await page.mouse.move(box.x + box.w * 0.5, box.y + box.h * 0.5);
  await page.mouse.down(); await page.mouse.move(box.x + box.w * 0.5 - 90, box.y + box.h * 0.5 - 40, { steps: 6 }); await page.mouse.up();
  await sleep(500);
  const v1 = await G(() => { const m = window.__boot.game.ui.find('map').obj; return { cx: m.cx, cz: m.cz, scale: m.scale }; });
  await tap('Escape');
  await sleep(1200);
  await tap('KeyM');
  await page.waitForFunction(() => window.__boot.game.ui.find('map'), null, { timeout: 30000 });
  await sleep(500);
  const v2 = await G(() => { const m = window.__boot.game.ui.find('map').obj; return { cx: m.cx, cz: m.cz, scale: m.scale }; });
  const same = (a, b) => Math.abs(a.cx - b.cx) < 0.2 && Math.abs(a.cz - b.cz) < 0.2 && Math.abs(a.scale - b.scale) < 1e-3;
  check(v1.scale > 0.6 && same(v1, v2), `the map opens again with the same zoom and centre (${JSON.stringify(v1)} -> ${JSON.stringify(v2)})`);

  // ------------------------------------------------------------------ the marker: right-click sets it, right-click again removes it
  const at = [box.x + box.w * 0.5 + 110, box.y + box.h * 0.5 + 30];
  await page.mouse.click(at[0], at[1], { button: 'right' });
  await sleep(1200);
  const mk1 = await G(() => window.__boot.game.marker);
  const srv1 = (await api('travel')).marker;
  const want = { x: v2.cx + 110 / v2.scale, z: v2.cz + 30 / v2.scale };
  check(!!mk1 && !!srv1 && Math.abs(srv1.x - want.x) < 2 && Math.abs(srv1.z - want.z) < 2 && srv1.y !== null,
    `a right-click on the map sets the marker there, and the server keeps it (${JSON.stringify(srv1)})`);
  const legend = await G(() => window.__boot.game.ui.find('map').obj.legend.textContent);
  check(/remove your marker/.test(legend), `the map's hint line says a right-click removes it (${legend})`);
  await sleep(600);
  await page.screenshot({ path: path.join(out, 'map_marker.png'), timeout: 180000 });
  await page.mouse.click(box.x + box.w * 0.2, box.y + box.h * 0.7, { button: 'right' });
  await sleep(1200);
  const mk2 = await G(() => window.__boot.game.marker);
  const srv2 = (await api('travel')).marker;
  check(!mk2 && !srv2, `a right-click again, anywhere, takes it away (${JSON.stringify(srv2)})`);
  await page.mouse.click(at[0], at[1], { button: 'right' });
  await sleep(1000);
  await tap('Escape');
  await sleep(1500);

  // ------------------------------------------------------------------ after a reload: the same view, the marker still there
  await G(() => window.removeEventListener('beforeunload', window.__boot.game._unload));
  await page.reload();
  await enter(page);
  await sleep(1500);
  await tap('KeyM');
  await page.waitForFunction(() => window.__boot.game.ui.find('map'), null, { timeout: 30000 });
  await sleep(800);
  const v3 = await G(() => { const m = window.__boot.game.ui.find('map').obj; return { cx: m.cx, cz: m.cz, scale: m.scale }; });
  const mk3 = await G(() => window.__boot.game.marker);
  check(same(v2, v3), `after a reload the map opens with the same zoom and centre (${JSON.stringify(v3)})`);
  check(!!mk3 && Math.abs(mk3.x - srv1.x) < 0.2, `... and the marker is still there (${JSON.stringify(mk3)})`);
  await tap('Escape');
  await sleep(1200);

  // ------------------------------------------------------------------ the beacon, near and far
  // face the most open way (level ground for maxD m ahead, nothing standing in the way - a lamp post, a wall), for a
  // clear look at the beacon; only ways that keep a point farD ahead inside the world (else: toward its middle)
  const faceOpen = (maxD, farD) => G(([maxD, farD]) => {
    const g = window.__boot.game, p = g.player, w = g.world, size = (g.mapInfo && g.mapInfo.size) || 2048;
    let best = null;
    for (let k = 0; k < 32; k++) {
      const yaw = k * Math.PI / 16;
      const fx = p.pos[0] - Math.sin(yaw) * farD, fz = p.pos[2] - Math.cos(yaw) * farD;
      if (fx < 32 || fz < 32 || fx > size - 32 || fz > size - 32) continue;
      let bad = 0;
      for (let d = 2; d <= maxD; d += 1) {
        const x = Math.floor(p.pos[0] - Math.sin(yaw) * d), z = Math.floor(p.pos[2] - Math.cos(yaw) * d);
        bad += Math.abs(w.rainHeight(x, z) - Math.floor(p.pos[1])) * (d < 24 ? 2 : 1);
      }
      if (!best || bad < best[0]) best = [bad, yaw];
    }
    p.yaw = best ? best[1] : Math.atan2(-(size / 2 - p.pos[0]), -(size / 2 - p.pos[2]));
  }, [maxD, farD]);
  await faceOpen(16, 0);
  const placeAhead = async (d) => G((dd) => {
    const g = window.__boot.game, p = g.player;
    const x = p.pos[0] - Math.sin(p.yaw) * dd, z = p.pos[2] - Math.cos(p.yaw) * dd;
    g.link.send({ t: 'map_marker', clear: true });
    g.link.send({ t: 'map_marker', x, z });
    p.pitch = -0.08;
    return [x, z];
  }, d);
  // (polled on a timer, not on the page's frames; on a timeout it says what the page and the server had)
  const waitBeacon = async (fn, what) => {
    try {
      await page.waitForFunction(fn, null, { timeout: 90000, polling: 250 });
    } catch (e) {
      const seen = await G(() => {
        const g = window.__boot.game, l = g.link;
        return { marker: g.marker, view: g.beacon && g.beacon.view, pos: g.player.pos, link: [l.open, l.ws && l.ws.readyState, l.queue.length, Math.round(l.rtt), l.stats.in] };
      }).catch((x) => String(x));
      const kept = await api('travel').then((r) => r.marker).catch((x) => String(x));
      throw new Error(`${what}: ${String(e).split('\n')[0]} - the page had ${JSON.stringify(seen)}; the server ${JSON.stringify(kept)}`);
    }
  };
  await placeAhead(14);
  await waitBeacon(() => { const v = window.__boot.game.beacon && window.__boot.game.beacon.view; return v && v.dMe < 20; }, 'the near beacon');
  await sleep(2500);
  const near = await G(() => Object.assign({}, window.__boot.game.beacon.view, { visible: window.__boot.game.beacon.grp.visible, compass: window.__boot.game.beacon.compassAt }));
  check(near.visible && near.ground && near.px >= 44 && near.px <= 64 && /^1[2-6] m$/.test(near.label || ''),
    `near: the beacon stands on the ground, ${near.px} px tall on screen, "${near.label}" under it`);
  check(near.screen[0] > W * 0.3 && near.screen[0] < W * 0.7 && near.screen[1] > 0 && near.screen[1] < H, `near: it is in front of you on screen (${near.screen})`);
  check(near.compass && Math.abs(near.compass.off) < 8 && near.compass.glyph === '◆', `near: the compass shows it straight ahead (${JSON.stringify(near.compass)})`);
  await page.screenshot({ path: path.join(out, 'beacon_near.png'), timeout: 180000 });
  // far: 650 m away along an open line of sight (never past the world's edge), the camera turned that way
  await faceOpen(56, 650);
  await placeAhead(650);
  await waitBeacon(() => { const v = window.__boot.game.beacon && window.__boot.game.beacon.view; return v && v.dMe > 500; }, 'the far beacon');
  await sleep(2500);
  const far = await G(() => Object.assign({}, window.__boot.game.beacon.view, { visible: window.__boot.game.beacon.grp.visible }));
  check(far.visible && far.px >= 34 && far.px < near.px && /^[5-6][0-9]{2} m$/.test(far.label || ''),
    `far: still readable - ${far.px} px tall (smaller than near, never tiny), "${far.label}" under it`);
  check(far.baseY > 20 && far.baseY < 128, `far: before the land there is loaded it stands at the map's height (${Math.round(far.baseY)})`);
  await page.screenshot({ path: path.join(out, 'beacon_far.png'), timeout: 180000 });
  const behind = await G(() => { const g = window.__boot.game; g.player.yaw += Math.PI; return new Promise((r) => setTimeout(() => r(g.beacon.compassAt), 900)); });
  check(behind && behind.glyph !== '◆', `behind you: the compass points to it from the strip's end (${JSON.stringify(behind)})`);
  await G(() => { window.__boot.game.player.yaw -= Math.PI; });

  // ------------------------------------------------------------------ flying: creative only
  // (a double-press is two Space presses 100 ms apart, made inside the page in one go: a made-up key event carries the
  // time it was made, so the gap is held on the clock - timers on a busy page, or the driver's own round trips, can run
  // late by more than the whole window - much as a real key carries the time it was pressed however slow the frame.
  // Both presses then land in one frame, as in a slow frame in play. Holding Space down goes through the driver)
  const doubleSpace = () => G(() => {
    const ev = (type) => window.dispatchEvent(new KeyboardEvent(type, { code: 'Space', key: ' ', bubbles: true }));
    const hold = (ms) => { const t = performance.now() + ms; while (performance.now() < t) { /* the presses' own timing */ } };
    ev('keydown'); hold(40); ev('keyup'); hold(60); ev('keydown'); hold(40); ev('keyup');
  });
  await G(() => window.__boot.game.player.setFlying(false));
  await sleep(1200);
  await doubleSpace();
  await sleep(1200);
  check(!(await G(() => window.__boot.game.player.flying)), 'survival: a double-press of Space does not fly');
  await tap('F4');
  await page.waitForFunction(() => window.__boot.game.creative, null, { timeout: 30000 });
  await sleep(1500);
  await doubleSpace();
  await sleep(900);
  const fly1 = await G(() => {
    const g = window.__boot.game, tp = g.input.taps.get('Space');
    return { flying: g.player.flying, badge: g.ui.creativeEl.textContent, y: g.player.pos[1], creative: !!g.creative,
      gap: tp ? Math.round(tp.last - tp.prev) : null, used: tp ? tp.used : null };
  });
  check(fly1.flying && /FLYING/.test(fly1.badge), `creative: a double-press of Space takes off (${JSON.stringify(fly1)})`);
  await page.keyboard.down('Space'); await sleep(900); await page.keyboard.up('Space');
  await sleep(500);
  const y2 = await G(() => window.__boot.game.player.pos[1]);
  check(y2 > fly1.y + 1.5, `creative: Space rises while flying (${fly1.y.toFixed(1)} -> ${y2.toFixed(1)})`);
  await doubleSpace();
  await sleep(900);
  check(!(await G(() => window.__boot.game.player.flying)), 'creative: another double-press lands (the flight ends)');
  await sleep(2500);
  const hp = await G(() => window.__boot.game.hud && window.__boot.game.hud.health);
  check(hp > 0.99, `creative: the fall after a flight does no harm (health ${hp})`);

  // ------------------------------------------------------------------ creative mode's map
  await tap('KeyM');
  await page.waitForFunction(() => { const w = window.__boot.game.ui.find('map'); return w && w.obj._travelKnown && w.obj.places.length; }, null, { timeout: 60000 });
  await sleep(600);
  const cm = await G(() => {
    const m = window.__boot.game.ui.find('map').obj;
    const sites = m.places.filter((q) => q.kind === 'site');
    const mi = window.__boot.game.mapInfo;
    m.scale = Math.max(0.2, Math.min(0.5, (m.canvas.clientWidth - 360) / mi.size));
    m.cx = mi.size / 2 + 160 / m.scale; m.cz = mi.size / 2;
    m.draw();
    const t = sites[0];
    if (t) m.select(t);
    return { sites: sites.length, hidden: m.places.filter((q) => q.hidden).length, legend: m.legend.textContent, site: t && t.name };
  });
  check(cm.sites > 0 && /creative: click any place/.test(cm.legend), `creative: the map shows every site (${cm.sites}) and the hint says every place is open (${cm.legend})`);
  await page.waitForFunction(() => { const w = window.__boot.game.ui.find('map'); return w && w.obj.plan; }, null, { timeout: 60000 });
  await sleep(800);
  const pnl = await G(() => { const m = window.__boot.game.ui.find('map').obj; return { ok: m.plan.ok, reason: m.plan.reason, label: m.plan.label,
    instant: !!m.side.querySelector('input.instant'), text: m.side.textContent }; });
  check(pnl.ok && pnl.instant && /CREATIVE/.test(pnl.text), `creative: a site's travel panel offers the journey (${pnl.label}) and "arrive at once" (${pnl.reason || 'ok'})`);
  await page.screenshot({ path: path.join(out, 'map_creative.png'), timeout: 180000 });
  await tap('Escape');
  await sleep(1400);
  st = await state();
  check(!st.ui.length, 'Escape closes the creative map too, and nothing else');
  await tap('F4');
  await sleep(800);
  const bad = errors.filter((e) => !/favicon/.test(e));
  check(!bad.length, 'no browser console errors' + (bad.length ? ':\n  ' + bad.slice(0, 12).join('\n  ') : ''));
  console.log(`(attempt ${attempt}; screenshots in ${out})`);
}

main().catch((e) => { console.error(e); process.exit(1); });
