// Block shapes shared by the physics (main thread) and the mesher (worker).
// collisionBoxes() mirrors sentient/world/blocks.py collision_boxes() exactly, so the
// first-person controller collides like the server and NPCs do.

export const N = 0, E = 1, S = 2, W = 3;
export const DIRS = [[0, -1], [1, 0], [0, 1], [-1, 0]];
export const PANEL = 3 / 16;

// tables filled by setup(): indexed by block id
export const T = {
  n: 0, shape: [], solid: null, opaque: null, light: null, pass: null, fenceLike: null, liquid: null, replaceable: null,
  climb: null, leaves: null, name: [], tint: null, station: null, furniture: [], cross: null,
};

export function setup(blocks) {
  const n = blocks.length;
  T.n = n;
  T.shape = blocks.map((b) => b.shape);
  T.name = blocks.map((b) => b.name);
  T.furniture = blocks.map((b) => b.furniture);
  T.solid = new Uint8Array(n); T.opaque = new Uint8Array(n); T.light = new Uint8Array(n); T.pass = new Uint8Array(n);
  T.fenceLike = new Uint8Array(n); T.liquid = new Uint8Array(n); T.replaceable = new Uint8Array(n); T.climb = new Uint8Array(n);
  T.leaves = new Uint8Array(n); T.tint = new Uint8Array(n); T.station = new Uint8Array(n); T.cross = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const b = blocks[i];
    T.solid[i] = b.solid ? 1 : 0;
    T.opaque[i] = b.opaque ? 1 : 0;
    T.light[i] = b.light || 0;
    T.pass[i] = b.pass === 'opaque' ? 1 : b.pass === 'cutout' ? 2 : b.pass === 'blend' ? 3 : 0;
    T.fenceLike[i] = ['fence', 'wall', 'pane', 'gate'].includes(b.shape) ? 1 : 0;
    T.liquid[i] = b.shape === 'liquid' ? 1 : 0;
    T.replaceable[i] = b.replaceable ? 1 : 0;
    T.climb[i] = b.climb ? 1 : 0;
    T.leaves[i] = (b.tags || []).includes('leaves') ? 1 : 0;
    T.tint[i] = b.tint === 'grass' ? 1 : b.tint === 'foliage' ? 2 : b.tint === 'water' ? 3 : 0;
    T.station[i] = b.station ? 1 : 0;
    T.cross[i] = ['cross', 'crop'].includes(b.shape) ? 1 : 0;
  }
}

function sideBox(side, thick) {
  if (side === N) return [0, 0, 0, 1, 1, thick];
  if (side === S) return [0, 0, 1 - thick, 1, 1, 1];
  if (side === E) return [1 - thick, 0, 0, 1, 1, 1];
  return [0, 0, 0, thick, 1, 1];
}

export function connects(nid) {
  if (nid <= 0 || nid >= T.n) return false;
  if (T.fenceLike[nid]) return true;
  return T.opaque[nid] && (T.shape[nid] === 'cube' || T.shape[nid] === 'station');
}

const FULL = [[0, 0, 0, 1, 1, 1]];
const cache = new Map();

// nb(dx, dz) -> neighbour block id at the same y (fence connections)
export function collisionBoxes(id, meta, nb) {
  if (!T.solid[id]) return [];
  const sh = T.shape[id];
  if (sh === 'cube' || sh === 'station') return FULL;
  if (T.fenceLike[id] && sh !== 'gate') return fenceBoxes(id, sh, nb);
  const key = id * 256 + (meta & 255);
  let r = cache.get(key);
  if (r) return r;
  r = computeBoxes(id, sh, meta);
  cache.set(key, r);
  return r;
}

