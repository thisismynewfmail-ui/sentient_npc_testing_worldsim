// The world map's pictures, drawn on a canvas in Rust & Bloom's colours: every kind of settlement as an enamel
// medallion ringed in its realm's colour, the sites of the lost age as brass plaques, roads by what they are made of,
// rivers by their width, your journey, you and the way you face, your marker, a pin, people and animals, parties of
// explorers, a compass rose, a grid and a scale. The map key (map.js) draws its entries with these very functions, so
// the key always shows exactly what the map does.
import { drawStar } from './beacon.js';

const INK = '#120d08';
const BRASS = '#e0c07a';
const CREAM = '#f3dca0';

// ------------------------------------------------------------------------------------------------ the kinds
export const TOWN_KINDS = [['metropolis', 'Metropolis'], ['city', 'City'], ['town', 'Town'], ['village', 'Village'], ['hamlet', 'Hamlet'],
  ['fortress', 'Fortress'], ['monastery', 'Monastery'], ['mining', 'Mining town'], ['fishing', 'Fishing town'], ['farm', 'Farm town'],
  ['industrial', 'Industrial town'], ['camp', 'Camp'], ['ruins', 'Ruins']];
export const SITE_KINDS = [['ancient_vault', 'Sealed vault'], ['overgrown_temple', 'Overgrown temple'], ['ziggurat', 'Ziggurat'],
  ['mountain_gate', 'Mountain gate'], ['stone_circle', 'Stone circle'], ['dragon_shrine', 'Dragon shrine']];
export const ROAD_KINDS = [['asphalt', 'Highway'], ['cobble_road', 'Cobbled road'], ['gravel', 'Gravel road'], ['path', 'Dirt track']];
export const LIFE_KINDS = [['npc', 'Person nearby'], ['party', 'Companion'], ['animal', 'Animal'], ['hostile', 'Hostile creature']];
export const EXP_KINDS = [['expedition', 'Expedition'], ['work', 'Work party'], ['outing', 'Outing']];
export const EXP_STATES = [['travelling', '#e0c07a', 'Travelling'], ['returning', '#79ffa0', 'Returning home'], ['camping', '#ff8c3a', 'Camping'],
  ['resting', '#a9b2b6', 'Resting'], ['exploring', '#c792ff', 'Exploring'], ['working', '#d39a5a', 'Working']];
export const EXP_COL = Object.fromEntries(EXP_STATES.map(([k, c]) => [k, c]));

const TOWN_R = { metropolis: 11.5, city: 10.5, town: 9.5, industrial: 9.5, fortress: 9.5, village: 8.5, monastery: 8.5, mining: 8.5,
  fishing: 8.5, farm: 8.5, ruins: 8.5, hamlet: 7.5, camp: 7.5 };
export const townRadius = (type) => TOWN_R[type] || 8.5;

// ------------------------------------------------------------------------------------------------ small helpers
export function roundRect(g, x, y, w, hh, r) {
  g.beginPath();
  g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + hh, r); g.arcTo(x + w, y + hh, x, y + hh, r);
  g.arcTo(x, y + hh, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}
function disc(g, x, y, r, fill) { g.fillStyle = fill; g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fill(); }
function poly(g, pts, fill, stroke, lw) {
  g.beginPath();
  pts.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])));
  g.closePath();
  if (fill) { g.fillStyle = fill; g.fill(); }
  if (stroke) { g.strokeStyle = stroke; g.lineWidth = lw || 1; g.stroke(); }
}
function line(g, pts, col, lw) {
  g.beginPath();
  pts.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])));
  g.strokeStyle = col; g.lineWidth = lw; g.lineCap = 'round'; g.lineJoin = 'round'; g.stroke();
}
// a gabled house on the ground line y = 0 of a glyph's box: walls, a roof, a dark door
function gable(g, x, base, w, hh, c, door = true) {
  poly(g, [[x - w / 2, base], [x - w / 2, base - hh], [x, base - hh - w * 0.55], [x + w / 2, base - hh], [x + w / 2, base]], c);
  if (door) { g.fillStyle = 'rgba(18,13,8,.85)'; g.fillRect(x - w * 0.14, base - hh * 0.62, w * 0.28, hh * 0.62); }
}

