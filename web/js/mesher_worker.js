// Chunk mesher (Web Worker): sky + block light flood fill, smooth lighting with ambient
// occlusion, and geometry for every block shape. Receives a padded volume (the chunk plus a
// border of PAD blocks from its neighbours) so light and face culling are seamless.
// Vertices also carry the biome look of their spot (grass, foliage and water tints blended across biome borders,
// how strongly the seasons shift them, how snow lies there) and whether the sky reaches them (no snow, wetness or
// rain look under a roof); and each chunk reports what in it gives off ambient particles or glows (emitters).
import { T, setup, collisionBoxes, visualBoxes, DIRS, signParts } from './shapes.js';
import { packBiomes, BIOME_STRIDE } from './biomes.js';
import { EK } from './emitters.js';

const H = 128;
let FACES = null;     // Uint16Array(n*6): layer per face [bottom, top, north, south, west, east]
let FRONT = null;     // Int32Array(n): front layer or -1
let COLOR = null;     // block base colours (for flowers)
let LEAVESMASK = null;
let EMIT = null;        // Uint8Array(n): what a block gives off (EK in emitters.js), 0 nothing
let EVERGREEN = null;   // Uint8Array(n): needle and palm foliage keeps its colour through the seasons
let COVERS = null;      // Uint8Array(n): blocks that keep rain and snow off what is under them (not thin layers)
const BIO = packBiomes();
const BS = BIOME_STRIDE;
const LEAF_EMITTERS = 40, GLOW_EMITTERS = 64;     // at most per chunk
const EVERGREEN_LEAVES = ['leaves_pine', 'leaves_spruce', 'leaves_redwood', 'leaves_palm', 'leaves_jungle'];

function buildTables() {
  const n = T.n;
  EMIT = new Uint8Array(n); EVERGREEN = new Uint8Array(n); COVERS = new Uint8Array(n);
  const named = { coffee_cup: EK.cup, stove: EK.kitchen, cooking_range: EK.kitchen, noodle_counter: EK.kitchen, espresso_machine: EK.kitchen,
    bakery_oven: EK.kitchen, chimney_top: EK.chimney, campfire: EK.campfire, brazier: EK.brazier, leaves_maple: EK.maple,
    leaves_golden: EK.golden, leaves_autumn: EK.autumn, leaves_blossom: EK.blossom, leaves_oak: EK.deciduous, leaves_birch: EK.deciduous,
    leaves_dark: EK.deciduous, leaves_acacia: EK.deciduous, leaves_willow: EK.deciduous };
  for (let i = 0; i < n; i++) {
    const name = T.name[i];
    if (named[name]) EMIT[i] = named[name];
    else if (T.light[i] >= 9 && !T.liquid[i]) EMIT[i] = EK.glow;
    if (EVERGREEN_LEAVES.includes(name)) EVERGREEN[i] = 1;
    const sh = T.shape[i];
    COVERS[i] = ((T.solid[i] && sh !== 'layer' && sh !== 'carpet') || T.liquid[i] || T.leaves[i]) ? 1 : 0;
  }
}

self.onmessage = (ev) => {
  const m = ev.data;
  if (m.type === 'init') {
    setup(m.blocks);
    buildTables();
    FACES = m.faces;
    FRONT = m.front;
    COLOR = m.colors;
    self.postMessage({ type: 'ready' });
    return;
  }
  if (m.type === 'mesh') {
    try {
      const out = meshChunk(m);
      const transfer = [];
      for (const k of ['opaque', 'cutout', 'blend']) if (out[k]) for (const a of Object.values(out[k])) if (a && a.buffer) transfer.push(a.buffer);
      transfer.push(out.light.buffer);
      if (out.emit) transfer.push(out.emit.buffer);
      self.postMessage(out, transfer);
    } catch (e) {
      self.postMessage({ type: 'error', key: m.key, error: String(e && e.stack || e) });
    }
  }
};

// ----------------------------------------------------------------------------- geometry builder
class Builder {
  constructor() {
    this.cap = 4096;
    this.n = 0;
    this.pos = new Int16Array(this.cap * 3);
    this.nor = new Int8Array(this.cap * 4);
    this.uv = new Uint8Array(this.cap * 2);
    this.layer = new Uint16Array(this.cap);
    this.tint = new Uint8Array(this.cap * 4);
    this.light = new Uint8Array(this.cap * 4);
    this.idx = new Uint32Array(this.cap * 1.5);
    this.ni = 0;
  }
  grow() {
    const c = this.cap * 2;
    const g = (a, k) => { const b = new a.constructor(c * k); b.set(a); return b; };
    this.pos = g(this.pos, 3); this.nor = g(this.nor, 4); this.uv = g(this.uv, 2); this.layer = g(this.layer, 1);
    this.tint = g(this.tint, 4); this.light = g(this.light, 4);
    const ni = new Uint32Array(c * 1.5); ni.set(this.idx); this.idx = ni;
    this.cap = c;
  }
  // corners: 4 x [x,y,z] in 1/16 units relative to the chunk; uvs 4 x [u,v] in pixels.  tint: [r,g,b(,a)] for the
  // whole quad or 4 x [r,g,b] per corner; lights: per corner [sky, block, ao | exposure << 2, snow byte];
  // season: per corner (or one) seasonal response 0..100, kept in the normal's 4th byte
  quad(cs, uvs, nx, ny, nz, layer, tint, flag, lights, flip, season) {
    if (this.n + 4 > this.cap) this.grow();
    const b = this.n;
    const per = Array.isArray(tint[0]);
    const sv = season === undefined ? 0 : season;
    for (let k = 0; k < 4; k++) {
      const i = b + k;
      this.pos[i * 3] = cs[k][0]; this.pos[i * 3 + 1] = cs[k][1]; this.pos[i * 3 + 2] = cs[k][2];
      this.nor[i * 4] = nx; this.nor[i * 4 + 1] = ny; this.nor[i * 4 + 2] = nz;
      this.nor[i * 4 + 3] = typeof sv === 'number' ? sv : sv[k];
      this.uv[i * 2] = uvs[k][0]; this.uv[i * 2 + 1] = uvs[k][1];
      this.layer[i] = layer;
      const t = per ? tint[k] : tint;
      this.tint[i * 4] = t[0]; this.tint[i * 4 + 1] = t[1]; this.tint[i * 4 + 2] = t[2]; this.tint[i * 4 + 3] = flag;
      const L = lights[k];
      this.light[i * 4] = L[0]; this.light[i * 4 + 1] = L[1]; this.light[i * 4 + 2] = L[2]; this.light[i * 4 + 3] = L[3] || 0;
    }
    this.n += 4;
    const ii = this.ni;
    if (flip) {
      this.idx[ii] = b + 1; this.idx[ii + 1] = b + 2; this.idx[ii + 2] = b + 3;
      this.idx[ii + 3] = b + 1; this.idx[ii + 4] = b + 3; this.idx[ii + 5] = b;
    } else {
      this.idx[ii] = b; this.idx[ii + 1] = b + 1; this.idx[ii + 2] = b + 2;
      this.idx[ii + 3] = b; this.idx[ii + 4] = b + 2; this.idx[ii + 5] = b + 3;
    }
    this.ni += 6;
  }
  result() {
    if (!this.n) return null;
    return {
      pos: this.pos.slice(0, this.n * 3), nor: this.nor.slice(0, this.n * 4), uv: this.uv.slice(0, this.n * 2),
      layer: this.layer.slice(0, this.n), tint: this.tint.slice(0, this.n * 4), light: this.light.slice(0, this.n * 4),
      idx: this.idx.slice(0, this.ni),
    };
  }
}