function fenceBoxes(id, sh, nb) {
  let a, b, hh;
  if (sh === 'fence') { a = 6 / 16; b = 10 / 16; hh = 1.5; }
  else if (sh === 'wall') { a = 4 / 16; b = 12 / 16; hh = 1.5; }
  else { a = 7 / 16; b = 9 / 16; hh = 1.0; }
  const boxes = [[a, 0, a, b, hh, b]];
  if (nb) {
    if (connects(nb(0, -1))) boxes.push([a, 0, 0, b, hh, a]);
    if (connects(nb(0, 1))) boxes.push([a, 0, b, b, hh, 1]);
    if (connects(nb(1, 0))) boxes.push([b, 0, a, 1, hh, b]);
    if (connects(nb(-1, 0))) boxes.push([0, 0, a, a, hh, b]);
  }
  return boxes;
}

function computeBoxes(id, sh, meta) {
  switch (sh) {
    case 'slab': return (meta & 1) ? [[0, 0.5, 0, 1, 1, 1]] : [[0, 0, 0, 1, 0.5, 1]];
    case 'stairs': {
      const f = meta & 3, up = meta & 4;
      const y0 = up ? 0.5 : 0, y1 = up ? 1 : 0.5, sy0 = up ? 0 : 0.5, sy1 = up ? 0.5 : 1;
      const base = [0, y0, 0, 1, y1, 1];
      let step;
      if (f === N) step = [0, sy0, 0, 1, sy1, 0.5];
      else if (f === S) step = [0, sy0, 0.5, 1, sy1, 1];
      else if (f === E) step = [0.5, sy0, 0, 1, sy1, 1];
      else step = [0, sy0, 0, 0.5, sy1, 1];
      return [base, step];
    }
    case 'farmland': return [[0, 0, 0, 1, 15 / 16, 1]];
    case 'carpet': return [[0, 0, 0, 1, 1 / 16, 1]];
    case 'plate': return [[0, 0, 0, 1, 3 / 16, 1]];               // the NPC Display Stand (blocks.py: the same box)
    case 'layer': { const hh = (meta & 7) / 8; return hh <= 0 ? [] : [[0, 0, 0, 1, hh, 1]]; }
    case 'bed': return [[0, 0, 0, 1, 9 / 16, 1]];
    case 'chest': return [[1 / 16, 0, 1 / 16, 15 / 16, 14 / 16, 15 / 16]];
    case 'table': {
      const t = 2 / 16;
      return [[0, 13 / 16, 0, 1, 1, 1], [0, 0, 0, t, 13 / 16, t], [1 - t, 0, 0, 1, 13 / 16, t], [0, 0, 1 - t, t, 13 / 16, 1], [1 - t, 0, 1 - t, 1, 13 / 16, 1]];
    }
    case 'chair': case 'pew': case 'sofa': {
      const f = meta & 3;
      const seat = sh === 'chair' ? [1 / 16, 0, 1 / 16, 15 / 16, 0.5, 15 / 16] : [0, 0, 0, 1, 0.5, 1];
      const bx = sideBox((f + 2) % 4, 3 / 16);
      const back = [bx[0], 0.5, bx[2], bx[3], sh !== 'sofa' ? 1.0 : 0.875, bx[5]];
      return [seat, back];
    }
    case 'stool': return [[3 / 16, 0, 3 / 16, 13 / 16, 10 / 16, 13 / 16]];
    case 'bench': return [[0, 0, 2 / 16, 1, 0.5, 14 / 16]];
    case 'toilet': return [[3 / 16, 0, 3 / 16, 13 / 16, 12 / 16, 13 / 16]];
    case 'bathtub': return [[0, 0, 0, 1, 10 / 16, 1]];
    case 'cactus': return [[1 / 16, 0, 1 / 16, 15 / 16, 1, 15 / 16]];
    case 'lamp_post': case 'pole': case 'signal': return [[6 / 16, 0, 6 / 16, 10 / 16, 1, 10 / 16]];
    case 'brazier': case 'campfire': return [[2 / 16, 0, 2 / 16, 14 / 16, 12 / 16, 14 / 16]];
    case 'potted': return [[5 / 16, 0, 5 / 16, 11 / 16, 7 / 16, 11 / 16]];
    case 'gravestone': {
      const f = meta & 3;
      return (f === N || f === S) ? [[2 / 16, 0, 6 / 16, 14 / 16, 15 / 16, 10 / 16]] : [[6 / 16, 0, 2 / 16, 10 / 16, 15 / 16, 14 / 16]];
    }
    case 'pipe': {
      const ax = meta & 3, a = 5 / 16, b = 11 / 16;
      if (ax === 1) return [[0, a, a, 1, b, b]];
      if (ax === 2) return [[a, a, 0, b, b, 1]];
      return [[a, 0, a, b, 1, b]];
    }
    case 'ladder': return [sideBox((meta + 2) & 3, PANEL)];
    case 'door': {
      const f = meta & 3;
      if (meta & 4) return [sideBox((f + ((meta & 8) ? 1 : 3)) % 4, PANEL)];
      return [sideBox(f, PANEL)];
    }
    case 'floodgate': return (meta & 4) ? [] : FULL;
    case 'gate': {
      if (meta & 4) return [];
      if (meta & 1) return [[6 / 16, 0, 0, 10 / 16, 1.5, 1]];
      return [[0, 0, 6 / 16, 1, 1.5, 10 / 16]];
    }
    default: return [];
  }
}