// ------------------------------------------------------------------------------------------------ settlements
// each pictogram on a 20 x 20 box about (0, 0), in the colour c
const TOWN_GLYPH = {
  metropolis(g, c) {
    g.fillStyle = c;
    g.fillRect(-7.4, -1.6, 4.2, 9); g.fillRect(-2.5, -6, 5, 13); g.fillRect(3.4, -3.6, 4, 10.6);
    poly(g, [[-2.5, -6], [0, -9.4], [2.5, -6]], c);
    g.fillStyle = 'rgba(18,13,8,.85)';
    for (let k = 0; k < 4; k++) { g.fillRect(-1.5, -4 + k * 2.6, 1, 1.3); g.fillRect(0.5, -4 + k * 2.6, 1, 1.3); }
    for (let k = 0; k < 3; k++) { g.fillRect(-6.2, 0.4 + k * 2.2, 1.6, 1); g.fillRect(4.6, -1.6 + k * 2.6, 1.6, 1.1); }
  },
  city(g, c) {
    g.fillStyle = c;
    g.beginPath(); g.arc(0, -0.6, 4.6, Math.PI, 0); g.fill();
    g.fillRect(-5.2, -0.8, 10.4, 7.8);
    g.fillRect(-8.2, -3.6, 2.8, 10.6); g.fillRect(5.4, -3.6, 2.8, 10.6);
    poly(g, [[-8.2, -3.6], [-6.8, -7.2], [-5.4, -3.6]], c); poly(g, [[5.4, -3.6], [6.8, -7.2], [8.2, -3.6]], c);
    g.fillRect(-0.5, -8.4, 1, 3.4);
    g.fillStyle = 'rgba(18,13,8,.85)';
    g.beginPath(); g.arc(0, 7, 1.8, Math.PI, 0); g.fill(); g.fillRect(-1.8, 5.2, 3.6, 1.8);
    g.fillRect(-3.8, 1.2, 1.2, 1.8); g.fillRect(2.6, 1.2, 1.2, 1.8);
  },
  town(g, c) { gable(g, -4.8, 7, 5.6, 4.6, c); gable(g, 4.8, 7, 5.6, 4.6, c); gable(g, 0, 4.8, 6.4, 5.6, c); },
  village(g, c) { gable(g, -3.6, 7, 6.4, 5, c); gable(g, 4.2, 7, 5.2, 4, c); },
  hamlet(g, c) {
    g.fillStyle = c; g.fillRect(2, -5.6, 1.8, 4);
    gable(g, 0, 7, 9, 6.4, c);
    g.fillStyle = 'rgba(243,220,160,.55)'; disc(g, 3.6, -7.4, 1.5, 'rgba(243,220,160,.55)'); disc(g, 5.4, -9, 1.1, 'rgba(243,220,160,.4)');
  },
  fortress(g, c) {
    g.fillStyle = c;
    g.fillRect(-6.6, -3.4, 13.2, 10.4);
    for (let k = 0; k < 4; k++) g.fillRect(-6.6 + k * 3.6, -6, 2.4, 2.8);
    g.fillStyle = 'rgba(18,13,8,.88)';
    g.beginPath(); g.arc(0, 2.6, 2.4, Math.PI, 0); g.lineTo(2.4, 7); g.lineTo(-2.4, 7); g.closePath(); g.fill();
    g.fillRect(-4.6, -1.6, 1.2, 2.2); g.fillRect(3.4, -1.6, 1.2, 2.2);
  },
  monastery(g, c) {
    gable(g, -2.6, 7, 8.6, 5.4, c);
    g.fillStyle = c; g.fillRect(3.2, -4.4, 4, 11.4);
    poly(g, [[2.8, -4.4], [5.2, -7.4], [7.6, -4.4]], c);
    g.fillRect(4.7, -10, 1, 3.2); g.fillRect(3.9, -9.1, 2.6, 0.9);
    g.fillStyle = 'rgba(18,13,8,.85)'; g.beginPath(); g.arc(5.2, -1.4, 1.1, Math.PI, 0); g.fill(); g.fillRect(4.1, -1.4, 2.2, 1.2);
  },
  mining(g, c) {
    line(g, [[-6.4, 7], [5.6, -5]], c, 1.9);                           // the pick's haft
    g.beginPath(); g.moveTo(1.6, -8.4); g.quadraticCurveTo(6.8, -7.6, 8.4, -2.4); g.lineTo(7.2, -2.2); g.quadraticCurveTo(5.8, -6, 2, -6.8); g.closePath();
    g.fillStyle = c; g.fill();
    line(g, [[6.4, 7], [-3.6, -3]], c, 1.9);                           // the shovel
    poly(g, [[-3.2, -2.4], [-6.6, -6], [-5.6, -8.6], [-2.2, -6.4], [-1.4, -4.2]], c);
    disc(g, 0, 7.2, 1.2, c);
  },
  fishing(g, c) {
    g.fillStyle = c;
    g.beginPath(); g.ellipse(-1.2, -1, 6, 3.8, 0, 0, Math.PI * 2); g.fill();
    poly(g, [[3.8, -1], [8.4, -4.6], [8.4, 2.6]], c);
    disc(g, -4.4, -2, 0.9, 'rgba(18,13,8,.9)');
    line(g, [[-1.8, -4.4], [-1.8, 2.4]], 'rgba(18,13,8,.5)', 0.8);
    g.beginPath(); g.moveTo(-8.4, 6.2);
    for (let k = 0; k < 4; k++) g.quadraticCurveTo(-6.4 + k * 4.2, 4.2, -4.3 + k * 4.2, 6.2);
    g.strokeStyle = c; g.lineWidth = 1.5; g.lineCap = 'round'; g.stroke();
  },
  farm(g, c) {
    for (const [dx, rot] of [[-3.2, -0.38], [0, 0], [3.2, 0.38]]) {
      g.save(); g.translate(dx * 0.6, 4); g.rotate(rot);
      line(g, [[0, 3.4], [0, -9.4]], c, 1.3);
      g.fillStyle = c;
      for (let k = 0; k < 3; k++) {
        g.beginPath(); g.ellipse(-1.2, -4.4 - k * 2.2, 0.9, 1.7, -0.5, 0, Math.PI * 2); g.fill();
        g.beginPath(); g.ellipse(1.2, -4.4 - k * 2.2, 0.9, 1.7, 0.5, 0, Math.PI * 2); g.fill();
      }
      g.restore();
    }
    g.fillStyle = 'rgba(18,13,8,.85)'; g.fillRect(-2.6, 4.4, 5.2, 1.4);
  },
  industrial(g, c) {
    g.fillStyle = c;
    g.fillRect(-8, -0.4, 13, 7.4);
    for (let k = 0; k < 3; k++) poly(g, [[-8 + k * 4.4, -0.4], [-8 + k * 4.4, -4.4], [-3.6 + k * 4.4, -0.4]], c);
    g.fillRect(5.6, -7.6, 2.6, 14.6);
    disc(g, 7, -9.4, 1.4, 'rgba(243,220,160,.55)'); disc(g, 5, -10.4, 1, 'rgba(243,220,160,.4)');
    g.fillStyle = 'rgba(18,13,8,.85)';
    for (let k = 0; k < 3; k++) g.fillRect(-6.6 + k * 4.2, 2, 2, 2.2);
  },
  camp(g, c) {
    poly(g, [[-8, 7], [0, -6.6], [8, 7]], c);
    poly(g, [[-1.6, 7], [0, 2], [1.6, 7]], 'rgba(18,13,8,.88)');
    line(g, [[0, -6.6], [0, -9.6]], c, 1);
    poly(g, [[0, -9.6], [3.2, -8.6], [0, -7.6]], '#ff8c3a');
  },
  ruins(g, c) {
    g.fillStyle = c;
    g.fillRect(-8, 5.4, 16, 2);
    poly(g, [[-6.6, 5.4], [-6.6, -3.4], [-5.2, -4.8], [-4.2, -3], [-4.2, 5.4]], c);
    poly(g, [[-1.2, 5.4], [-1.2, -7.4], [1.4, -7.4], [1.4, -2.4], [0.4, -1.2], [1.4, 0.2], [1.4, 5.4]], c);
    poly(g, [[4.2, 5.4], [4.2, 0.6], [5.4, -0.8], [6.8, 0.8], [6.8, 5.4]], c);
    g.fillRect(-2.6, -8.6, 5.4, 1.4);
  },
};

