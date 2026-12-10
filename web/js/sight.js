// Lines of sight through the blocks, for name tags and speech bubbles: can the camera see a point on someone's head?
// Opaque blocks and leaves hide what is behind them; glass, panes, ice, water, bars, grates, plants, lamps, signs, a
// wooden door's window and the like do not; partial blocks (slabs, stairs, doors, fences, beds, chests, tables, chairs...) hide only where they
// really are - the line is tested against their boxes, so a half slab under it or an open door beside it hides
// nothing. Pure functions over a world that answers get(x, y, z) (block id, -1 where nothing is loaded) and
// getMeta(x, y, z): tests/test_labels.py runs them in Node on a small made-up world.
import { T, visualBoxes } from './shapes.js';

export const CLEAR = 0, FULL = 1, BOXES = 2;

// drawn small, thin or see-through: they never hide a face
const DECOR = new Set(['none', 'torch', 'lantern', 'hanging', 'candle', 'cup', 'chain', 'sign', 'painting', 'banner', 'vine', 'lily',
  'cross', 'crop', 'potted', 'lamp_post', 'pole', 'signal', 'brazier', 'campfire', 'ladder', 'scaffold', 'pane']);
// cut-out cubes whose texture is opaque all over (no holes): they hide like a wall. A new one goes here.
const SOLID_CUTOUT = new Set(['paper_screen']);
// leaves are cut-out too, but drawn as a mass (the faces between neighbouring leaves are left out and each face has only
// a few holes): a hedge or a crown of leaves hides whoever is behind it, as it does on screen
const LEAFY = /^leaves_/;
// doors with a window in their upper half (the rest of the door hides): the window's opening, in cell units of the upper
// block - across the door 0.25-0.75, up 0.47-0.81 (door_<m>_upper in textures.js)
const WINDOWED = new Set(['door_wood', 'door_dark']);
const WIN = { a0: 0.25, a1: 0.75, y0: 0.47, y1: 0.81 };
const NONE = [];
const LAVA = [[0, 0, 0, 1, 0.875, 1]];

let KIND = null, TALL = null, GLASS = null, built = null;
function tables() {
  if (KIND && built === T.shape) return;
  const n = T.n;
  KIND = new Uint8Array(n); TALL = new Uint8Array(n); GLASS = new Uint8Array(n);
  for (let id = 1; id < n; id++) {
    const sh = T.shape[id];
    KIND[id] = DECOR.has(sh) ? CLEAR
      : sh === 'liquid' ? (T.pass[id] === 1 ? BOXES : CLEAR)                 // lava hides, water does not
        : sh === 'cube' || sh === 'station' ? (T.opaque[id] || T.pass[id] === 1 || SOLID_CUTOUT.has(T.name[id]) || LEAFY.test(T.name[id] || '') ? FULL : CLEAR)  // glass, ice...
          : BOXES;
    TALL[id] = sh === 'fence' || sh === 'wall' || sh === 'gate' ? 1 : 0;      // 1.5 high: they reach into the cell above
    GLASS[id] = /glass/.test(T.name[id] || '') ? 1 : 0;
  }
  built = T.shape;
}

// how a block stands in the way of a line of sight: CLEAR, FULL (the whole cell) or BOXES (where its boxes are)
export function sightKind(id) {
  tables();
  return id > 0 && id < KIND.length ? KIND[id] : CLEAR;
}

// the boxes of a BOXES block that hide (cell units)
export function sightBoxes(world, x, y, z, id, meta) {
  const sh = T.shape[id];
  if (sh === 'liquid') return LAVA;
  if (sh === 'door' && (meta & 16) && GLASS[id]) return NONE;               // the upper half of a glass door is a window
  if (sh === 'door' && (meta & 16) && WINDOWED.has(T.name[id])) return windowed(visualBoxes(id, meta, null) || NONE);
  const nb = T.fenceLike[id] ? (dx, dz) => Math.max(0, world.get(x + dx, y, z + dz)) : null;
  return visualBoxes(id, meta, nb) || NONE;
}

// a door's upper boxes with its window cut out: the frame below, above and to either side of the opening
function windowed(boxes) {
  const out = [];
  for (const [x0, y0, z0, x1, y1, z1] of boxes) {
    const alongZ = (x1 - x0) < (z1 - z0);                                     // the door is thin in x: it spans z
    out.push([x0, y0, z0, x1, Math.min(y1, WIN.y0), z1], [x0, Math.max(y0, WIN.y1), z0, x1, y1, z1]);
    const ya = Math.max(y0, WIN.y0), yb = Math.min(y1, WIN.y1);
    if (alongZ) out.push([x0, ya, z0, x1, yb, Math.min(z1, WIN.a0)], [x0, ya, Math.max(z0, WIN.a1), x1, yb, z1]);
    else out.push([x0, ya, z0, Math.min(x1, WIN.a0), yb, z1], [Math.max(x0, WIN.a1), ya, z0, x1, yb, z1]);
  }
  return out.filter((b) => b[0] < b[3] && b[1] < b[4] && b[2] < b[5]);
}