// A sign by its meta (bits 0-1: the way its lettering faces, N E S W; bit 2 (4): standing on a post; bit 3 (8):
// hanging from what is above; neither: on the wall behind it), in block units: the board (always 16 x 10 sixteenths,
// the shape of its lettering, signtext.js), the post or the two cords, and the board's faces that carry the lettering
// (0 bottom, 1 top, 2 north -z, 3 south +z, 4 west -x, 5 east +x): the front of a wall sign, both sides of the others.
export const SIGN_FACE = [2, 5, 3, 4];
export function signParts(meta) {
  const f = meta & 3;
  const alongX = f === N || f === S;               // facing north or south: the board runs along x
  const box = (a0, a1, t0, t1, y0, y1) => (alongX ? [a0, y0, t0, a1, y1, t1] : [t0, y0, a0, t1, y1, a1]);
  if (meta & 12) {
    const stand = !!(meta & 4);
    const y0 = stand ? 6 / 16 : 2 / 16, y1 = y0 + 10 / 16;
    const parts = stand ? [box(7 / 16, 9 / 16, 7 / 16, 9 / 16, 0, y0)]
      : [box(2 / 16, 3 / 16, 7 / 16, 9 / 16, y1, 1), box(13 / 16, 14 / 16, 7 / 16, 9 / 16, y1, 1)];
    return { board: box(0, 1, 7 / 16, 9 / 16, y0, y1), parts, text: [SIGN_FACE[f], SIGN_FACE[(f + 2) & 3]], kind: stand ? 'standing' : 'hanging' };
  }
  const bx = sideBox((f + 2) & 3, 1 / 16);         // a board a sixteenth thick against the wall behind it
  return { board: [bx[0], 4 / 16, bx[2], bx[3], 14 / 16, bx[5]], parts: [], text: [SIGN_FACE[f]], kind: 'wall' };
}

export function topHeight(id, meta) {
  const b = collisionBoxes(id, meta, null);
  if (!b.length) return null;
  let m = 0;
  for (const x of b) if (x[4] > m) m = x[4];
  return m;
}