export const TOWN_GLYPHS = Object.keys(TOWN_GLYPH);       // (the kinds with a pictogram of their own: tests/test_hud.py)

// a settlement's medallion. opts: ring (its realm's colour), state ('ruined', 'hidden'), k (size factor), r (radius)
export function drawTown(g, type, x, y, opts = {}) {
  const R = (opts.r || townRadius(type)) * (opts.k || 1);
  const ruined = opts.state === 'ruined', hidden = opts.state === 'hidden';
  const ring = ruined ? '#8f897c' : hidden ? '#56d6e8' : (opts.ring || BRASS);
  g.save();
  g.translate(x, y);
  disc(g, 0.8, 1.5, R + 1.8, 'rgba(0,0,0,.45)');               // its shadow on the land
  disc(g, 0, 0, R + 1.7, INK);
  disc(g, 0, 0, R + 0.7, ring);
  const sheen = g.createLinearGradient(0, -R, 0, R);              // a polished edge: light above, dark below
  sheen.addColorStop(0, 'rgba(255,255,255,.35)'); sheen.addColorStop(0.5, 'rgba(255,255,255,0)'); sheen.addColorStop(1, 'rgba(0,0,0,.35)');
  disc(g, 0, 0, R + 0.7, sheen);
  const face = g.createRadialGradient(-R * 0.35, -R * 0.45, R * 0.1, 0, 0, R);
  face.addColorStop(0, ruined ? '#3b3934' : hidden ? '#173a40' : '#3d3627'); face.addColorStop(1, ruined ? '#161511' : hidden ? '#0a1c20' : '#130f09');
  disc(g, 0, 0, R - 1.3, face);
  g.save();
  g.scale((R - 1.3) / 10.2, (R - 1.3) / 10.2);
  (TOWN_GLYPH[type] || TOWN_GLYPH.town)(g, ruined ? '#b2ab9c' : hidden ? '#b4f2fa' : CREAM);
  g.restore();
  if (ruined) line(g, [[-R * 0.55, -R * 0.75], [-R * 0.1, -R * 0.15], [-R * 0.4, R * 0.15], [R * 0.2, R * 0.8]], 'rgba(10,8,6,.9)', 1.3);
  if (hidden) { g.setLineDash([3, 2.4]); g.strokeStyle = '#56d6e8'; g.lineWidth = 1.4; g.beginPath(); g.arc(0, 0, R + 4.4, 0, Math.PI * 2); g.stroke(); g.setLineDash([]); }
  g.restore();
}

