// Pictures of people in their clothes, for checking how garments are drawn (skin.js) without a running world.
//
//   node tools/outfit_shots.mjs [--culture neo,elder] [--n 6] [--kind casual|work|winter|sleep] [--season summer]
//                               [--prof barista] [--sex f|m] [--ages 24,38] [--wealth 0..4] [--seed 1]
//                               [--outfits outfits.json] [--skins] [--zoom 2] [--out <dir>] [--port 8817] [--data <dir>]
//
// People are made by the server's own generator (sentient/life/npc.py: genome, body, persona, wardrobe) and
// dressed in the outfit asked for: their everyday clothes, their work clothes, a cold-weather outfit or their
// nightwear. --outfits takes explicit outfits instead: [{"label": "...", "sex": "f", "age": 25, "culture": "neo",
// "outfit": {"outer_top": "kimono", "feet_outer": "zori", ...}}] (garment keys from sentient/items/clothing.py).
// Starts the server on its own port (the client needs its registry), opens the client in headless Chromium and
// renders each person from the front, three-quarters, the side and the back into one lineup PNG per culture
// (--skins also saves every skin texture). Browser console errors are printed at the end.
import { spawn, spawnSync } from 'node:child_process';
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
const port = +(args.port || 8817);
const data = path.resolve(args.data || path.join(os.tmpdir(), 'sentient_outfit_shots'));
const out = path.resolve(args.out || path.join(data, 'outfits'));
fs.mkdirSync(out, { recursive: true });
const base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// the people, from the server's generator
const PY = `
import json, random, sys
sys.path.insert(0, ${JSON.stringify(ROOT)})
from sentient.life.npc import make_npc, NPC
from sentient.items import clothing as C
o = json.loads(sys.argv[1])
rng = random.Random(int(o.get("seed", 1)))
people = []
if o.get("outfits"):
    for i, spec in enumerate(json.load(open(o["outfits"]))):
        d = make_npc(rng, "s%d" % i, None, None, culture=spec.get("culture", "neo"), sex=spec.get("sex"), age=spec.get("age", 28),
                     wealth_tier=spec.get("wealth", 2))
        n = NPC(d)
        n.outfit = {slot: C.garment(k, rng, spec.get("q", 1), color=(spec.get("colors") or {}).get(slot)) for slot, k in spec["outfit"].items()}
        people.append({"culture": spec.get("culture", "neo"), "label": spec.get("label") or ", ".join(spec["outfit"].values()), "app": n.appearance()})
else:
    ages = [float(a) for a in str(o.get("ages", "8,15,24,31,45,70")).split(",")]
    for cult in o["cultures"]:
        for i in range(int(o.get("n", 6))):
            wt = int(o["wealth"]) if o.get("wealth") is not None else i % 5
            d = make_npc(rng, "%s%d" % (cult, i), None, None, culture=cult, sex=o.get("sex") or None, age=ages[i % len(ages)],
                         profession=o.get("prof"), wealth_tier=wt)
            n = NPC(d)
            kind = o.get("kind", "casual")
            wd = d["wardrobe"]
            if kind == "work":
                n.outfit = wd["work"]
            elif kind == "sleep":
                n.outfit = dict({k: v for k, v in wd["casual"].items() if k in ("inner_top", "inner_bottom")}, **wd["sleep"])
            elif kind == "winter" or o.get("season"):
                n.outfit = C.make_outfit(rng, d["sex"], d["tags"], o.get("prof"), cult, wt, o.get("season") or "winter", bool(o.get("prof")),
                                         age=d["age"])
            else:
                n.outfit = wd["casual"]
            keys = [n.outfit[s]["k"][6:] for s in C.SLOTS if s in n.outfit and s not in ("inner_top", "inner_bottom")]
            people.append({"culture": cult, "label": "%s %d w%d: %s" % (d["first"], round(d["age"]), wt, ", ".join(keys)), "app": n.appearance()})
print(json.dumps(people))
`;

function makePeople() {
  const o = { cultures: String(args.culture || 'neo,elder').split(','), n: args.n || 6, kind: args.kind || 'casual', season: args.season,
    prof: args.prof, sex: args.sex, ages: args.ages, wealth: args.wealth, seed: args.seed || 1, outfits: args.outfits && path.resolve(args.outfits) };
  const r = spawnSync('python3', ['-c', PY, JSON.stringify(o)], { cwd: ROOT, encoding: 'utf8', maxBuffer: 64 << 20 });
  if (r.status !== 0) throw new Error('could not make the people:\n' + r.stderr);
  return JSON.parse(r.stdout);
}