// ----------------------------------------------------------------------------- meshing
function meshChunk(m) {
  const P = m.pad, W = 16 + 2 * P;
  const ids = m.ids, meta = m.meta;
  const idx = (x, y, z) => (x * W + z) * H + y;
  const getId = (x, y, z) => (y < 0 || y >= H || x < 0 || z < 0 || x >= W || z >= W) ? (y < 0 ? 1 : 0) : ids[idx(x, y, z)];
  const N = W * W * H;
  const sky = new Uint8Array(N), blk = new Uint8Array(N);
  const opq = T.opaque, leaves = T.leaves, liquid = T.liquid;

  // ---- sky light: straight down, then flood
  let maxY = 0;
  for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
    let lvl = 15;
    const base = (x * W + z) * H;
    for (let y = H - 1; y >= 0; y--) {
      const id = ids[base + y];
      if (id) {
        if (y > maxY) maxY = y;
        if (opq[id]) { lvl = 0; }
        else if (leaves[id]) lvl = Math.max(0, lvl - 1);
        else if (liquid[id]) lvl = Math.max(0, lvl - 2);
      }
      if (lvl === 0) break;
      sky[base + y] = lvl;
    }
  }
  const q = new Int32Array(N * 2);
  let qh = 0, qt = 0;
  const top = Math.min(H - 1, maxY + 2);
  for (let x = 1; x < W - 1; x++) for (let z = 1; z < W - 1; z++) {
    const base = (x * W + z) * H;
    for (let y = 0; y <= top; y++) {
      const l = sky[base + y];
      if (l < 2) continue;
      // boundary: a horizontal/lower transparent neighbour darker than l-1
      const nb = [base + y - 1, base + W * H + y, base - W * H + y, base + H + y, base - H + y];
      for (const n of nb) {
        if (n >= 0 && n < N && sky[n] < l - 1 && !opq[ids[n]]) { q[qt++] = base + y; break; }
      }
    }
  }
  flood(sky, q, qh, qt);
  // ---- block light from emitters
  qt = 0;
  for (let i = 0; i < N; i++) {
    const id = ids[i];
    if (id && T.light[id]) { blk[i] = T.light[id]; q[qt++] = i; }
  }
  flood(blk, q, 0, qt);

  // ---- where the sky reaches: per padded column the height above the highest block that keeps rain and snow off
  // (solid blocks except thin layers, liquids, leaves).  A face is open to the sky when nothing covers its column above it.
  const cov = new Uint8Array(W * W);
  for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
    const base = (x * W + z) * H;
    for (let y = H - 1; y >= 0; y--) { const id = ids[base + y]; if (id && COVERS[id]) { cov[x * W + z] = y + 1; break; } }
  }
  const look = biomeTables(m.bio, P, W);
  const LC = look.corner, LK = look.col, NS = look.nosnow;
  // the snow byte of a column's faces: none at all where the column's own biome takes no snow (the blend would
  // otherwise carry a snowy neighbour's white a few blocks into a desert, where the server never lays snow)
  const snowAt = (tab, o, lx, lz) => (NS[(lx << 4) | lz] ? 0 : snowByte(tab, o));
  // a side face: own column open above the block (1) + the column in front of it open above the face (2)
  const sideOpen = (x, y, z, n) => (cov[x * W + z] <= y + 1 ? 1 : 0) + (cov[(x + n[0]) * W + z + n[2]] <= y + 1 ? 2 : 0);

  function flood(L, q, qh, qt) {
    const cap = q.length;
    while (qh !== qt) {
      const c = q[qh]; qh = (qh + 1) % cap;
      const l = L[c];
      if (l <= 1) continue;
      const y = c % H;
      const xz = (c - y) / H;
      const z = xz % W, x = (xz - z) / W;
      const tryN = (n) => {
        const id = ids[n];
        if (opq[id]) return;
        let cost = 1;
        if (leaves[id]) cost = 2; else if (liquid[id]) cost = 2;
        const v = l - cost;
        if (v > L[n]) { L[n] = v; q[qt] = n; qt = (qt + 1) % cap; }
      };
      if (y > 0) tryN(c - 1);
      if (y < H - 1) tryN(c + 1);
      if (x > 0) tryN(c - W * H);
      if (x < W - 1) tryN(c + W * H);
      if (z > 0) tryN(c - H);
      if (z < W - 1) tryN(c + H);
    }
  }

  const bOpaque = new Builder(), bCut = new Builder(), bBlend = new Builder();
  const pick = (id) => (T.pass[id] === 3 || T.liquid[id]) ? bBlend : T.pass[id] === 2 ? bCut : bOpaque;
  const tiles = m.tiles || {};
  const signs = m.signs || {};       // chunk index -> [lettering layer (-1: none yet), style, board layer (-1: its own)] (signs.js)

  const lightAt = (x, y, z) => {
    if (y >= H) return [15, 0];
    if (y < 0) return [0, 0];
    const i = idx(x, y, z);
    return [sky[i], blk[i]];
  };
  const isOpq = (x, y, z) => { const id = getId(x, y, z); return opq[id] === 1; };

  // smooth light + AO for a full face. o = outside cell, (ux,uy,uz) (vx,vy,vz) tangent axes, signs per corner
  const vertLight = (ox, oy, oz, ux, uy, uz, vx, vy, vz, su, sv) => {
    const c0 = lightAt(ox, oy, oz);
    const a = [ox + ux * su, oy + uy * su, oz + uz * su];
    const b = [ox + vx * sv, oy + vy * sv, oz + vz * sv];
    const c = [ox + ux * su + vx * sv, oy + uy * su + vy * sv, oz + uz * su + vz * sv];
    const s1 = isOpq(a[0], a[1], a[2]) ? 1 : 0, s2 = isOpq(b[0], b[1], b[2]) ? 1 : 0, sc = isOpq(c[0], c[1], c[2]) ? 1 : 0;
    let sumS = c0[0], sumB = c0[1], n = 1;
    if (!s1) { const l = lightAt(a[0], a[1], a[2]); sumS += l[0]; sumB += l[1]; n++; }
    if (!s2) { const l = lightAt(b[0], b[1], b[2]); sumS += l[0]; sumB += l[1]; n++; }
    if (!sc && !(s1 && s2)) { const l = lightAt(c[0], c[1], c[2]); sumS += l[0]; sumB += l[1]; n++; }
    const ao = (s1 && s2) ? 0 : 3 - (s1 + s2 + sc);
    return [Math.round(sumS / n * 16), Math.round(sumB / n * 16), ao];
  };

  // full cube faces: dir 0 bottom,1 top,2 north(-z),3 south(+z),4 west(-x),5 east(+x)
  const FD = [
    { n: [0, -1, 0], u: [1, 0, 0], v: [0, 0, 1] },
    { n: [0, 1, 0], u: [1, 0, 0], v: [0, 0, 1] },
    { n: [0, 0, -1], u: [1, 0, 0], v: [0, 1, 0] },
    { n: [0, 0, 1], u: [1, 0, 0], v: [0, 1, 0] },
    { n: [-1, 0, 0], u: [0, 0, 1], v: [0, 1, 0] },
    { n: [1, 0, 0], u: [0, 0, 1], v: [0, 1, 0] },
  ];

  function faceLayer(id, mt, f) {
    const sh = T.shape[id];
    let L = FACES[id * 6 + f];
    if (FRONT[id] >= 0 && f >= 2) {
      const facing = mt & 3;
      const fdir = [2, 5, 3, 4][facing]; // N->north face, E->east, S->south, W->west
      if (f === fdir) L = FRONT[id];
    }
    // logs / pipes lying on their side: rotate end textures
    if ((sh === 'cube' || sh === 'pipe') && (T.name[id].startsWith('log_') || sh === 'pipe')) {
      const ax = mt & 3;
      if (ax === 1) { if (f === 4 || f === 5) L = FACES[id * 6 + 1]; else L = FACES[id * 6 + 2]; }
      else if (ax === 2) { if (f === 2 || f === 3) L = FACES[id * 6 + 1]; else L = FACES[id * 6 + 2]; }
    }
    return L;
  }

  // what the shader does with a face (aTint.w): 0 plain, 1 grass top, 2 tinted foliage, 3 water, 4 tinted plant,
  // 5 flower (rgb = its colour), 6 glowing, 7 crop, 8 grass side (the green fringe takes the grass tint), 9 leaves
  // with their own colour (sway and snow caps, no tint), 10 a plant with its own colour (sways, no tint)
  function flagOf(id, f) {
    const tt = T.tint[id];
    if (tt === 1) return f === 1 ? 1 : (f >= 2 ? 8 : 0);
    if (tt === 2) return 2;
    if (tt === 3) return 3;
    if (T.leaves[id]) return 9;
    if (T.light[id] >= 10) return 6;
    return 0;
  }
  function tintOf(id, f) { return [128, 128, 128, flagOf(id, f)]; }

  // what gives off particles or glows: leaves only where they hang over open air (they fall from there), lamps
  // only where some side of them can be seen; both thinned out evenly to a few dozen per chunk
  const emit = [], leafC = [], glowC = [];
  function addEmitter(k, id, x, y, z, lx, lz) {
    if (k >= EK.maple && k <= EK.deciduous) { if (getId(x, y - 1, z) === 0) leafC.push(lx, y, lz, k, id); return; }
    if (k === EK.glow) {
      if (opq[getId(x + 1, y, z)] && opq[getId(x - 1, y, z)] && opq[getId(x, y + 1, z)] && opq[getId(x, y - 1, z)]
        && opq[getId(x, y, z + 1)] && opq[getId(x, y, z - 1)]) return;
      glowC.push(lx, y, lz, k, id);
      return;
    }
    emit.push(lx, y, lz, k, id);
  }
  const thin = (src, max) => {
    const n = src.length / 5;
    if (n <= max) { for (const v of src) emit.push(v); return; }
    for (let j = 0; j < max; j++) { const i = Math.floor((j + 0.5) * n / max) * 5; for (let k = 0; k < 5; k++) emit.push(src[i + k]); }
  };

  const x0 = P, x1 = P + 16;
  for (let x = x0; x < x1; x++) for (let z = x0; z < x1; z++) {
    const base = (x * W + z) * H;
    const lx = x - P, lz = z - P;
    for (let y = 0; y <= Math.min(H - 1, maxY); y++) {
      const id = ids[base + y];
      if (!id) continue;
      const sh = T.shape[id];
      const mt = meta[base + y];
      if (sh === 'none') continue;
      if (EMIT[id]) addEmitter(EMIT[id], id, x, y, z, lx, lz);
      if (sh === 'cube' || sh === 'station') {
        cube(id, mt, x, y, z, lx, lz);
      } else if (sh === 'liquid') {
        liquidBlock(id, mt, x, y, z, lx, lz);
      } else if (sh === 'cross' || sh === 'crop') {
        cross(id, mt, x, y, z, lx, lz);
      } else if (sh === 'torch' && (mt & 7) !== 4) {
        wallTorch(id, mt, x, y, z, lx, lz);
      } else if (sh === 'floodgate' && (mt & 4)) {
        const fr = 2 / 16;
        boxes(id, mt, x, y, z, lx, lz, [[0, 0, 0, fr, 1, 1], [1 - fr, 0, 0, 1, 1, 1], [fr, 1 - fr, 0, 1 - fr, 1, 1], [fr, 0, 0, 1 - fr, fr, 1]]);
      } else if (sh === 'lamp_post') {
        // a thin iron post; the top segment carries a glowing lantern head
        const top = getId(x, y + 1, z) !== id;
        const list = [[7 / 16, 0, 7 / 16, 9 / 16, top ? 0.62 : 1, 9 / 16]];
        if (top) {
          const lamp = FACES[id * 6 + 1];
          list.push([4.5 / 16, 0.62, 4.5 / 16, 11.5 / 16, 0.66, 11.5 / 16]);
          list.push([5 / 16, 0.66, 5 / 16, 11 / 16, 0.94, 11 / 16, { layer: lamp, flag: 6 }]);
          list.push([4 / 16, 0.94, 4 / 16, 12 / 16, 1.0, 12 / 16]);
        } else if (getId(x, y - 1, z) !== id) {
          list.push([6 / 16, 0, 6 / 16, 10 / 16, 0.12, 10 / 16]);
        }
        boxes(id, mt, x, y, z, lx, lz, list);
      } else if (sh === 'campfire') {
        // a ring of stones, two crossed logs and the fire: crossed glowing flame sheets over the embers
        const logs = { layer: FACES[id * 6 + 2], flag: 0 };     // the logs show bark on every side and do not glow
        boxes(id, mt, x, y, z, lx, lz, [[1 / 16, 0, 6 / 16, 15 / 16, 3 / 16, 10 / 16, logs], [6 / 16, 0, 1 / 16, 10 / 16, 3 / 16, 15 / 16, logs],
          [3 / 16, 3 / 16, 4 / 16, 13 / 16, 5 / 16, 6 / 16, logs], [3 / 16, 3 / 16, 10 / 16, 13 / 16, 5 / 16, 12 / 16, logs]]);
        flames(id, x, y, z, lx, lz, 0.85);
      } else if (sh === 'signal') {
        // a traffic light: a thin pole, and on the top segment a signal head whose face carries the lamps
        const top = getId(x, y + 1, z) !== id;
        const list = [[7 / 16, 0, 7 / 16, 9 / 16, top ? 0.32 : 1, 9 / 16]];
        if (top) list.push([5 / 16, 0.32, 5 / 16, 11 / 16, 1.0, 11 / 16, { layer: FACES[id * 6 + 1], front: true }]);
        else if (getId(x, y - 1, z) !== id) list.push([6 / 16, 0, 6 / 16, 10 / 16, 0.1, 10 / 16]);
        boxes(id, mt, x, y, z, lx, lz, list);
      } else if (sh === 'plate') {
        // the NPC Display Stand: an alloy plate, a raised inner deck, four glowing corner studs and a glowing central lens.
        // Every box names its layer, so the emitter pattern (the block's 'front' slot) shows only where it is named and
        // the facing logic never runs for it; the bottom - seen on glass, a slab, leaves or against a wall's side - is
        // the dark side texture
        const side = { layer: FACES[id * 6 + 2] }, top = { layer: FACES[id * 6 + 1] };
        const emit = { layer: FRONT[id] >= 0 ? FRONT[id] : FACES[id * 6 + 1], flag: 6 };
        boxes(id, mt, x, y, z, lx, lz, [
          [0, 0, 0, 1, 2 / 16, 1, side],
          [1 / 16, 2 / 16, 1 / 16, 15 / 16, 3 / 16, 15 / 16, top],
          [1 / 16, 3 / 16, 1 / 16, 3 / 16, 4 / 16, 3 / 16, emit], [13 / 16, 3 / 16, 1 / 16, 15 / 16, 4 / 16, 3 / 16, emit],
          [1 / 16, 3 / 16, 13 / 16, 3 / 16, 4 / 16, 15 / 16, emit], [13 / 16, 3 / 16, 13 / 16, 15 / 16, 4 / 16, 15 / 16, emit],
          [6 / 16, 3 / 16, 6 / 16, 10 / 16, 3.5 / 16, 10 / 16, emit],
        ]);
      } else if (sh === 'sign') {
        signBlock(id, mt, x, y, z, lx, lz);
      } else if (sh === 'gate' && (mt & 4)) {
        const ax = mt & 1;
        boxes(id, mt, x, y, z, lx, lz, ax ? [[6 / 16, 0, 0, 10 / 16, 1.5, 2 / 16], [6 / 16, 0, 14 / 16, 10 / 16, 1.5, 1]]
          : [[0, 0, 6 / 16, 2 / 16, 1.5, 10 / 16], [14 / 16, 0, 6 / 16, 1, 1.5, 10 / 16]]);
      } else {
        const nb = T.fenceLike[id] ? (dx, dz) => getId(x + dx, y, z + dz) : null;
        const bx = visualBoxes(id, mt, nb);
        if (bx && bx.length) boxes(id, mt, x, y, z, lx, lz, bx);
      }
    }
  }

  function cube(id, mt, x, y, z, lx, lz) {
    const b = pick(id);
    const cut = T.pass[id] === 2, bl = T.pass[id] === 3;
    for (let f = 0; f < 6; f++) {
      const d = FD[f];
      const nx = x + d.n[0], ny = y + d.n[1], nz = z + d.n[2];
      const nid = getId(nx, ny, nz);
      if (nid) {
        if (opq[nid]) continue;
        if ((cut || bl) && nid === id) continue;
        if (T.leaves[id] && T.leaves[nid]) continue;
      }
      if (ny >= H) { /* top of world: draw */ }
      emitFullFace(b, id, mt, f, x, y, z, lx, lz);
    }
  }

  function emitFullFace(b, id, mt, f, x, y, z, lx, lz, yTop = 1) {
    const d = FD[f];
    const ox = x + d.n[0], oy = y + d.n[1], oz = z + d.n[2];
    const lights = [];
    const cs = [];
    const uvs = [];
    // corner order around the face (counter-clockwise seen from outside)
    const corners = FACE_CORNERS[f];
    for (let k = 0; k < 4; k++) {
      const c = corners[k];
      const px = c[0], py = c[1] * yTop, pz = c[2];
      cs.push([(lx + px) * 16, Math.round((y + py) * 16), (lz + pz) * 16]);
      const su = c[3], sv = c[4];
      lights.push(vertLight(ox, oy, oz, d.u[0], d.u[1], d.u[2], d.v[0], d.v[1], d.v[2], su, sv));
      uvs.push(uvFor(f, px, py, pz));
    }
    const flip = (lights[0][2] + lights[2][2]) < (lights[1][2] + lights[3][2]);
    const flag = flagOf(id, f);
    const tints = [], seas = [];
    for (let k = 0; k < 4; k++) {
      const c = corners[k];
      const o = ((lx + c[0]) * 17 + (lz + c[2])) * BS;
      tints.push(tintFor(LC, o, flag));
      seas.push(seasonFor(LC, o, flag, id));
      // exposure: a top face is as open as the columns round its corner are (0..63); a side face carries whether its
      // own column is open above it (snow on top hangs over its edge) and whether the air in front of it is (rain
      // wets it): own + 2 * front
      let e;
      if (f === 1) {
        const X = x + c[0], Z = z + c[2], top = y + 1;
        e = Math.round(((cov[(X - 1) * W + Z - 1] <= top) + (cov[X * W + Z - 1] <= top) + (cov[(X - 1) * W + Z] <= top) + (cov[X * W + Z] <= top)) / 4 * 63);
      } else e = f === 0 ? 0 : sideOpen(x, y, z, d.n);
      const L = lights[k];
      lights[k] = [L[0], L[1], L[2] | (e << 2), snowAt(LC, o, lx, lz)];
    }
    b.quad(cs, rotUV(uvs, id, mt, f), d.n[0], d.n[1], d.n[2], faceLayer(id, mt, f), tints, flag, lights, flip, seas);
  }

  function rotUV(uvs, id, mt, f) {
    // beds: orient the pillow towards the head
    if (T.shape[id] === 'bed' && f === 1) {
      const facing = mt & 3, head = mt & 4;
      const out = uvs.map(([u, v]) => {
        let uu = u / 16, vv = v / 16;
        // rotate so that v=0 points along the facing direction
        let r;
        if (facing === 0) r = [uu, vv]; else if (facing === 2) r = [1 - uu, 1 - vv]; else if (facing === 1) r = [vv, 1 - uu]; else r = [1 - vv, uu];
        // head half uses the upper half of the texture, foot the lower half
        const vv2 = head ? r[1] * 0.5 : 0.5 + r[1] * 0.5;
        return [Math.round(r[0] * 16), Math.round(vv2 * 16)];
      });
      return out;
    }
    return uvs;
  }

  function uvFor(f, px, py, pz) {
    switch (f) {
      case 0: return [px * 16, (1 - pz) * 16];
      case 1: return [px * 16, pz * 16];
      case 2: return [(1 - px) * 16, (1 - py) * 16];
      case 3: return [px * 16, (1 - py) * 16];
      case 4: return [pz * 16, (1 - py) * 16];
      default: return [(1 - pz) * 16, (1 - py) * 16];
    }
  }

  // generic boxes (partial blocks). bx: [x0,y0,z0,x1,y1,z1] in block units (y can exceed 1 for fences)
  function boxes(id, mt, x, y, z, lx, lz, list) {
    const b = pick(id);
    const own = lightAt(x, y, z);
    const colO = (lx * 16 + lz) * BS;
    const isDoor = T.shape[id] === 'door';
    for (const bb of list) {
      const [ax, ay, az, bx, by, bz] = bb;
      const ov = bb[6] || null;
      for (let f = 0; f < 6; f++) {
        const d = FD[f];
        // is the face on the block boundary?
        const onB = (f === 0 && ay <= 0) || (f === 1 && by >= 1) || (f === 2 && az <= 0) || (f === 3 && bz >= 1) || (f === 4 && ax <= 0) || (f === 5 && bx >= 1);
        if (onB) {
          const nid = getId(x + d.n[0], y + d.n[1], z + d.n[2]);
          if (nid && opq[nid] && !(f === 1 && by > 1)) continue;
        }
        const L = onB ? lightAt(x + d.n[0], y + d.n[1], z + d.n[2]) : own;
        const e = f === 0 ? 0 : (f === 1 ? (cov[x * W + z] <= y + 1 ? 63 : 0) : sideOpen(x, y, z, d.n));
        const li = [Math.max(L[0], own[0]) * 16, Math.max(L[1], own[1]) * 16, 3 | (e << 2), snowAt(LK, colO, lx, lz)];
        const corners = FACE_CORNERS[f];
        const cs = [], uvs = [], lights = [];
        for (let k = 0; k < 4; k++) {
          const c = corners[k];
          const px = c[0] ? bx : ax, py = c[1] ? by : ay, pz = c[2] ? bz : az;
          cs.push([Math.round((lx + px) * 16), Math.round((y + py) * 16), Math.round((lz + pz) * 16)]);
          uvs.push(uvFor(f, px - Math.floor(px === 1 ? 0 : px), py > 1 ? py - 1 : py, pz).map((v) => Math.max(0, Math.min(16, Math.round(v)))));
          lights.push(li);
        }
        if (ov && ov.sign) {
          // a sign with lettering: the board's material (its own, or a stone tablet) in the style's paint (flag 12); the
          // faces that carry the lettering (flag 11) hold its layer of the lettering atlas in the tint's red and green, and
          // corner by corner where in the lettering they are (blue bit 0: right, bit 1: bottom - uvFor runs u to the
          // reader's right and v down on every face) with the style above those bits
          const s = ov.sign, st = s[1] << 2, lay = s[2] >= 0 ? s[2] : faceLayer(id, mt, f);
          if (s[0] >= 0 && ov.text.includes(f)) {
            let u0 = 99, v0 = 99;
            for (const q of uvs) { if (q[0] < u0) u0 = q[0]; if (q[1] < v0) v0 = q[1]; }
            const tints = uvs.map((q) => [s[0] & 255, s[0] >> 8, st | (q[0] > u0 ? 1 : 0) | (q[1] > v0 ? 2 : 0)]);
            b.quad(cs, uvs, d.n[0], d.n[1], d.n[2], lay, tints, 11, lights, false, 0);
          } else b.quad(cs, uvs, d.n[0], d.n[1], d.n[2], lay, [0, 0, st], 12, lights, false, 0);
          continue;
        }
        let layer = faceLayer(id, mt, f);
        if (isDoor && (mt & 16)) layer = FACES[id * 6 + 1] !== FACES[id * 6 + 2] ? FACES[id * 6 + 1] : layer;
        if (isDoor && f <= 1) layer = FACES[id * 6 + 2];
        let tint = tintOf(id, f);
        if (ov) {
          if (ov.layer !== undefined) layer = ov.layer;
          if (ov.flag !== undefined) tint = [255, 255, 255, ov.flag];
          // the face toward the block's facing shows its front texture, glowing (signal lamps)
          if (ov.front && FRONT[id] >= 0 && f === [2, 5, 3, 4][mt & 3]) { layer = FRONT[id]; tint = [255, 255, 255, 6]; }
        }
        else if (T.shape[id] === 'lamp_post') tint = [255, 255, 255, 0];
        const fl = tint[3];
        b.quad(cs, rotUV(uvs, id, mt, f), d.n[0], d.n[1], d.n[2], layer, fl === 5 || fl === 6 ? tint : tintFor(LK, colO, fl), fl, lights, false,
          seasonFor(LK, colO, fl, id));
      }
    }
  }

  // a sign: its board and its post or cords (shapes.js signParts); one with lettering has an entry in m.signs - only the
  // board carries the lettering, the post and cords take the style's paint
  function signBlock(id, mt, x, y, z, lx, lz) {
    const sp = signParts(mt);
    const s = signs[String(((lx << 4) | lz) * H + y)];
    boxes(id, mt, x, y, z, lx, lz, [sp.board.concat([s ? { sign: s, text: sp.text } : null]),
      ...sp.parts.map((bx) => bx.concat([s ? { sign: s, text: [] } : null]))]);
  }

  function wallTorch(id, mt, x, y, z, lx, lz) {
    const f = mt & 3;
    const [dx, dz] = DIRS[f];
    // the wall is behind (opposite of the facing direction)
    const cx = 0.5 - dx * 0.36, cz = 0.5 - dz * 0.36;
    boxes(id, mt, x, y, z, lx, lz, [[cx - 1 / 16, 3 / 16, cz - 1 / 16, cx + 1 / 16, 13 / 16, cz + 1 / 16]]);
  }

  function cross(id, mt, x, y, z, lx, lz) {
    const b = bCut;
    const L = lightAt(x, y, z);
    const colO = (lx * 16 + lz) * BS;
    const li = [L[0] * 16, L[1] * 16, 3 | ((cov[x * W + z] <= y + 1 ? 3 : 0) << 2), snowAt(LK, colO, lx, lz)];     // (upright quads: side-face bits)
    const layer = FACES[id * 6 + 2];
    let tint = [255, 255, 255, T.tint[id] === 1 || T.tint[id] === 2 ? 4 : 10];
    const name = T.name[id];
    let hgt = 1;
    if (T.shape[id] === 'crop') { hgt = 0.3 + 0.7 * ((mt & 7) / 7); tint = [255, 255, 255, 7]; }
    if (name === 'flower') {
      const key = String(((lx << 4) | lz) * H + y);
      let col = tiles[key];
      if (!col) col = hsv(((mt & 63) / 64), 0.75, 0.95);
      tint = [col[0], col[1], col[2], 5];
    }
    if (T.tint[id] === 1) tint = [255, 255, 255, 4];
    if (T.light[id] >= 8) tint = [255, 255, 255, 6];
    const fl = tint[3];
    const sea = seasonFor(LK, colO, fl, id);
    if (fl === 4 || fl === 7) { const g = tintFor(LK, colO, fl); tint = [g[0], g[1], g[2], fl]; }
    const Y0 = y * 16, Y1 = Math.round((y + hgt) * 16);
    const quads = T.shape[id] === 'crop'
      ? [[[4, 0], [4, 16]], [[12, 0], [12, 16]], [[0, 4], [16, 4]], [[0, 12], [16, 12]]].map(([a, bq]) => [a, bq])
      : [[[1, 1], [15, 15]], [[1, 15], [15, 1]]];
    // a little random offset so fields do not look like grids
    const ox = T.shape[id] === 'crop' ? 0 : Math.round((hash(lx, y, lz) - 0.5) * 4);
    const oz = T.shape[id] === 'crop' ? 0 : Math.round((hash(lz, y, lx + 7) - 0.5) * 4);
    for (const [p0, p1] of quads) {
      const ax = lx * 16 + p0[0] + ox, az = lz * 16 + p0[1] + oz, bx = lx * 16 + p1[0] + ox, bz = lz * 16 + p1[1] + oz;
      const cs = [[ax, Y0, az], [bx, Y0, bz], [bx, Y1, bz], [ax, Y1, az]];
      const vTop = Math.round((1 - hgt) * 16);
      const uvs = [[0, 16], [16, 16], [16, vTop], [0, vTop]];
      const nx = Math.sign(bz - az), nz = -Math.sign(bx - ax);
      b.quad(cs, uvs, nx, 0, nz, layer, tint, tint[3], [li, li, li, li], false, sea);
      b.quad([cs[1], cs[0], cs[3], cs[2]], [uvs[1], uvs[0], uvs[3], uvs[2]], -nx, 0, -nz, layer, tint, tint[3], [li, li, li, li], false, sea);
    }
  }

  // flame sheets of a fire: two crossed quads with the block's top texture, drawn at full brightness
  function flames(id, x, y, z, lx, lz, hgt) {
    const b = bCut;
    const L = lightAt(x, y, z);
    const li = [L[0] * 16, Math.max(L[1], 14) * 16, 3];
    const layer = FACES[id * 6 + 1];
    const tint = [255, 255, 255, 6];
    const Y0 = y * 16 + 2, Y1 = Math.round((y + hgt) * 16);
    for (const [p0, p1] of [[[3, 3], [13, 13]], [[3, 13], [13, 3]]]) {
      const ax = lx * 16 + p0[0], az = lz * 16 + p0[1], bx = lx * 16 + p1[0], bz = lz * 16 + p1[1];
      const cs = [[ax, Y0, az], [bx, Y0, bz], [bx, Y1, bz], [ax, Y1, az]];
      const uvs = [[0, 16], [16, 16], [16, 0], [0, 0]];
      const nx = Math.sign(bz - az), nz = -Math.sign(bx - ax);
      b.quad(cs, uvs, nx, 0, nz, layer, tint, 6, [li, li, li, li], false);
      b.quad([cs[1], cs[0], cs[3], cs[2]], [uvs[1], uvs[0], uvs[3], uvs[2]], -nx, 0, -nz, layer, tint, 6, [li, li, li, li], false);
    }
  }

  function liquidBlock(id, mt, x, y, z, lx, lz) {
    const b = bBlend;
    const lvl = mt & 7;
    const above = getId(x, y + 1, z);
    const full = above === id;
    const h = full ? 1 : (lvl === 0 ? 14 / 16 : Math.max(2 / 16, (14 - lvl * 1.6) / 16));
    const colO = (lx * 16 + lz) * BS;
    let tint = [255, 255, 255, 6];
    if (T.tint[id] === 3) { const wt = tintFor(LK, colO, 3); tint = [wt[0], wt[1], wt[2], 3]; }
    const sb = snowAt(LK, colO, lx, lz);
    for (let f = 0; f < 6; f++) {
      const d = FD[f];
      const nid = getId(x + d.n[0], y + d.n[1], z + d.n[2]);
      if (f === 1) { if (full) continue; }
      else if (nid === id || opq[nid]) continue;
      const L = lightAt(x + d.n[0], y + d.n[1], z + d.n[2]);
      const own = lightAt(x, y, z);
      const li = [Math.max(L[0], own[0]) * 16, Math.max(L[1], own[1]) * 16, 3 | ((f === 1 && cov[x * W + z] <= y + 1 ? 63 : 0) << 2), sb];
      const corners = FACE_CORNERS[f];
      const cs = [], uvs = [];
      for (let k = 0; k < 4; k++) {
        const c = corners[k];
        const py = c[1] ? h : 0;
        cs.push([(lx + c[0]) * 16, Math.round((y + py) * 16), (lz + c[2]) * 16]);
        uvs.push(uvFor(f, c[0], py, c[2]).map((v) => Math.max(0, Math.min(16, Math.round(v)))));
      }
      b.quad(cs, uvs, d.n[0], d.n[1], d.n[2], FACES[id * 6 + f], tint, tint[3], [li, li, li, li], false);
      if (f === 1) {
        // underside of the surface, visible from below the water
        b.quad([cs[3], cs[2], cs[1], cs[0]], [uvs[3], uvs[2], uvs[1], uvs[0]], 0, -1, 0, FACES[id * 6 + f], tint, tint[3], [li, li, li, li], false);
      }
    }
  }

  // light map of the chunk itself for entity lighting: sky<<4 | block
  const light = new Uint8Array(16 * 16 * H);
  for (let lx = 0; lx < 16; lx++) for (let lz = 0; lz < 16; lz++) {
    const src = ((lx + P) * W + (lz + P)) * H, dst = ((lx << 4) | lz) * H;
    for (let y = 0; y < H; y++) light[dst + y] = (sky[src + y] << 4) | blk[src + y];
  }
  thin(leafC, LEAF_EMITTERS);
  thin(glowC, GLOW_EMITTERS);
  return { type: 'mesh', key: m.key, cx: m.cx, cz: m.cz, version: m.version, opaque: bOpaque.result(), cutout: bCut.result(), blend: bBlend.result(), light,
    emit: new Int16Array(emit) };
}