// a town you have been to: a ring of gold round it with four notches, and a glow - the waystone you can travel back to
export function drawWaystone(g, x, y, R) {
  const glow = g.createRadialGradient(x, y, R * 0.6, x, y, R + 9);
  glow.addColorStop(0, 'rgba(255,196,96,.32)'); glow.addColorStop(1, 'rgba(255,196,96,0)');
  disc(g, x, y, R + 9, glow);
  g.strokeStyle = INK; g.lineWidth = 3.4; g.beginPath(); g.arc(x, y, R + 3.8, 0, Math.PI * 2); g.stroke();
  g.strokeStyle = '#ffc460'; g.lineWidth = 1.7; g.beginPath(); g.arc(x, y, R + 3.8, 0, Math.PI * 2); g.stroke();
  for (let k = 0; k < 4; k++) {
    const a = k * Math.PI / 2 - Math.PI / 4;
    const c = Math.cos(a), s = Math.sin(a);
    poly(g, [[x + c * (R + 2.4), y + s * (R + 2.4)], [x + c * (R + 7.4) - s * 1.8, y + s * (R + 7.4) + c * 1.8], [x + c * (R + 7.4) + s * 1.8, y + s * (R + 7.4) - c * 1.8]], '#ffc460', INK, 0.9);
  }
}

// the ring round whatever is chosen for the travel panel: turning, dashed
export function drawSelection(g, x, y, r, t) {
  g.save();
  g.lineDashOffset = -t * 12;
  g.setLineDash([4, 3]);
  g.strokeStyle = 'rgba(10,8,6,.85)'; g.lineWidth = 3.6; g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.stroke();
  g.strokeStyle = '#fff2d6'; g.lineWidth = 1.8; g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.stroke();
  g.restore();
}

// the map key's preview: every place of the kind under the mouse in the key glows - a soft ember halo and a bright ring
// breathing round it (pulse 0..1)
export function drawHalo(g, x, y, r, pulse) {
  g.save();
  const R = r + 4 + pulse * 3;
  const grad = g.createRadialGradient(x, y, r * 0.4, x, y, R + 8);
  grad.addColorStop(0, 'rgba(255,214,120,0)');
  grad.addColorStop(0.55, 'rgba(255,190,90,' + (0.22 + pulse * 0.18).toFixed(3) + ')');
  grad.addColorStop(1, 'rgba(255,170,60,0)');
  g.fillStyle = grad; g.beginPath(); g.arc(x, y, R + 8, 0, Math.PI * 2); g.fill();
  g.strokeStyle = 'rgba(10,8,6,.8)'; g.lineWidth = 3.4; g.beginPath(); g.arc(x, y, R, 0, Math.PI * 2); g.stroke();
  g.strokeStyle = 'rgba(255,226,150,' + (0.65 + pulse * 0.35).toFixed(3) + ')'; g.lineWidth = 1.8; g.beginPath(); g.arc(x, y, R, 0, Math.PI * 2); g.stroke();
  g.restore();
}

// ... and every road of the kind (or every river) glows along its length
export function drawLineGlow(g, lines, toX, toY, width, pulse) {
  if (!lines.length) return;
  g.save();
  g.lineCap = 'round'; g.lineJoin = 'round';
  for (const [w, a] of [[width + 10, 0.12 + pulse * 0.1], [width + 4, 0.3 + pulse * 0.2]]) {
    g.strokeStyle = 'rgba(255,206,110,' + a.toFixed(3) + ')';
    g.lineWidth = w;
    g.beginPath();
    for (const pts of lines) {
      if (!pts || pts.length < 2) continue;
      g.moveTo(toX(pts[0][0]), toY(pts[0][1]));
      for (let i = 1; i < pts.length; i++) g.lineTo(toX(pts[i][0]), toY(pts[i][1]));
    }
    g.stroke();
  }
  g.restore();
}

// a place in your address book: a little ribbon of petal pink under a brass band, pinned at the top right of its picture
export function drawBookmarkTab(g, x, y, k = 1) {
  g.save();
  g.translate(x, y); g.scale(k, k);
  g.beginPath(); g.moveTo(-3.2, -5.2); g.lineTo(3.2, -5.2); g.lineTo(3.2, 5.2); g.lineTo(0, 2.6); g.lineTo(-3.2, 5.2); g.closePath();
  g.fillStyle = '#f283ae'; g.fill();
  g.strokeStyle = INK; g.lineWidth = 1.3; g.lineJoin = 'round'; g.stroke();
  g.fillStyle = 'rgba(255,255,255,.5)'; g.fillRect(-2.1, -3, 1.1, 5);
  g.fillStyle = BRASS; g.fillRect(-3.2, -5.2, 6.4, 2);
  g.strokeStyle = INK; g.lineWidth = 0.8; g.strokeRect(-3.2, -5.2, 6.4, 2);
  g.restore();
}

// a spot kept in your address book (the marker, saved): a brass stud in the ground, its ribbon beside it
export function drawSpot(g, x, y) {
  g.save();
  g.fillStyle = 'rgba(10,8,6,.55)'; g.beginPath(); g.ellipse(x, y + 1.5, 5, 2.2, 0, 0, Math.PI * 2); g.fill();
  g.beginPath(); g.arc(x, y, 3.6, 0, Math.PI * 2);
  g.fillStyle = BRASS; g.fill(); g.strokeStyle = INK; g.lineWidth = 1.3; g.stroke();
  g.fillStyle = 'rgba(255,255,255,.6)'; g.beginPath(); g.arc(x - 1.1, y - 1.1, 1, 0, Math.PI * 2); g.fill();
  g.restore();
  drawBookmarkTab(g, x + 6, y - 7, 0.95);
}