async function main() {
  const people = makePeople();
  const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  srv.stdout.on('data', (d) => { log += d; });
  srv.stderr.on('data', (d) => { log += d; });
  const stop = () => { try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } };
  process.on('exit', stop);
  let up = false;
  for (let i = 0; i < 150 && !up; i++) { try { await (await fetch(base + '/api/state')).json(); up = true; } catch (e) { await sleep(200); } }
  if (!up) throw new Error('the server did not start:\n' + log.slice(-3000));
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 120000 });
  const groups = {};
  for (const p of people) (groups[p.culture] = groups[p.culture] || []).push(p);
  for (const [cult, list] of Object.entries(groups)) {
    const res = await page.evaluate(async ({ list, skins, zoom }) => {
      const THREE = await import('/lib/three.module.min.js');
      const { HumanModel } = await import('/js/models.js');
      const CW = Math.round(170 * zoom), CH = Math.round(330 * zoom), views = [Math.PI, Math.PI + 0.85, Math.PI / 2, 0];
      const canvas = document.createElement('canvas');
      canvas.width = CW; canvas.height = CH;
      const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, preserveDrawingBuffer: true });
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      const scene = new THREE.Scene();
      scene.background = new THREE.Color(0x9aaab4);
      scene.add(new THREE.AmbientLight(0xffffff, 0.75));
      const key = new THREE.DirectionalLight(0xfff0dd, 1.0); key.position.set(-1.5, 2.5, 2.5);
      const rim = new THREE.DirectionalLight(0x88aaff, 0.5); rim.position.set(2, 1.5, -2);
      const front = new THREE.DirectionalLight(0xffffff, 0.45); front.position.set(0.5, 1.2, 3);
      scene.add(key, rim, front);
      const camera = new THREE.PerspectiveCamera(26, CW / CH, 0.05, 50);
      const sheet = document.createElement('canvas');
      const cols = list.length;
      sheet.width = CW * cols; sheet.height = CH * views.length + 70;
      const g = sheet.getContext('2d');
      g.fillStyle = '#9aaab4'; g.fillRect(0, 0, sheet.width, sheet.height);
      const skinUrls = [];
      list.forEach((p, i) => {
        const model = new HumanModel(p.app);
        scene.add(model.group);
        const Hh = model.dims.H;
        camera.position.set(0, Hh * 0.55, Hh * 2.75 + 0.6);
        camera.lookAt(0, Hh * 0.5, 0);
        views.forEach((v, k) => {
          model.group.rotation.y = v;
          model.update(0.016, { anim: 'idle', expr: ['content', 0.3], look: null, speed: 0, yaw: v }, { worldPos: new THREE.Vector3(0, 0, 0) });
          renderer.render(scene, camera);
          g.drawImage(canvas, i * CW, k * CH);
        });
        if (skins) skinUrls.push(model.skin.canvas.toDataURL('image/png'));
        scene.remove(model.group);
        model.dispose();
        g.fillStyle = '#10161a'; g.font = '10px sans-serif';
        const words = p.label.split(' ');
        let line = '', y = CH * views.length + 12;
        for (const w of words) {
          if (g.measureText(line + w).width > CW - 6) { g.fillText(line, i * CW + 3, y); line = ''; y += 11; }
          line += w + ' ';
        }
        g.fillText(line, i * CW + 3, y);
      });
      renderer.dispose();
      return { sheet: sheet.toDataURL('image/png'), skins: skinUrls };
    }, { list, skins: !!args.skins, zoom: +(args.zoom || 1) });
    const file = path.join(out, `${cult}_${args.kind || (args.outfits ? 'set' : 'casual')}${args.prof ? '_' + args.prof : ''}.png`);
    fs.writeFileSync(file, Buffer.from(res.sheet.split(',')[1], 'base64'));
    console.log(file);
    res.skins.forEach((u, i) => {
      const f = path.join(out, `${cult}_skin_${i}.png`);
      fs.writeFileSync(f, Buffer.from(u.split(',')[1], 'base64'));
    });
  }
  if (errors.length) console.log('browser errors:\n  ' + [...new Set(errors)].slice(0, 20).join('\n  '));
  else console.log('browser console clean');
  await browser.close();
  stop();
  process.exit(errors.length ? 2 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
