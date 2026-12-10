"""The browser's bookkeeping, run in Node.js on the browser's own code (web/js, with a stand-in for the 3D models and a
small stand-in for the page):

  * people's looks (entities.js): the browser asks the server for the look of everyone it sees without one - only
    people still in view, the nearest first, at most 30 at a time, anyone asked for in the last two seconds waiting
    their turn; someone who walked off before the answer came never holds the queue (once thirty such people piled up
    at the front, nobody new was ever asked for again and everyone met after a long walk stayed invisible); a null
    answer (not in the world) is asked again when they are seen again, an unanswered one after two seconds; a new world
    forgets everything; the looks of people long gone are trimmed (never those in view);
  * notices (ui.js): the same notice again while it is showing is one line with a count (x2, x3...) that moves to the
    bottom and stays up longer, not a column of copies; once it has gone, it starts afresh; at most seven lines.

    python tests/test_client_state.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# a stand-in for the 3D models (they need a canvas)
MODELS_STUB = r"""
import * as THREE from 'three';
export function makeItemMesh() { return new THREE.Group(); }
class Stub { constructor(s) { this.group = new THREE.Group(); this.coatKey = s && s.coat; this.sizeKey = (s && s.size) || 1; }
  update() {} setLight() {} dispose() { if (this.group.parent) this.group.parent.remove(this.group); } }
export class HumanModel extends Stub {}
export class CreatureModel extends Stub {}
export function setPersonOptions() {}
export function shadedMaterial() { return new THREE.MeshBasicMaterial(); }
"""

RUN_JS = r"""
let NOW = 0;                                  // the page's clock (s), driven here
Object.defineProperty(globalThis, 'performance', { value: { now: () => NOW * 1000 }, configurable: true, writable: true });
// ---- a small page: elements that know their parent, their children and whether they are on the page
class Node_ {}
globalThis.Node = Node_;
class Txt extends Node_ { constructor(t) { super(); this.t = t; this.parentNode = null; }
  get textContent() { return this.t; } remove() { if (this.parentNode) this.parentNode.removeChild(this); } }