// the length of a road or a river (blocks, which are metres)
export function lineLength(pts) {
  let d = 0;
  for (let i = 1; i < (pts || []).length; i++) d += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  return d;
}

// ------------------------------------------------------------------------------------------------ sites of the lost age
const SITE_GLYPH = {
  ziggurat(g, c) { g.fillStyle = c; g.fillRect(-5, 2, 10, 2.6); g.fillRect(-3.5, -0.6, 7, 2.6); g.fillRect(-2, -3.2, 4, 2.6); },
  stone_circle(g, c) { g.fillStyle = c; for (let i = 0; i < 7; i++) { const a = i / 7 * Math.PI * 2; g.fillRect(Math.cos(a) * 4.4 - 0.9, Math.sin(a) * 4.4 - 1.2, 1.8, 2.4); } disc(g, 0, 0, 0.9, c); },
  ancient_vault(g, c) {
    g.strokeStyle = c; g.lineWidth = 1.3; g.strokeRect(-4.4, -4, 8.8, 8);
    g.fillStyle = c; g.beginPath(); g.arc(0, 1.6, 2.2, Math.PI, 0); g.lineTo(2.2, 4); g.lineTo(-2.2, 4); g.closePath(); g.fill();
  },
  overgrown_temple(g, c) {
    poly(g, [[-5.6, -1], [0, -5.2], [5.6, -1]], c);
    g.fillStyle = c; g.fillRect(-4, 0, 1.6, 4.6); g.fillRect(-0.8, 0, 1.6, 4.6); g.fillRect(2.4, 0, 1.6, 4.6);
    disc(g, -4.6, -1.6, 1.2, '#7fd66a'); disc(g, 4.4, 3.4, 1.1, '#7fd66a');
  },
  mountain_gate(g, c) {
    g.strokeStyle = c; g.lineWidth = 1.4; g.lineCap = 'square';
    g.beginPath(); g.moveTo(-5, 4.6); g.lineTo(-5, -3); g.lineTo(5, -3); g.lineTo(5, 4.6); g.moveTo(-6.2, -4.6); g.lineTo(6.2, -4.6);
    g.moveTo(-2, 4.6); g.lineTo(-2, 0); g.lineTo(2, 0); g.lineTo(2, 4.6); g.stroke();
  },
  dragon_shrine(g, c) {
    g.fillStyle = c; g.beginPath(); g.moveTo(0, -5.6); g.quadraticCurveTo(5.2, 0, 0, 5.2); g.quadraticCurveTo(-5.2, 0, 0, -5.6); g.fill();
    disc(g, 0, 1, 1.7, '#ff8c3a');
  },
  other(g, c) { poly(g, [[0, -5], [5, 0], [0, 5], [-5, 0]], c); },
};

export const SITE_GLYPHS = Object.keys(SITE_GLYPH).filter((k) => k !== 'other');

export function drawSite(g, kind, x, y, sel) {
  const S = 9.6;
  const dia = (r) => [[0, -r], [r, 0], [0, r], [-r, 0]];
  g.save();
  g.translate(x, y);
  g.save(); g.translate(0.8, 1.4); poly(g, dia(S + 2.2), 'rgba(0,0,0,.45)'); g.restore();
  poly(g, dia(S + 1.8), INK);
  poly(g, dia(S + 0.7), sel ? '#fff2d6' : '#c9a160');
  const sheen = g.createLinearGradient(0, -S, 0, S);
  sheen.addColorStop(0, 'rgba(255,255,255,.4)'); sheen.addColorStop(0.5, 'rgba(255,255,255,0)'); sheen.addColorStop(1, 'rgba(0,0,0,.4)');
  poly(g, dia(S + 0.7), sheen);
  const face = g.createRadialGradient(-2, -3, 1, 0, 0, S);
  face.addColorStop(0, '#36304a'); face.addColorStop(1, '#100d18');            // the lost age: a violet-dark enamel
  poly(g, dia(S - 1.5), face);
  g.save(); g.scale(0.92, 0.92);
  (SITE_GLYPH[kind] || SITE_GLYPH.other)(g, '#ecd29a');
  g.restore();
  g.restore();
}