// ----------------------------------------------------------------------------- biome look
// The biome values (biomes.js) of every corner (17 x 17) and column (16 x 16) of the chunk, blended over an 8 x 8
// box of columns so tints, seasons and snow fade smoothly across biome borders.  bio: the padded window's biome
// ids (255 where unknown: the nearest column of the chunk itself stands in).  nosnow: the chunk's columns whose
// own biome takes no snow at all.
function biomeTables(bio, P, W) {
  const S = BS, R = 4, W1 = W + 1;
  const id = new Uint8Array(W * W);
  for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
    let v = bio ? bio[x * W + z] : 4;
    if (v === 255 && bio) {
      const cx = Math.min(P + 15, Math.max(P, x)), cz = Math.min(P + 15, Math.max(P, z));
      v = bio[cx * W + cz];
    }
    id[x * W + z] = v === 255 ? 4 : v;
  }
  // summed-area table of every value over the window
  const sat = new Float32Array(W1 * W1 * S);
  for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
    const o = id[x * W + z] * S;
    const i = ((x + 1) * W1 + z + 1) * S, a = (x * W1 + z + 1) * S, b = ((x + 1) * W1 + z) * S, c = (x * W1 + z) * S;
    for (let k = 0; k < S; k++) sat[i + k] = BIO[o + k] + sat[a + k] + sat[b + k] - sat[c + k];
  }
  const corner = new Float32Array(17 * 17 * S), col = new Float32Array(16 * 16 * S);
  const n = 4 * R * R;
  for (let cx = 0; cx <= 16; cx++) for (let cz = 0; cz <= 16; cz++) {
    const x0 = P + cx - R, z0 = P + cz - R, x1 = P + cx + R, z1 = P + cz + R;
    const A = (x1 * W1 + z1) * S, B = (x0 * W1 + z1) * S, C = (x1 * W1 + z0) * S, D = (x0 * W1 + z0) * S, o = (cx * 17 + cz) * S;
    for (let k = 0; k < S; k++) corner[o + k] = (sat[A + k] - sat[B + k] - sat[C + k] + sat[D + k]) / n;
  }
  for (let lx = 0; lx < 16; lx++) for (let lz = 0; lz < 16; lz++) {
    const o = (lx * 16 + lz) * S, a = (lx * 17 + lz) * S, b = ((lx + 1) * 17 + lz) * S, c = (lx * 17 + lz + 1) * S, d = ((lx + 1) * 17 + lz + 1) * S;
    for (let k = 0; k < S; k++) col[o + k] = (corner[a + k] + corner[b + k] + corner[c + k] + corner[d + k]) * 0.25;
  }
  // the chunk's columns whose own biome never takes snow
  const nosnow = new Uint8Array(256);
  for (let lx = 0; lx < 16; lx++) for (let lz = 0; lz < 16; lz++) nosnow[(lx << 4) | lz] = BIO[id[(P + lx) * W + P + lz] * S + 11] === 0 ? 1 : 0;
  return { corner, col, nosnow };
}

