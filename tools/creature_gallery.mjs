// A picture of every creature model in its poses, for checking how animals look (web/js/models.js).
//
//   node tools/creature_gallery.mjs [--port 8796] [--out <dir>] [--species deer,elk,...] [--poses idle,walk,...]
//
// Starts the server (menu only, no world), opens the client in headless Chromium and draws each species in a row,
// one pose per column (idle, walk, graze, sleep, alert, run, fly, attack ...), from the side and a little above,
// in daylight; saves gallery.png (and gallery_2.png ... when there are many species) and reports browser errors.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('playwright');   // the preinstalled Playwright (found via NODE_PATH)

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, arr) => {
  if (v.startsWith('--')) a.push([v.slice(2), arr[i + 1] && !arr[i + 1].startsWith('--') ? arr[i + 1] : true]);
  return a;
}, []));
const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
const port = +(args.port || 8796);
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'gallery-'));
const out = path.resolve(args.out || path.join(ROOT, '.shots', 'gallery'));
fs.mkdirSync(out, { recursive: true });
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const POSES = (args.poses || 'idle,walk,graze,sleep,alert,run,warn,fly').split(',');   // 'fly' is 'swim' for non-fliers

async function main() {
  const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  const stop = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
  process.on('exit', stop);
  for (let i = 0; i < 100; i++) { try { await (await fetch(base + '/api/state')).json(); break; } catch (e) { await sleep(200); } }
  const reg = await (await fetch(base + '/api/registry')).json();
  let species = args.species ? args.species.split(',') : Object.keys(reg.species).filter((k) => reg.species[k].model !== 'biped');
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 120000 });
  const per = 5;
  for (let pg = 0; pg * per < species.length; pg++) {
    const rows = species.slice(pg * per, pg * per + per);
    await page.evaluate(async ({ rows, poses, reg }) => {
      const THREE = await import('three');
      const M = await import('/js/models.js');
      M.initModels(reg);
      document.body.innerHTML = '';
      const canvas = document.createElement('canvas');
      canvas.width = 1600; canvas.height = 1000;
      document.body.appendChild(canvas);
      const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
      renderer.setScissorTest(true);
      const cw = Math.floor(1600 / poses.length), ch = Math.floor(1000 / rows.length);
      const note = document.createElement('div');
      note.style.cssText = 'position:fixed;left:0;top:0;width:1600px;height:1000px;font:12px monospace;color:#123;pointer-events:none';
      document.body.appendChild(note);
      rows.forEach((sp, r) => {
        const info = reg.species[sp];
        const bird = info.model === 'bird' || sp === 'bee';
        poses.forEach((pose, c) => {
          const scene = new THREE.Scene();
          scene.background = new THREE.Color((r + c) % 2 ? 0xa8cce8 : 0x9cc2e0);
          const ground = new THREE.Mesh(new THREE.PlaneGeometry(20, 20), new THREE.MeshBasicMaterial({ color: 0x7aa860 }));
          ground.rotation.x = -Math.PI / 2;
          scene.add(ground);
          const h = info.h, w = info.w;
          const air = pose === 'fly' && bird;
          const snap = { id: sp + c, sp, model: info.model, coat: info.color, spots: false, size: 1, h, w, hostile: info.temper === 'hostile',
            sex: c % 2 ? 'f' : 'm', anim: pose === 'fly' && !bird ? 'swim' : pose, air: air ? 1 : 0 };
          const m = new M.CreatureModel(snap);
          for (let i = 0; i < 40; i++) m.update(0.05, Object.assign({}, snap, { speed: pose === 'walk' ? 1.6 : pose === 'run' ? 4.5 : air ? 3 : 0 }));
          m.setLight(1.0);
          m.group.position.y = air ? h * 0.6 : 0;
          m.group.rotation.y = -Math.PI / 2;                       // facing right: seen from the side
          scene.add(m.group);
          const size = Math.max(h, w * 3.2, 0.5);
          const cam = new THREE.PerspectiveCamera(32, cw / ch, 0.05, 100);
          cam.position.set(size * 0.7, size * 1.1 + (air ? h * 0.6 : 0), size * 3.3);
          cam.lookAt(0, h * 0.45 + (air ? h * 0.6 : 0), 0);
          const x = c * cw, y = 1000 - (r + 1) * ch;
          renderer.setViewport(x, y, cw, ch);
          renderer.setScissor(x, y, cw, ch);
          renderer.render(scene, cam);
          const lab = document.createElement('div');
          lab.style.cssText = `position:absolute;left:${x + 3}px;top:${r * ch + 2}px`;
          lab.textContent = sp + ' ' + snap.anim + (c % 2 ? ' f' : ' m');
          note.appendChild(lab);
        });
      });
    }, { rows, poses: POSES, reg });
    await sleep(500);
    const file = path.join(out, pg ? `gallery_${pg + 1}.png` : 'gallery.png');
    await page.screenshot({ path: file });
    console.log(file + '  ' + rows.join(', '));
  }
  console.log(errors.length ? 'browser errors:\n  ' + [...new Set(errors)].slice(0, 20).join('\n  ') : 'no browser errors');
  await browser.close();
  stop();
  fs.rmSync(data, { recursive: true, force: true });
  process.exit(errors.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