// ------------------------------------------------------------------------------------------------ roads and rivers
const ROAD_W = { asphalt: 3.5, cobble_road: 3.5, gravel: 2.5, path: 2.5 };
// a road's layers, bottom first, for a surface bw pixels wide: [colour, width, dash?]
function roadLayers(mat, bw, zoomed) {
  if (mat === 'asphalt') {
    return [['rgba(8,9,10,.9)', bw + 2.6], ['#3c4045', bw + 1.2], ['#575c61', Math.max(0.8, bw * 0.55)],
      zoomed ? ['#f3e3b0', Math.max(0.7, bw * 0.16), [6, 6]] : null].filter(Boolean);
  }
  if (mat === 'cobble_road') {
    return [['rgba(26,17,9,.9)', bw + 2.2], ['#8f7152', bw + 0.8], ['#c7a675', Math.max(0.7, bw * 0.5)],
      zoomed ? ['rgba(90,62,36,.8)', Math.max(0.6, bw * 0.3), [1.2, 2.4]] : null].filter(Boolean);
  }
  if (mat === 'gravel') return [['rgba(30,24,16,.75)', bw + 1.6], ['#cdb995', Math.max(0.9, bw * 0.8)]];
  return [['rgba(26,18,10,.55)', Math.max(1.6, bw * 0.6) + 1.4], ['#b99062', Math.max(1, bw * 0.6), [4, 3]]];
}
const traceAll = (g, lines, toX, toY) => {
  g.beginPath();
  for (const pts of lines) pts.forEach((p, i) => (i ? g.lineTo(toX(p[0]), toY(p[1])) : g.moveTo(toX(p[0]), toY(p[1]))));
};
// lines: arrays of [x, z] in world blocks (toX/toY to the screen) - all of one material at once, layer by layer, so
// where roads meet the casings lie under the surfaces and the crossing reads as one
export function strokeRoads(g, lines, mat, scale, toX, toY) {
  if (!lines.length) return;
  const bw = Math.min(14, Math.max(1, (ROAD_W[mat] || 2.5) * scale));
  g.save();
  g.lineCap = 'round'; g.lineJoin = 'round';
  for (const [col, w, dash] of roadLayers(mat, bw, scale > 0.42)) {
    g.setLineDash(dash || []);
    traceAll(g, lines, toX, toY);
    g.strokeStyle = col; g.lineWidth = w; g.stroke();
  }
  g.restore();
}
export function drawRoads(g, roads, scale, toX, toY) {
  const by = { path: [], gravel: [], cobble_road: [], asphalt: [] };
  for (const r of roads || []) (by[r.mat] || by.path).push(r.pts);
  for (const mat of ['path', 'gravel', 'cobble_road', 'asphalt']) strokeRoads(g, by[mat], mat, scale, toX, toY);
}
export function drawRivers(g, rivers, scale, toX, toY) {
  g.save();
  g.lineCap = 'round'; g.lineJoin = 'round';
  const width = (r) => Math.min(40, Math.max(1.2, (r.w || 3) * scale));
  for (const r of rivers || []) { traceAll(g, [r.pts], toX, toY); g.strokeStyle = 'rgba(12,38,62,.85)'; g.lineWidth = width(r) + 2; g.stroke(); }
  for (const r of rivers || []) { traceAll(g, [r.pts], toX, toY); g.strokeStyle = '#3d86c8'; g.lineWidth = width(r); g.stroke(); }
  for (const r of rivers || []) {
    const w = width(r);
    if (w < 3) continue;
    traceAll(g, [r.pts], toX, toY); g.strokeStyle = 'rgba(150,205,245,.55)'; g.lineWidth = w * 0.34; g.stroke();
  }
  g.restore();
}

// your journey: a dark casing and a dashed amber line (red when the way is refused); the dashes march along it
export function drawRoute(g, pts, toX, toY, ok, t = 0) {
  if (!pts || pts.length < 2) return;
  g.save();
  g.lineCap = 'round'; g.lineJoin = 'round';
  traceAll(g, [pts], toX, toY); g.strokeStyle = 'rgba(0,0,0,.7)'; g.lineWidth = 5.4; g.stroke();
  g.setLineDash([7, 5]); g.lineDashOffset = -t * 16;
  traceAll(g, [pts], toX, toY); g.strokeStyle = ok ? '#ffc460' : '#ff7864'; g.lineWidth = 2.6; g.stroke();
  g.restore();
}

// ------------------------------------------------------------------------------------------------ you, marks, life
// you: an arrow the way you face, and the cone of what you see
export function drawPlayer(g, x, y, yaw, fov = Math.PI / 2) {
  g.save();
  g.translate(x, y);
  g.rotate(-yaw);
  const cone = g.createRadialGradient(0, 0, 2, 0, 0, 52);
  cone.addColorStop(0, 'rgba(255,236,190,.42)'); cone.addColorStop(1, 'rgba(255,236,190,0)');
  g.fillStyle = cone; g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, 52, -Math.PI / 2 - fov / 2, -Math.PI / 2 + fov / 2); g.closePath(); g.fill();
  disc(g, 0, 0, 13, 'rgba(255,196,96,.18)');
  poly(g, [[0, -11.5], [7.6, 8], [0, 3.6], [-7.6, 8]], INK, INK, 3.4);
  const body = g.createLinearGradient(0, -11, 0, 8);
  body.addColorStop(0, '#ffffff'); body.addColorStop(1, '#f0d79a');
  poly(g, [[0, -11.5], [7.6, 8], [0, 3.6], [-7.6, 8]], body);
  poly(g, [[0, -11.5], [0, 3.6], [-7.6, 8]], 'rgba(176,141,87,.55)');
  g.restore();
}

// a pin: a house or a lot shown from its window ("Map")
export function drawPin(g, x, y) {
  g.save();
  g.translate(x, y);
  g.fillStyle = 'rgba(0,0,0,.4)'; g.beginPath(); g.ellipse(0, 0.6, 4, 1.6, 0, 0, Math.PI * 2); g.fill();
  g.beginPath(); g.moveTo(0, 0); g.bezierCurveTo(-2.6, -4.6, -6.6, -8.4, -6.6, -12.6); g.arc(0, -12.6, 6.6, Math.PI, 0); g.bezierCurveTo(6.6, -8.4, 2.6, -4.6, 0, 0); g.closePath();
  const gr = g.createLinearGradient(-6, -19, 6, -4);
  gr.addColorStop(0, '#ff9a8a'); gr.addColorStop(0.55, '#e2333c'); gr.addColorStop(1, '#7a0f18');
  g.fillStyle = gr; g.fill(); g.strokeStyle = INK; g.lineWidth = 1.4; g.stroke();
  disc(g, 0, -12.6, 2.6, '#fff4e0');
  g.restore();
}

