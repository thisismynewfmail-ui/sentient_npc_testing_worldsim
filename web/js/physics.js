// First-person physics. A direct port of sentient/ai/nav.py move_entity so the player collides
// exactly like NPCs on the server: axis-aligned boxes from the block shapes, Y sweep first,
// then X and Z with an exact step-up (never more than the obstacle's height, at most STEP).
import { T, collisionBoxes } from './shapes.js';

export const W_HALF = 0.3;
export const STAND_H = 1.8;
export const DUCK_H = 1.45;
export const STEP = 0.6;
export const GRAV = 26.0;

export function blockBoxes(world, x, y, z) {
  const id = world.get(x, y, z);
  if (id < 0) return [[0, 0, 0, 1, 1, 1]];     // unloaded: solid, so nobody falls out of the world
  if (id === 0) return [];
  const meta = world.getMeta(x, y, z);
  if (T.fenceLike[id] && T.shape[id] !== 'gate') {
    return collisionBoxes(id, meta, (dx, dz) => Math.max(0, world.get(x + dx, y, z + dz)));
  }
  return collisionBoxes(id, meta, null);
}

export function overlaps(world, x0, y0, z0, x1, y1, z1) {
  const out = [];
  const bx0 = Math.floor(x0), bx1 = Math.floor(x1 - 1e-9);
  const by0 = Math.floor(y0) - 1, by1 = Math.floor(y1 - 1e-9);
  const bz0 = Math.floor(z0), bz1 = Math.floor(z1 - 1e-9);
  for (let bx = bx0; bx <= bx1; bx++) for (let by = by0; by <= by1; by++) for (let bz = bz0; bz <= bz1; bz++) {
    const boxes = blockBoxes(world, bx, by, bz);
    for (const b of boxes) {
      const ax0 = bx + b[0], ay0 = by + b[1], az0 = bz + b[2], ax1 = bx + b[3], ay1 = by + b[4], az1 = bz + b[5];
      if (ax1 > x0 && ax0 < x1 && ay1 > y0 && ay0 < y1 && az1 > z0 && az0 < z1) out.push([ax0, ay0, az0, ax1, ay1, az1]);
    }
  }
  return out;
}

export function collides(world, x, y, z, w = W_HALF, h = STAND_H) {
  return overlaps(world, x - w, y, z - w, x + w, y + h, z + w).length > 0;
}

// pos, vel: arrays (mutated copies returned)
export function moveEntity(world, pos, vel, dt, w = W_HALF, h = STAND_H, step = STEP, gravity = true, gmul = 1) {
  let [x, y, z] = pos;
  let [vx, vy, vz] = vel;
  const vy0 = vy;
  if (gravity) { vy -= GRAV * gmul * dt; vy = Math.max(vy, -40); }
  let onGround = false, hitWall = false;
  // the mean of the velocities over the step: exact under constant gravity, so a jump rises just as high at any frame
  // rate (the plain Euler step v * dt lost a tenth of a block at 30 fps and a quarter at 10, too little to jump a
  // block onto the one placed under you)
  const want = (gravity ? (vy0 + vy) * 0.5 : vy) * dt;
  let dy = want;
  if (dy !== 0) {
    const boxes = overlaps(world, x - w, Math.min(y, y + dy), z - w, x + w, Math.max(y + h, y + h + dy), z + w);
    if (dy < 0) {
      for (const b of boxes) if (b[4] <= y + 1e-6 && b[4] > y + dy) dy = Math.max(dy, b[4] - y);
      if (dy > want) { onGround = true; vy = 0; }
    } else {
      for (const b of boxes) if (b[1] >= y + h - 1e-6 && b[1] < y + h + dy) dy = Math.min(dy, b[1] - (y + h));
      if (dy < want) vy = 0;
    }
    y += dy;
  }
  for (const axis of [0, 2]) {
    const d = (axis === 0 ? vx : vz) * dt;
    if (d === 0) continue;
    const nx = axis === 0 ? x + d : x, nz = axis === 0 ? z : z + d;
    if (!overlaps(world, nx - w, y, nz - w, nx + w, y + h, nz + w).length) { x = nx; z = nz; continue; }
    let stepped = false;
    if (onGround || vy === 0) {
      const blocking = overlaps(world, nx - w, y, nz - w, nx + w, y + h, nz + w);
      let top = -1e9;
      for (const b of blocking) if (b[4] > top) top = b[4];
      const need = blocking.length ? top - y : 0;
      if (need > 0 && need <= step + 1e-6) {
        const up = need + 1e-5;
        if (!overlaps(world, Math.min(x, nx) - w, y + up, Math.min(z, nz) - w, Math.max(x, nx) + w, y + h + up, Math.max(z, nz) + w).length) {
          x = nx; z = nz; y += up; stepped = true;
        }
      }
    }
    if (!stepped) {
      hitWall = true;
      const boxes = overlaps(world, Math.min(x, nx) - w, y + 0.01, Math.min(z, nz) - w, Math.max(x, nx) + w, y + h, Math.max(z, nz) + w);
      if (axis === 0) {
        if (d > 0) { let lim = x + w + d; for (const b of boxes) if (b[0] >= x + w - 1e-6) lim = Math.min(lim, b[0]); x = Math.min(nx, lim - w - 1e-4); }
        else { let lim = x - w + d; for (const b of boxes) if (b[3] <= x - w + 1e-6) lim = Math.max(lim, b[3]); x = Math.max(nx, lim + w + 1e-4); }
        vx = 0;
      } else {
        if (d > 0) { let lim = z + w + d; for (const b of boxes) if (b[2] >= z + w - 1e-6) lim = Math.min(lim, b[2]); z = Math.min(nz, lim - w - 1e-4); }
        else { let lim = z - w + d; for (const b of boxes) if (b[5] <= z - w + 1e-6) lim = Math.max(lim, b[5]); z = Math.max(nz, lim + w + 1e-4); }
        vz = 0;
      }
    }
  }
  return { pos: [x, y, z], vel: [vx, vy, vz], onGround, hitWall };
}

// is there ground under the AABB at (x, y, z) within `depth`? (sneaking edge protection)
export function hasGround(world, x, y, z, w = W_HALF, depth = 0.62) {
  return overlaps(world, x - w + 0.02, y - depth, z - w + 0.02, x + w - 0.02, y - 0.001, z + w - 0.02).length > 0;
}

export function inLiquid(world, x, y, z) {
  const id = world.get(Math.floor(x), Math.floor(y), Math.floor(z));
  return id > 0 && T.liquid[id] ? id : 0;
}

export function onClimbable(world, x, y, z, w = W_HALF) {
  for (const yy of [y + 0.1, y + 1.0]) {
    for (const [dx, dz] of [[0, 0], [w, 0], [-w, 0], [0, w], [0, -w]]) {
      const id = world.get(Math.floor(x + dx), Math.floor(yy), Math.floor(z + dz));
      if (id > 0 && T.climb[id]) return true;
    }
  }
  return false;
}