// rgb tint multiplier (1.0 = 128) of a face with this flag at table offset o: grass for grass, plants and crops,
// foliage for leaves, water for water
function tintFor(tab, o, flag) {
  let k = -1;
  if (flag === 1 || flag === 4 || flag === 7 || flag === 8) k = 0;
  else if (flag === 2) k = 3;
  else if (flag === 3) k = 6;
  if (k < 0) return [128, 128, 128];
  return [Math.min(255, Math.round(tab[o + k] * 128)), Math.min(255, Math.round(tab[o + k + 1] * 128)), Math.min(255, Math.round(tab[o + k + 2] * 128))];
}
// how strongly the seasons recolour it (0..100): needles and palms hardly at all
function seasonFor(tab, o, flag, id) {
  if (flag === 1 || flag === 4 || flag === 7 || flag === 8) return Math.round(tab[o + 9] * 100);
  if (flag === 2) return Math.round(tab[o + 10] * (EVERGREEN[id] ? 25 : 100));
  return 0;
}
// snow factor (5 bits, /16), lasting snow (2 bits, /3) and lasting snow up high (1 bit)
function snowByte(tab, o) {
  return Math.min(31, Math.round(tab[o + 11] * 16)) | (Math.round(Math.min(1, tab[o + 12]) * 3) << 5) | (tab[o + 13] >= 0.5 ? 128 : 0);
}

