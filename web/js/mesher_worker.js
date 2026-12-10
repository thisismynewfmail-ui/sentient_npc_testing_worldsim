// Chunk mesher (Web Worker): sky + block light flood fill, smooth lighting with ambient
// occlusion, and geometry for every block shape. Receives a padded volume (the chunk plus a
// border of PAD blocks from its neighbours) so light and face culling are seamless.
import { T, setup, collisionBoxes, visualBoxes, DIRS } from './shapes.js';

const H = 128;
let FACES = null;     // Uint16Array(n*6): layer per face [bottom, top, north, south, west, east]
let FRONT = null;     // Int32Array(n): front layer or -1
let COLOR = null;     // block base colours (for flowers)
let LEAVESMASK = null;

self.onmessage = (ev) => {
  const m = ev.data;
  if (m.type === 'init') {
    setup(m.blocks);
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
  // corners: 4 x [x,y,z] in 1/16 units relative to the chunk; uvs 4 x [u,v] in pixels
  quad(cs, uvs, nx, ny, nz, layer, tint, flag, lights, flip) {
    if (this.n + 4 > this.cap) this.grow();
    const b = this.n;
    for (let k = 0; k < 4; k++) {
      const i = b + k;
      this.pos[i * 3] = cs[k][0]; this.pos[i * 3 + 1] = cs[k][1]; this.pos[i * 3 + 2] = cs[k][2];
      this.nor[i * 4] = nx; this.nor[i * 4 + 1] = ny; this.nor[i * 4 + 2] = nz;
      this.uv[i * 2] = uvs[k][0]; this.uv[i * 2 + 1] = uvs[k][1];
      this.layer[i] = layer;
      this.tint[i * 4] = tint[0]; this.tint[i * 4 + 1] = tint[1]; this.tint[i * 4 + 2] = tint[2]; this.tint[i * 4 + 3] = flag;
      const L = lights[k];
      this.light[i * 4] = L[0]; this.light[i * 4 + 1] = L[1]; this.light[i * 4 + 2] = L[2];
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

  function tintOf(id, f, wx, wy, wz, li) {
    const tt = T.tint[id];
    if (tt === 1) return f === 1 ? [255, 255, 255, 1] : [255, 255, 255, 0];
    if (tt === 2) return [255, 255, 255, 2];
    if (tt === 3) return [255, 255, 255, 3];
    if (T.light[id] >= 10) return [255, 255, 255, 6];
    return [255, 255, 255, 0];
  }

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
    b.quad(cs, rotUV(uvs, id, mt, f), d.n[0], d.n[1], d.n[2], faceLayer(id, mt, f), tintOf(id, f), tintOf(id, f)[3], lights, flip);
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
        const li = [Math.max(L[0], own[0]) * 16, Math.max(L[1], own[1]) * 16, 3];
        const corners = FACE_CORNERS[f];
        const cs = [], uvs = [], lights = [];
        for (let k = 0; k < 4; k++) {
          const c = corners[k];
          const px = c[0] ? bx : ax, py = c[1] ? by : ay, pz = c[2] ? bz : az;
          cs.push([Math.round((lx + px) * 16), Math.round((y + py) * 16), Math.round((lz + pz) * 16)]);
          uvs.push(uvFor(f, px - Math.floor(px === 1 ? 0 : px), py > 1 ? py - 1 : py, pz).map((v) => Math.max(0, Math.min(16, Math.round(v)))));
          lights.push(li);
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
        b.quad(cs, rotUV(uvs, id, mt, f), d.n[0], d.n[1], d.n[2], layer, tint, tint[3], lights, false);
      }
    }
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
    const li = [L[0] * 16, L[1] * 16, 3];
    const layer = FACES[id * 6 + 2];
    let tint = [255, 255, 255, 4];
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
      b.quad(cs, uvs, nx, 0, nz, layer, tint, tint[3], [li, li, li, li], false);
      b.quad([cs[1], cs[0], cs[3], cs[2]], [uvs[1], uvs[0], uvs[3], uvs[2]], -nx, 0, -nz, layer, tint, tint[3], [li, li, li, li], false);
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
    const tint = T.tint[id] === 3 ? [255, 255, 255, 3] : [255, 255, 255, 6];
    for (let f = 0; f < 6; f++) {
      const d = FD[f];
      const nid = getId(x + d.n[0], y + d.n[1], z + d.n[2]);
      if (f === 1) { if (full) continue; }
      else if (nid === id || opq[nid]) continue;
      const L = lightAt(x + d.n[0], y + d.n[1], z + d.n[2]);
      const own = lightAt(x, y, z);
      const li = [Math.max(L[0], own[0]) * 16, Math.max(L[1], own[1]) * 16, 3];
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
  return { type: 'mesh', key: m.key, cx: m.cx, cz: m.cz, version: m.version, opaque: bOpaque.result(), cutout: bCut.result(), blend: bBlend.result(), light };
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