// Boxes used for drawing (visual geometry). Shapes without collision get their own visual boxes.
export function visualBoxes(id, meta, nb) {
  const sh = T.shape[id];
  switch (sh) {
    case 'torch': {
      if ((meta & 7) === 4) return [[7 / 16, 0, 7 / 16, 9 / 16, 10 / 16, 9 / 16]];
      // wall torch: leans out from the wall behind it (meta = direction it faces, away from the wall)
      return null; // drawn tilted by the mesher
    }
    case 'lantern': return [[5 / 16, 0, 5 / 16, 11 / 16, 8 / 16, 11 / 16], [7 / 16, 8 / 16, 7 / 16, 9 / 16, 1, 9 / 16]];
    // hangs from the ceiling: a chain or cord from the top of the cell down to the lamp
    // meta bit 4: standing on what is below it (a lantern on a post) instead of hanging from what is above
    case 'hanging': if (meta & 4) return T.name[id] === 'paper_lantern'
      ? [[6 / 16, 0, 6 / 16, 10 / 16, 1 / 16, 10 / 16], [4 / 16, 1 / 16, 4 / 16, 12 / 16, 11 / 16, 12 / 16], [6 / 16, 11 / 16, 6 / 16, 10 / 16, 12 / 16, 10 / 16]]
      : [[6 / 16, 0, 6 / 16, 10 / 16, 1 / 16, 10 / 16], [5 / 16, 1 / 16, 5 / 16, 11 / 16, 9 / 16, 11 / 16], [7.5 / 16, 9 / 16, 7.5 / 16, 8.5 / 16, 12 / 16, 8.5 / 16]];
      return T.name[id] === 'paper_lantern'
      ? [[7.5 / 16, 13 / 16, 7.5 / 16, 8.5 / 16, 1, 8.5 / 16], [4 / 16, 3 / 16, 4 / 16, 12 / 16, 13 / 16, 12 / 16], [6 / 16, 2 / 16, 6 / 16, 10 / 16, 3 / 16, 10 / 16]]
      : [[7.5 / 16, 10 / 16, 7.5 / 16, 8.5 / 16, 1, 8.5 / 16], [5 / 16, 2 / 16, 5 / 16, 11 / 16, 10 / 16, 11 / 16], [6 / 16, 1 / 16, 6 / 16, 10 / 16, 2 / 16, 10 / 16]];
    case 'cup': return [[6 / 16, 0, 6 / 16, 10 / 16, 5 / 16, 10 / 16], [10 / 16, 1 / 16, 7.5 / 16, 11.5 / 16, 4 / 16, 8.5 / 16]];
    // builders' scaffolding: four corner poles and a rail round the top (people climb up inside it)
    case 'scaffold': return [[0, 0, 0, 2 / 16, 1, 2 / 16], [14 / 16, 0, 0, 1, 1, 2 / 16], [0, 0, 14 / 16, 2 / 16, 1, 1], [14 / 16, 0, 14 / 16, 1, 1, 1],
      [2 / 16, 14 / 16, 0, 14 / 16, 1, 2 / 16], [2 / 16, 14 / 16, 14 / 16, 14 / 16, 1, 1], [0, 14 / 16, 2 / 16, 2 / 16, 1, 14 / 16], [14 / 16, 14 / 16, 2 / 16, 1, 1, 14 / 16]];
    case 'pole': return [[6 / 16, 0, 6 / 16, 10 / 16, 1, 10 / 16]];
    case 'campfire': return null;  // logs and flames drawn by the mesher
    case 'signal': return null;    // post and signal head drawn by the mesher
    case 'candle': return [[7 / 16, 0, 7 / 16, 9 / 16, 6 / 16, 9 / 16]];
    case 'chain': return [[7.5 / 16, 0, 7.5 / 16, 8.5 / 16, 1, 8.5 / 16]];
    case 'sign': { const sp = signParts(meta); return [sp.board, ...sp.parts]; }
    case 'painting': case 'banner': case 'vine': {
      const f = meta & 3;
      const bx = sideBox((f + 2) & 3, 1 / 16);
      return [[bx[0], sh === 'banner' ? 0 : 0.0, bx[2], bx[3], 1, bx[5]]];
    }
    case 'lily': return [[0, 0, 0, 1, 1 / 32, 1]];
    // the thinnest snow (meta 0) has no collision but must still be seen: a dusting 1/16 high
    case 'layer': { const hh = (meta & 7) / 8; return [[0, 0, 0, 1, hh > 0 ? hh : 1 / 16, 1]]; }
    case 'liquid': return null;
    case 'cross': case 'crop': return null;
    case 'none': return [];
    default: {
      const c = collisionBoxes(id, meta, nb);
      return c;
    }
  }
}