// does the segment from a (along the unit vector u, length len) pass through the box?
function segBox(ax, ay, az, ux, uy, uz, len, x0, y0, z0, x1, y1, z1) {
  let t0 = 0, t1 = len;
  if (Math.abs(ux) < 1e-12) { if (ax < x0 || ax > x1) return false; } else {
    let a = (x0 - ax) / ux, b = (x1 - ax) / ux;
    if (a > b) { const s = a; a = b; b = s; }
    if (a > t0) t0 = a; if (b < t1) t1 = b; if (t0 > t1) return false;
  }
  if (Math.abs(uy) < 1e-12) { if (ay < y0 || ay > y1) return false; } else {
    let a = (y0 - ay) / uy, b = (y1 - ay) / uy;
    if (a > b) { const s = a; a = b; b = s; }
    if (a > t0) t0 = a; if (b < t1) t1 = b; if (t0 > t1) return false;
  }
  if (Math.abs(uz) < 1e-12) { if (az < z0 || az > z1) return false; } else {
    let a = (z0 - az) / uz, b = (z1 - az) / uz;
    if (a > b) { const s = a; a = b; b = s; }
    if (a > t0) t0 = a; if (b < t1) t1 = b; if (t0 > t1) return false;
  }
  return true;
}

function hitsBoxes(world, x, y, z, id, ax, ay, az, ux, uy, uz, len) {
  const boxes = sightBoxes(world, x, y, z, id, world.getMeta(x, y, z));
  for (const b of boxes) if (segBox(ax, ay, az, ux, uy, uz, len, x + b[0], y + b[1], z + b[2], x + b[3], y + b[4], z + b[5])) return true;
  return false;
}

// Is the straight line from a (the eye) to b (a point on someone's head) free of everything that hides a face?
// A voxel walk (Amanatides & Woo) through the cells it crosses. The eye's own cell is skipped (a camera pushed into a
// block must not lose every label); nothing loaded counts as clear; cutY: cells at or above this height are not drawn
// (the admin view's cutaway) and hide nothing.
export function lineClear(world, ax, ay, az, bx, by, bz, cutY = Infinity) {
  tables();
  const dx = bx - ax, dy = by - ay, dz = bz - az;
  const len = Math.hypot(dx, dy, dz);
  if (!(len > 1e-6)) return true;
  const ux = dx / len, uy = dy / len, uz = dz / len;
  let x = Math.floor(ax), y = Math.floor(ay), z = Math.floor(az);
  const sx = ux > 0 ? 1 : ux < 0 ? -1 : 0, sy = uy > 0 ? 1 : uy < 0 ? -1 : 0, sz = uz > 0 ? 1 : uz < 0 ? -1 : 0;
  const ddx = sx ? Math.abs(1 / ux) : Infinity, ddy = sy ? Math.abs(1 / uy) : Infinity, ddz = sz ? Math.abs(1 / uz) : Infinity;
  let mx = sx > 0 ? (x + 1 - ax) * ddx : sx < 0 ? (ax - x) * ddx : Infinity;
  let my = sy > 0 ? (y + 1 - ay) * ddy : sy < 0 ? (ay - y) * ddy : Infinity;
  let mz = sz > 0 ? (z + 1 - az) * ddz : sz < 0 ? (az - z) * ddz : Infinity;
  const n = KIND.length;
  for (let i = 0; i < 2048; i++) {
    let t;
    if (mx < my && mx < mz) { t = mx; x += sx; mx += ddx; } else if (my < mz) { t = my; y += sy; my += ddy; } else { t = mz; z += sz; mz += ddz; }
    if (t > len) return true;                       // past the point: nothing was in the way
    if (y >= cutY) continue;
    const id = world.get(x, y, z);
    if (id > 0 && id < n) {
      const k = KIND[id];
      if (k === FULL) return false;
      if (k === BOXES && hitsBoxes(world, x, y, z, id, ax, ay, az, ux, uy, uz, len)) return false;
    }
    // fences, walls and gates stand 1.5 high: the top half of one below reaches into this cell
    const below = world.get(x, y - 1, z);
    if (below > 0 && below < n && TALL[below] && hitsBoxes(world, x, y - 1, z, below, ax, ay, az, ux, uy, uz, len)) return false;
  }
  return true;
}
