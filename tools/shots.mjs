// Screenshots of the running game, for checking how things look (textures, terrain, towns, weather, clouds).
//
//   node tools/shots.mjs --data <dir> [--seed 1234] [--size 2048] [--port 8790] [--out <dir>] [--shots shots.json]
//                        [--keep] [--world NAME] [--width 1280] [--height 720] [--scale 1] [--fps 8]
//                        [--options '{"terrain": "canyonlands", "era": "ancient"}']   (world options of a new world)
//
// Starts the server on its own port with its own data folder, creates a world (or loads the one already there),
// opens the client in headless Chromium, enters the game and, for every shot, flies the camera there (noclip),
// sets the hour and the weather if asked, waits until the chunks around are meshed and saves a PNG.
//
// A shot: {"name": "town", "pos": [x, y, z] | "spawn" | {"town": "<id or index>", "dy": 30, "back": 40},
//          "yaw": 0.6, "pitch": -0.35, "hour": 12, "weather": "snow"|"rain"|"storm"|"overcast"|"fog"|"clear"|"auto",
//          "snow": 2.5 (snow depth in layers laid everywhere), "wet": 0.8 (wet ground), "season": "autumn",
//          "graphics": {"sun_shadows": true} (graphics settings for this shot and the next),
//          "wait": 4, "hud": false, "debug": false,
//          "send": [<game messages sent once the chunks around are loaded, e.g. an admin command>]}
// Without --shots a default set is taken around the starting town.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('playwright');   // the preinstalled Playwright (found via NODE_PATH)

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, arr) => {
  if (v.startsWith('--')) a.push([v.slice(2), arr[i + 1] && !arr[i + 1].startsWith('--') ? arr[i + 1] : true]);
  return a;
}, []));
const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
const port = +(args.port || 8790);
const data = path.resolve(args.data || path.join(ROOT, '.shots'));
const out = path.resolve(args.out || path.join(data, 'shots'));
const W = +(args.width || 1280), H = +(args.height || 720);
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
  // a world: the one in the data folder, else a new one
  const saves = (await api('saves')).saves || [];
  const name = args.world || 'Shots';
  const have = saves.find((s) => s.name === name);
  const t0 = Date.now();
  if (have) await api('load', { dir: have.dir });
  else await api('new', { name, seed: String(args.seed || 1234), size: +(args.size || 2048), party: false, start: args.start || 'town', player_name: 'Camera',
    world: args.options ? JSON.parse(args.options) : undefined });
  for (;;) {
    const st = await api('state');
    if (st.job && st.job.error) throw new Error('world job failed: ' + st.job.error + '\n' + log.slice(-3000));
    if (st.job && st.job.done && st.session) break;
    await sleep(500);
  }
  console.log(`world ready in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
  // a slow software-rendered browser on a busy machine queues frames it cannot finish and swells until it is killed:
  // --fps caps the game's frame rate (Settings > Graphics frame limit, kept in the data folder's settings)
  if (args.fps) await api('settings', { graphics: { max_fps: +args.fps } });
  const info = await api('worldmap.json');
  // (--disable-gpu-watchdog: on a busy machine software rendering can take longer than the GPU watchdog allows, and the
  // page would crash with "Target crashed" before the first picture)
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    '--disable-gpu-watchdog'] });
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: +(args.scale || 1) });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 120000 });
  await page.evaluate(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 120000 });
  // the camera must be alive and stay so (in a shots world kept for long it starves, and a dead camera lies on its
  // side): bring it back if it died, and creative mode holds its needs full
  await page.evaluate(() => window.__boot.game.link.send({ t: 'creative', on: true }));
  await sleep(1200);
  await page.evaluate(() => {
    const g = window.__boot.game;
    if (g.player.dead) g.link.send({ t: 'respawn' });
    const w = g.ui && g.ui.find && g.ui.find('death');
    if (w) g.ui.close(w);
  });
  await sleep(600);
  const spawnPos = info.spawn ? info.spawn.slice() : await page.evaluate(() => window.__boot.game.player.pos.slice());
  const shots = args.shots ? JSON.parse(fs.readFileSync(args.shots, 'utf8')) : [
    { name: 'spawn_day', pos: 'spawn', dy: 2, yaw: 0.0, pitch: -0.1, hour: 11 },
    { name: 'spawn_over', pos: 'spawn', dy: 26, back: 30, yaw: 0.8, pitch: -0.5, hour: 15 },
    { name: 'spawn_dusk', pos: 'spawn', dy: 14, back: 16, yaw: 2.4, pitch: -0.3, hour: 18.6 },
  ];
  for (const s of shots) {
    let p = s.pos;
    if (p === 'spawn' || !p) p = spawnPos.slice();
    else if (p.town !== undefined) {
      const t = typeof p.town === 'number' ? info.towns[p.town] : info.towns.find((tt) => tt.id === p.town || tt.name === p.town);
      p = [t.x, 0, t.z];
      const col = await api('debug/column?x=' + Math.round(t.x) + '&z=' + Math.round(t.z)).catch(() => null);
      p[1] = (col && col.h) || 70;
    }
    p = p.slice();
    if (s.season !== undefined) {
      const si = ['spring', 'summer', 'autumn', 'winter'].indexOf(s.season);
      await api('settings', { gameplay: { season: si >= 0 ? si : null } });
    }
    const yaw = s.yaw || 0;
    if (s.back) { p[0] += Math.sin(yaw) * s.back; p[2] += Math.cos(yaw) * s.back; }
    p[1] += s.dy || 0;
    await page.evaluate(({ p, yaw, pitch, hour, weather, hud, snow, wet, graphics }) => {
      const g = window.__boot.game;
      if (graphics) Object.assign(g.settings.graphics, graphics);
      g.player.noclip = true;
      g.player.fly = true;
      if (!hud) g.player.renderViewmodel = () => {};   // no hand or held item in the picture
      g.player.setPos(p);
      g.player.vel = [0, 0, 0];
      g.player.yaw = yaw;
      g.player.pitch = pitch;
      if (hour !== undefined) g.link.send({ t: 'chat', text: '/time ' + hour });
      if (weather || snow !== undefined || wet !== undefined) g.link.send({ t: 'weather_set', kind: weather || null, seconds: 3000, depth: snow, wet });
      const ui = document.getElementById('ui');
      if (ui) ui.style.visibility = hud ? 'visible' : 'hidden';
    }, { p, yaw, pitch: s.pitch || 0, hour: s.hour, weather: s.weather, hud: !!s.hud, snow: s.snow, wet: s.wet, graphics: s.graphics });
    if (s.debug) await page.evaluate(() => window.__boot.game.debug.setNpcDebug(true));
    // wait for the chunks around to be loaded and meshed (and the weather to settle in)
    const tw = Date.now();
    await page.waitForFunction(() => {
      const g = window.__boot.game, w = g.world;
      const [cx, cz] = [Math.floor(g.player.pos[0]) >> 4, Math.floor(g.player.pos[2]) >> 4];
      let ok = 0, all = 0;
      for (let dx = -3; dx <= 3; dx++) for (let dz = -3; dz <= 3; dz++) { all++; const c = w.chunk(cx + dx, cz + dz); if (c && c.meshes.length && !c.dirty) ok++; }
      return ok >= all - 2 && w.loading.size === 0;
    }, null, { timeout: 180000, polling: 500 }).catch(() => console.log('  (not every chunk meshed in time)'));
    if (s.send) await page.evaluate((msgs) => { const g = window.__boot.game; for (const m of msgs) g.link.send(m); }, s.send);
    await sleep((s.wait || 3) * 1000);
    // the clock ran on while we waited: set the hour again; and a slow headless browser eases the weather in slowly,
    // so settle it to what the server sent
    if (s.hour !== undefined) {
      // (a busy server sends the new clock late: wait until the client's time of day is the hour asked for)
      await page.evaluate((hour) => window.__boot.game.link.send({ t: 'chat', text: '/time ' + hour }), s.hour);
      await page.waitForFunction((hour) => {
        const e = window.__boot.game.env;
        const d = (((e.tod || 0) * 24 - hour) % 24 + 24) % 24;
        return Math.min(d, 24 - d) < 0.12;
      }, s.hour, { timeout: 45000, polling: 250 }).catch(() => console.log('  (the clock did not reach the hour asked for in time)'));
      await sleep(300);
    }
    await page.evaluate(({ p, yaw, pitch }) => { const g = window.__boot.game; g.player.setPos(p); g.player.yaw = yaw; g.player.pitch = pitch; if (g.env.settle) g.env.settle(); }, { p, yaw, pitch: s.pitch || 0 });
    await sleep(400);
    // report (and hide) stray line objects so pictures are clean: the block outline, debug paths, a passing shot ...
    const lines = await page.evaluate(() => {
      const g = window.__boot.game, found = [];
      g.scene.traverse((o) => {
        if ((o.isLine || o.isLineSegments) && o.visible) {
          const pos = o.geometry && o.geometry.attributes && o.geometry.attributes.position;
          found.push({ type: o.type, n: pos ? pos.count : 0, color: o.material && o.material.color ? o.material.color.getHexString() : '', parent: o.parent && o.parent.type });
          if (!o.userData.keepInShots) o.visible = false;
        }
      });
      if (g.player.outline) g.player.outline.visible = false;
      return found;
    });
    if (lines.length && args.verbose) console.log('  hidden lines: ' + JSON.stringify(lines));
    const file = path.join(out, s.name + '.png');
    await page.screenshot({ path: file, timeout: 240000 });   // (software rendering on a busy machine can take a while)
    console.log(`${file}  at ${p.map((v) => v.toFixed(0)).join(',')}  (${((Date.now() - tw) / 1000).toFixed(1)}s)`);
    // what was in the air when it was taken: ambient particles by kind, lamp halos, and what gives them off nearby
    const fx = await page.evaluate(() => {
      const e = window.__boot.game.env, P = e && e.particles;
      if (!P || !P.soft) return null;
      const kinds = ['leaf', 'petal', 'steam', 'smoke', 'ember', 'firefly'], ek = ['', 'cup', 'kitchen', 'chimney', 'campfire', 'maple', 'golden', 'autumn', 'blossom', 'deciduous', 'glow', 'brazier'];
      const parts = {}, emit = {};
      for (const pool of [P.soft, P.glow]) for (let i = 0; i < pool.n; i++) { const k = kinds[pool.p[i * 24 + 17]]; parts[k] = (parts[k] || 0) + 1; }
      const cam = e.game.camera.position;
      for (let i = 0; i < P.nEmit; i++) {
        const o = i * 7, k = ek[P.emitters[o + 3]];
        const d = Math.hypot(P.emitters[o] + 0.5 - cam.x, P.emitters[o + 1] - cam.y, P.emitters[o + 2] + 0.5 - cam.z);
        const c = emit[k] || (emit[k] = [0, 0]);
        c[0]++; if (d < 16) c[1]++;
      }
      const pe = e._pe || {};
      return { parts, halos: e.glow ? e.glow.geo.instanceCount : 0, emit, air: [pe.season, Math.round((pe.temp || 0) * 10) / 10, Math.round((pe.night || 0) * 100) / 100, Math.round((pe.raining || 0) * 100) / 100] };
    }).catch(() => null);
    if (fx) {
      console.log('  in the air: ' + (Object.entries(fx.parts).map(([k, n]) => k + ' ' + n).join(', ') || 'no particles') + '; ' + fx.halos + ' lamp halos; emitters '
        + (Object.entries(fx.emit).map(([k, [n, near]]) => `${k} ${n} (${near} within 16)`).join(', ') || 'none')
        + (fx.air ? `; ${fx.air[0]}, ${fx.air[1]} C, night ${fx.air[2]}, rain ${fx.air[3]}` : ''));
    }
    if (s.debug) await page.evaluate(() => window.__boot.game.debug.setNpcDebug(false));
  }
  if (errors.length) console.log('browser errors:\n  ' + [...new Set(errors)].slice(0, 20).join('\n  '));
  await browser.close();
  if (!args.keep) {
    await api('quit', {}).catch(() => null);
    await sleep(500);
  }
  stop();
  process.exit(0);
}

main().catch((e) => { console.error(e); process.exit(1); });