// your marker: a brass compass-star on a pin, an ember ring breathing round the spot
export function drawMarkerPin(g, x, y, pulse = 0.5) {
  g.strokeStyle = `rgba(255,140,58,${0.35 + 0.35 * (1 - pulse)})`; g.lineWidth = 2;
  g.beginPath(); g.arc(x, y, 6 + pulse * 9, 0, Math.PI * 2); g.stroke();
  g.fillStyle = 'rgba(0,0,0,0.45)'; g.beginPath(); g.ellipse(x, y + 1, 4, 2, 0, 0, Math.PI * 2); g.fill();
  line(g, [[x, y], [x, y - 9]], '#2a1d0c', 3);
  line(g, [[x, y], [x, y - 9]], BRASS, 1.4);
  drawStar(g, x, y - 13, 10 + pulse * 0.9);
}

// people and animals near you
export function drawDot(g, kind, x, y) {
  if (kind === 'hostile') { poly(g, [[x, y - 4.2], [x + 4.2, y], [x, y + 4.2], [x - 4.2, y]], '#ff4a3d', INK, 1.3); return; }
  if (kind === 'animal') { g.fillStyle = '#d8c070'; g.strokeStyle = INK; g.lineWidth = 1.2; g.beginPath(); g.arc(x, y, 2.8, 0, Math.PI * 2); g.fill(); g.stroke(); return; }
  const col = kind === 'party' ? '#79ffa0' : '#56d6e8';
  g.fillStyle = col; g.strokeStyle = INK; g.lineWidth = 1.3;
  g.beginPath(); g.arc(x, y, kind === 'party' ? 3.6 : 3.1, 0, Math.PI * 2); g.fill(); g.stroke();
  if (kind === 'party') { g.strokeStyle = 'rgba(121,255,160,.55)'; g.lineWidth = 1; g.beginPath(); g.arc(x, y, 6, 0, Math.PI * 2); g.stroke(); }
}

// a party of explorers away from home: a compass diamond for an expedition, a square for a work party, a ring for an
// outing; coloured by what they are doing (a little fire while they camp); opts: hot, pulse, dir (the way they go)
export function drawExplorer(g, kind, state, x, y, opts = {}) {
  const col = EXP_COL[state] || BRASS;
  const pulse = opts.pulse ?? 0.5;
  const moving = state === 'travelling' || state === 'returning';
  g.fillStyle = col; g.globalAlpha = (moving ? 0.16 + 0.14 * pulse : 0.14) + (opts.hot ? 0.15 : 0);
  g.beginPath(); g.arc(x, y, 11 + (moving ? pulse * 2 : 0), 0, Math.PI * 2); g.fill();
  g.globalAlpha = 1;
  if (opts.dir && moving) {
    const ax = x + opts.dir[0] * 15, ay = y + opts.dir[1] * 15;
    line(g, [[x + opts.dir[0] * 8, y + opts.dir[1] * 8], [ax, ay]], col, 2);
    const a = Math.atan2(opts.dir[1], opts.dir[0]);
    poly(g, [[ax + Math.cos(a) * 4, ay + Math.sin(a) * 4], [ax + Math.cos(a + 2.4) * 4, ay + Math.sin(a + 2.4) * 4], [ax + Math.cos(a - 2.4) * 4, ay + Math.sin(a - 2.4) * 4]], col);
  }
  g.fillStyle = '#14181a'; g.strokeStyle = col; g.lineWidth = opts.hot ? 2.4 : 1.8;
  g.beginPath();
  if (kind === 'work') g.rect(x - 6, y - 6, 12, 12);
  else if (kind === 'outing') g.arc(x, y, 6.5, 0, Math.PI * 2);
  else { g.moveTo(x, y - 8); g.lineTo(x + 7, y); g.lineTo(x, y + 8); g.lineTo(x - 7, y); g.closePath(); }
  g.fill(); g.stroke();
  if (state === 'camping') {
    poly(g, [[x, y - 4.5 - pulse], [x + 3, y + 3], [x - 3, y + 3]], '#ff8c3a');
    poly(g, [[x, y - 1.5 - pulse * 0.6], [x + 1.6, y + 3], [x - 1.6, y + 3]], '#ffe08a');
  } else disc(g, x, y, 2.2, col);
}

// ------------------------------------------------------------------------------------------------ the frame
// a name on the map, with a dark halo so it reads on any land
export function drawLabel(g, text, x, y, opts = {}) {
  g.save();
  g.font = opts.font || '12px Georgia, serif';
  g.textAlign = opts.align || 'center';
  g.lineJoin = 'round';
  g.lineWidth = opts.halo || 3.4;
  g.strokeStyle = 'rgba(12,9,6,.88)';
  g.strokeText(text, x, y);
  g.fillStyle = opts.color || '#f0e6d0';
  g.fillText(text, x, y);
  g.restore();
}