class El extends Node_ {
  constructor(tag) { super(); this.tagName = tag; this.childNodes = []; this.parentNode = null; this.style = {}; this.className = ''; this.attrs = {}; }
  get children() { return this.childNodes.filter((c) => c instanceof El); }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); this.childNodes.push(c); c.parentNode = this; return c; }
  removeChild(c) { const i = this.childNodes.indexOf(c); if (i >= 0) this.childNodes.splice(i, 1); c.parentNode = null; return c; }
  replaceChildren(...k) { for (const c of [...this.childNodes]) this.removeChild(c); for (const c of k) this.appendChild(c); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  get isConnected() { let e = this; while (e.parentNode) e = e.parentNode; return e === PAGE; }
  set textContent(v) { for (const c of [...this.childNodes]) this.removeChild(c); this.appendChild(new Txt(String(v))); }
  get textContent() { return this.childNodes.map((c) => c.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; } addEventListener() {} removeEventListener() {} querySelectorAll() { return []; }
  getContext() { return { fillRect() {}, translate() {}, rotate() {}, strokeRect() {}, drawImage() {}, getImageData: () => ({ data: [] }), putImageData() {} }; }
}
const PAGE = new El('body');
globalThis.document = { createElement: (t) => new El(t), createTextNode: (t) => new Txt(t), getElementById: () => PAGE.appendChild(new El('div')),
  querySelectorAll: () => [], addEventListener() {}, body: PAGE };
globalThis.window = { innerWidth: 800, innerHeight: 600, addEventListener() {} };
// ---- timers on the page's clock
const timers = [];
globalThis.setTimeout = (fn, ms) => { const t = { fn, at: NOW + (ms || 0) / 1000, live: true }; timers.push(t); return t; };
globalThis.clearTimeout = (t) => { if (t) t.live = false; };
function advance(s) {
  const end = NOW + s;
  for (;;) {
    const due = timers.filter((t) => t.live && t.at <= end).sort((a, b) => a.at - b.at)[0];
    if (!due) break;
    NOW = due.at; due.live = false; due.fn();
  }
  NOW = end;
}

const THREE = await import('three');
const { Entities } = await import('./entities.mjs');
const { UI } = await import('./ui.mjs');
const out = {};

// ================================================================== people's looks
try {
  NOW = 10;
  const sent = [];
  const E = new Entities({ link: { send(m) { if (m.t === 'npc_app') sent.push({ at: NOW, ids: m.ids.slice() }); } },
    world: { lightAt: () => [15, 0], get: () => 0, getMeta: () => 0 }, env: { daylight: 1 }, settings: { gameplay: {} }, admin: { active: false } });
  E.labels = new El('div');
  const cam = new THREE.PerspectiveCamera(70, 1, 0.05, 300);
  cam.position.set(0, 61.6, 0); cam.updateMatrixWorld();
  let tick = 100;
  const npc = (id, x, z, v = 0) => ({ id, type: 'npc', p: [x, 60, z], yaw: 0, v });
  const snap = (list) => { tick += 2; E.onSnapshot({ tick, list }); };
  const frame = () => { NOW += 0.05; E.update(0.05, cam); };
  // forty people in view, listed farthest first; a request had just gone out, so the first ask waits for distances
  const crowd = Array.from({ length: 40 }, (_, i) => npc('a' + i, 2 + (39 - i) * 2, 0));   // a39 nearest (2 m) .. a0 (80 m)
  E.lastAppReq = NOW;
  snap(crowd); frame();
  NOW += 0.35; snap(crowd);
  const r1 = sent[0];
  out.first = r1 ? { n: r1.ids.length, nearest: r1.ids.every((id) => Number(id.slice(1)) >= 10) } : null;
  // 0.35 s on: the other ten (the thirty asked for wait their two seconds)
  NOW += 0.35; snap(crowd);
  const r2 = sent[1];
  out.second = r2 ? { n: r2.ids.length, rest: r2.ids.every((id) => Number(id.slice(1)) < 10) } : null;
  // nobody answers, and the forty walk off; five people further along come into view: asked for at once
  NOW += 0.35;
  const met = Array.from({ length: 5 }, (_, i) => npc('b' + i, -10 - i, 5));
  snap(met);
  const r3 = sent[2];
  out.afterWalk = { asked: r3 ? r3.ids.slice().sort() : null, waiting: E.pendingApp.size, stale: [...E.pendingApp].filter((id) => id[0] === 'a').length,
    askedMap: [...E.appAsked.keys()].filter((id) => id[0] === 'a').length };
  // an answer: a look for b0, null for b1 (not in the world any more); b2-b4 unanswered
  E.onApps({ b0: { skin: 'tan', hair: 'short' }, b1: null });
  out.answered = { b0: E.apps.has('b0'), b0pending: E.pendingApp.has('b0'), b1pending: E.pendingApp.has('b1') };
  const asked = (fn) => { const k = sent.length; fn(); return sent.length > k ? sent[sent.length - 1].ids.slice().sort() : null; };
  const t3 = NOW;
  out.again = asked(() => { NOW += 0.35; snap(met); });        // b1 seen again: asked again at once; b2-b4 wait their turn
  out.early = asked(() => { NOW = t3 + 1.8; snap(met); });     // (not yet two seconds since b2-b4 were asked for)
  out.retry = asked(() => { NOW = t3 + 2.1; snap(met); });     // two seconds on: b2-b4 asked again (b1, asked later, waits)
  // a person whose look changes (a new version in the snapshot) is asked for again
  E.onApps({ b1: { skin: 'pale' }, b2: { skin: 'dark' }, b3: { skin: 'tan' }, b4: { skin: 'tan' } });
  out.changed = asked(() => { NOW += 0.35; snap([npc('b0', -10, 5, 1), ...met.slice(1)]); });
  // a new world: nothing remembered
  E.clear();
  out.cleared = E.map.size + E.apps.size + E.pendingApp.size + E.appAsked.size + E.appVersion.size;
  // the looks of people long gone are trimmed - never those in view
  for (let k = 0; k < 850; k++) { E.apps.set('g' + k, { skin: 'x' }); E.appKeys.set('g' + k, 'x'); }
  NOW += 1; snap([npc('g3', 4, 4), npc('g849', 5, 5)]);
  E.onApps({});
  out.trimmed = { size: E.apps.size, kept: E.apps.has('g3') && E.apps.has('g849') };
} catch (e) { out.entitiesError = String(e.stack || e); }

// ================================================================== notices
try {
  NOW = 1000;
  const journal = [];
  const ui = new UI({ journal });
  ui.notes = PAGE.appendChild(new El('div'));
  const notes = () => ui.notes.children;
  const badge = (el) => el.children.find((c) => c.className === 'count');
  const textOf = (el) => el.childNodes.filter((c) => c instanceof Txt).map((c) => c.t).join('');
  ui.notify('warn', 'A rad hound bites you!');
  NOW += 0.3; ui.notify('warn', 'A rad hound bites you!');
  NOW += 0.3; ui.notify('warn', 'A rad hound bites you!');
  const one = notes();
  out.repeat = { lines: one.length, count: one[0] && badge(one[0]).textContent, shown: one[0] && badge(one[0]).style.display !== 'none',
    journal: journal.length, jtext: journal[0] && journal[0].text };
  ui.notify('info', 'Game saved.');
  NOW += 0.3; ui.notify('warn', 'A rad hound bites you!');
  const two = notes();
  out.moved = { lines: two.length, last: textOf(two[two.length - 1]), count: badge(two[two.length - 1]).textContent };
  // a repeat keeps it up: 5 s after the last bite it is still there, the save notice has faded and gone
  advance(5.0); ui.notify('warn', 'A rad hound bites you!');
  advance(1.6);
  out.keptUp = { lines: notes().length, text: notes()[0] && textOf(notes()[0]), opacity: notes()[0] && notes()[0].style.opacity };
  advance(7.0);
  out.gone = { lines: notes().length, live: ui._noteLive.size };
  ui.notify('warn', 'A rad hound bites you!');
  out.fresh = { lines: notes().length, hidden: badge(notes()[0]).style.display === 'none', journal: journal.length };
  // at most seven lines; one pushed off the top starts afresh when it comes again
  advance(10);
  for (let k = 0; k < 9; k++) ui.notify('info', 'Notice ' + k);
  const seven = notes().map(textOf);
  ui.notify('info', 'Notice 0');
  out.seven = { lines: seven.length, first: seven[0], again: notes().length, lastCount: badge(notes()[notes().length - 1]).style.display === 'none' };
} catch (e) { out.notesError = String(e.stack || e); }
console.log(JSON.stringify(out));
"""


def main():
    t0 = time.time()
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: nothing to run)")
        return 0
    tmp = tempfile.mkdtemp(prefix="client_state_")
    try:
        three = os.path.join(ROOT, "web", "lib", "three.module.min.js").replace("\\", "/")
        for name in sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "web", "js")) if f.endswith(".js")):
            with open(os.path.join(ROOT, "web", "js", name + ".js"), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            with open(os.path.join(tmp, name + ".mjs"), "w", encoding="utf-8") as f:
                f.write(txt.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "models.mjs"), "w", encoding="utf-8") as f:
            f.write(MODELS_STUB.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(RUN_JS.replace("import('three')", "import('file://%s')" % three))
        r = subprocess.run([node, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=120, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser code ran in Node (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if res.get("entitiesError"):
        check(False, "entities.js ran (%s)" % res["entitiesError"][:800])
    else:
        f1, f2, aw = res["first"], res["second"], res["afterWalk"]
        check(f1 is not None and f1["n"] == 30 and f1["nearest"],
              "forty people in view: the looks of thirty are asked for, the nearest first (%s)" % f1)
        check(f2 is not None and f2["n"] == 10 and f2["rest"], "... and the other ten a moment later (%s)" % f2)
        check(aw["asked"] == ["b0", "b1", "b2", "b3", "b4"] and aw["stale"] == 0 and aw["askedMap"] == 0,
              "the forty walk off unanswered and five people further along are asked for at once - nobody who left holds "
              "the queue (%s)" % aw)
        a = res["answered"]
        check(a["b0"] and not a["b0pending"] and not a["b1pending"], "an answer takes them off the queue, a look or null (%s)" % a)
        check(res["again"] == ["b1"], "someone answered with null and still in view is asked for again (%s)" % res["again"])
        check(res["early"] is None and res["retry"] == ["b2", "b3", "b4"],
              "an unanswered request is asked again after two seconds, not before (%s, then %s)" % (res["early"], res["retry"]))
        check(res["changed"] == ["b0"], "a person whose look changed is asked for again (%s)" % res["changed"])
        check(res["cleared"] == 0, "a new world forgets everyone, their looks and every question about them")
        tr = res["trimmed"]
        check(tr["size"] <= 600 and tr["kept"], "the looks of people long gone are trimmed, never those in view (%s)" % tr)

    if res.get("notesError"):
        check(False, "ui.js ran (%s)" % res["notesError"][:800])
    else:
        rp = res["repeat"]
        check(rp["lines"] == 1 and rp["count"] == "×3" and rp["shown"] and rp["journal"] == 1 and rp["jtext"].endswith("(×3)"),
              "the same notice three times is one line with a count (%s)" % rp)
        mv = res["moved"]
        check(mv["lines"] == 2 and mv["last"] == "A rad hound bites you!" and mv["count"] == "×4",
              "another notice beside it, and the repeated one moves to the bottom (%s)" % mv)
        ku = res["keptUp"]
        check(ku["lines"] == 1 and ku["text"] == "A rad hound bites you!" and ku["opacity"] == "1",
              "a repeat keeps it up while the others fade and go (%s)" % ku)
        check(res["gone"]["lines"] == 0 and res["gone"]["live"] == 0, "once quiet it goes (%s)" % res["gone"])
        fr = res["fresh"]
        check(fr["lines"] == 1 and fr["hidden"] and fr["journal"] == 3,
              "... and the same notice after that starts afresh, a new line in the journal too (%s)" % fr)
        sv = res["seven"]
        check(sv["lines"] == 7 and sv["first"] == "Notice 2" and sv["again"] == 7 and sv["lastCount"],
              "at most seven lines; one pushed off the top comes back as a new line (%s)" % sv)
    print(("\n%d FAILED" % len(FAILS) if FAILS else "\nALL OK") + " in %.0fs" % (time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