// corners per face: [x, y, z, su, sv] with su/sv = sign along the face's u/v axis for AO sampling
// order is counter-clockwise when looking at the face from outside
const FACE_CORNERS = [
  [[0, 0, 1, -1, 1], [0, 0, 0, -1, -1], [1, 0, 0, 1, -1], [1, 0, 1, 1, 1]],          // bottom (-y)
  [[0, 1, 0, -1, -1], [0, 1, 1, -1, 1], [1, 1, 1, 1, 1], [1, 1, 0, 1, -1]],          // top (+y)
  [[1, 0, 0, 1, -1], [0, 0, 0, -1, -1], [0, 1, 0, -1, 1], [1, 1, 0, 1, 1]],          // north (-z)
  [[0, 0, 1, -1, -1], [1, 0, 1, 1, -1], [1, 1, 1, 1, 1], [0, 1, 1, -1, 1]],          // south (+z)
  [[0, 0, 0, -1, -1], [0, 0, 1, 1, -1], [0, 1, 1, 1, 1], [0, 1, 0, -1, 1]],          // west (-x)
  [[1, 0, 1, 1, -1], [1, 0, 0, -1, -1], [1, 1, 0, -1, 1], [1, 1, 1, 1, 1]],          // east (+x)
];

function hash(x, y, z) {
  let h = (x * 374761393 + y * 668265263 + z * 2147483647) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

function hsv(h, s, v) {
  const i = Math.floor(h * 6), f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  const m = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][((i % 6) + 6) % 6];
  return [m[0] * 255 | 0, m[1] * 255 | 0, m[2] * 255 | 0];
}