// a compass rose: north is up on the map
export function drawCompassRose(g, x, y, R) {
  g.save();
  g.translate(x, y);
  disc(g, 0, 0, R + 4, 'rgba(12,10,7,.55)');
  g.strokeStyle = 'rgba(224,192,122,.65)'; g.lineWidth = 1; g.beginPath(); g.arc(0, 0, R + 2, 0, Math.PI * 2); g.stroke();
  for (let k = 0; k < 8; k++) {
    const a = k * Math.PI / 4 - Math.PI / 2, long = k % 2 === 0, r = long ? R : R * 0.55, w = long ? R * 0.2 : R * 0.13;
    const tip = [Math.cos(a) * r, Math.sin(a) * r], l = [Math.cos(a - Math.PI / 2) * w, Math.sin(a - Math.PI / 2) * w];
    poly(g, [[0, 0], [l[0], l[1]], tip], long ? '#f3dca0' : '#b08d57');
    poly(g, [[0, 0], [-l[0], -l[1]], tip], long ? '#9a7442' : '#6d5530');
  }
  poly(g, [[0, -R], [R * 0.2, 0], [0, 0]], '#ff8a5a');
  poly(g, [[0, -R], [-R * 0.2, 0], [0, 0]], '#c2402e');
  disc(g, 0, 0, R * 0.14, INK);
  drawLabel(g, 'N', 0, -R - 6, { font: 'bold 11px Georgia, serif', color: '#ffe2a8', halo: 3 });
  g.restore();
}

// a faint cartographer's grid, a line every so many blocks (so lines are 110-260 px apart)
export function drawGrid(g, w, hh, cx, cz, scale, size) {
  let step = 64;
  while (step * scale < 110 && step < 16384) step *= 2;
  g.save();
  g.strokeStyle = 'rgba(240,222,170,.075)'; g.lineWidth = 1;
  g.beginPath();
  const x0 = Math.max(0, Math.floor((cx - w / 2 / scale) / step) * step), x1 = Math.min(size, cx + w / 2 / scale);
  const z0 = Math.max(0, Math.floor((cz - hh / 2 / scale) / step) * step), z1 = Math.min(size, cz + hh / 2 / scale);
  for (let x = x0; x <= x1; x += step) { const sx = Math.round(w / 2 + (x - cx) * scale) + 0.5; g.moveTo(sx, 0); g.lineTo(sx, hh); }
  for (let z = z0; z <= z1; z += step) { const sy = Math.round(hh / 2 + (z - cz) * scale) + 0.5; g.moveTo(0, sy); g.lineTo(w, sy); }
  g.stroke();
  g.restore();
}

export function fmtDist(m) { return m >= 1000 ? (m / 1000) + ' km' : m + ' m'; }

// a scale: alternating segments of a round length, about 90-200 px on screen, centred on cx
export function drawScaleBar(g, cx, y, scale) {
  const nice = [5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000];
  let m = nice[0];
  for (const v of nice) { m = v; if (v * scale >= 90) break; }
  const px = m * scale, x0 = cx - px / 2, segs = 4;
  g.save();
  g.save();
  g.font = '10px Consolas, monospace';
  const tail = g.measureText(fmtDist(m)).width / 2 + 10;
  g.restore();
  g.fillStyle = 'rgba(12,10,7,.62)';
  roundRect(g, x0 - 14, y - 19, px + 14 + tail, 31, 9); g.fill();
  for (let k = 0; k < segs; k++) {
    g.fillStyle = k % 2 ? '#1b130c' : '#f3dca0';
    g.fillRect(x0 + k * px / segs, y, px / segs, 4);
  }
  g.strokeStyle = '#f3dca0'; g.lineWidth = 1; g.strokeRect(x0 + 0.5, y + 0.5, px - 1, 3);
  drawLabel(g, '0', x0, y - 5, { font: '10px Consolas, monospace', color: '#cfc2a2', halo: 2.6 });
  drawLabel(g, fmtDist(m), x0 + px, y - 5, { font: '10px Consolas, monospace', color: '#ffe2a8', halo: 2.6 });
  drawLabel(g, fmtDist(m / 2), x0 + px / 2, y - 5, { font: '10px Consolas, monospace', color: '#cfc2a2', halo: 2.6 });
  g.restore();
  return m;
}

// ------------------------------------------------------------------------------------------------ the key's pictures
// a key entry's picture: drawn into a small canvas (css w x hh) at the screen's pixel ratio
export function keyCanvas(w, hh, draw) {
  const c = document.createElement('canvas');
  const pr = Math.min(3, (typeof window !== 'undefined' && window.devicePixelRatio) || 1);
  c.width = Math.round(w * pr); c.height = Math.round(hh * pr);
  c.style.width = w + 'px'; c.style.height = hh + 'px';
  const g = c.getContext('2d');
  g.scale(pr, pr);
  try { draw(g, w, hh); } catch (e) { /* a picture that can't be drawn leaves the box empty */ }
  return c;
}
// a short stretch of road, river or route for the key: a gentle S from left to right
export function keySegment(w, hh) {
  const pts = [];
  for (let k = 0; k <= 12; k++) { const t = k / 12; pts.push([3 + t * (w - 6), hh / 2 + Math.sin(t * Math.PI * 2) * hh * 0.18]); }
  return pts;
}
