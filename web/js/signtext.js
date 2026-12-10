// Sign lettering without the browser: the look of each people's signs (styles), laying a sign's text out on its board
// (word wrap, sizes, what does not fit) and the lost age's runes. Pure functions, shared by the lettering atlas
// (signs.js), the sign editor (signedit.js) and the tests (run in Node, with a stand-in for measuring text).

// The lettering of one sign is drawn into a SIGN_W x SIGN_H layer: the board's face is 16 x 10 sixteenths of a block.
export const SIGN_W = 256, SIGN_H = 160;

const SERIF = '"Georgia", "Palatino Linotype", "Book Antiqua", "DejaVu Serif", "Liberation Serif", serif';
const SANS = '"Trebuchet MS", "Segoe UI", "DejaVu Sans", "Liberation Sans", Arial, sans-serif';
const HAND = '"Segoe Print", "Bradley Hand", "Comic Sans MS", "Chalkboard SE", "DejaVu Sans", sans-serif';

// Every style: ink [r, g, b] (0..1) and how it is put on (0 painted, 1 carved into the board, 2 glowing - neon or
// backlit, 3 gilt: gold or brass leaf that catches the sun), the board's paint (multiplies its texture; weathered: the
// wood greyed first; slate: the colour of a chalkboard face instead), the font, capitals, letter spacing (px at SIGN_W),
// a painted frame, how much bigger the first line (the name) is than the lines under it. The shader (world.js) reads
// ink, how, board and its mode from uniforms filled from this table (index = style number, at most 16).
export const STYLES = [
  { key: 'oak', ink: [0.12, 0.075, 0.035], how: 0, board: [1, 1, 1], font: SERIF, weight: 'bold', frame: 1 },
  { key: 'iron', ink: [0.82, 0.63, 0.3], how: 3, board: [0.46, 0.42, 0.4], font: SANS, weight: 'bold', upper: 1, spacing: 1 },
  { key: 'sun', ink: [0.1, 0.13, 0.42], how: 0, board: [1.08, 1.02, 0.86], font: SERIF, weight: 'italic bold', frame: 1 },
  { key: 'frost', ink: [0.07, 0.06, 0.05], how: 1, board: [1.0, 1.02, 1.08], weathered: 1, font: SERIF, weight: 'bold', upper: 1, spacing: 1 },
  { key: 'verdant', ink: [0.03, 0.17, 0.06], how: 0, board: [1.05, 1.08, 0.94], font: SERIF, weight: 'italic bold', frame: 1 },
  { key: 'aurelian', ink: [0.96, 0.78, 0.34], how: 3, board: [0.42, 0.2, 0.17], font: SERIF, weight: 'bold', upper: 1, spacing: 2, frame: 1 },
  { key: 'meridian', ink: [0.88, 0.95, 1.0], how: 2, board: [0.17, 0.18, 0.2], font: SANS, weight: 'bold' },
  { key: 'ashen', ink: [0.5, 0.1, 0.05], how: 0, board: [0.8, 0.7, 0.6], font: SANS, weight: 'bold', upper: 1 },
  { key: 'stone', ink: [0.07, 0.07, 0.07], how: 1, board: [1.0, 0.98, 0.96], weathered: 1, font: SERIF, weight: 'bold', upper: 1, spacing: 1 },
  { key: 'neon_pink', ink: [1.0, 0.32, 0.78], how: 2, board: [0.1, 0.1, 0.12], font: SANS, weight: 'bold' },
  { key: 'neon_cyan', ink: [0.3, 0.92, 1.0], how: 2, board: [0.1, 0.1, 0.12], font: SANS, weight: 'bold' },
  { key: 'neon_amber', ink: [1.0, 0.7, 0.24], how: 2, board: [0.1, 0.1, 0.12], font: SANS, weight: 'bold' },
  { key: 'neon_green', ink: [0.42, 1.0, 0.52], how: 2, board: [0.1, 0.1, 0.12], font: SANS, weight: 'bold' },
  { key: 'elder', ink: [0.98, 0.84, 0.46], how: 3, board: [0.36, 0.58, 0.52], font: SERIF, weight: 'bold', upper: 1, spacing: 2, frame: 1 },
  { key: 'chalk', ink: [0.93, 0.93, 0.87], how: 0, board: [0.13, 0.15, 0.14], slate: 1, font: HAND, weight: 'bold', title: 1.15, list: 1 },
  { key: 'glyph', ink: [0.1, 0.09, 0.08], how: 1, board: [1, 1, 1], font: SERIF, weight: 'bold', upper: 1, spacing: 2, runes: 1, stone: 'limestone' },
];
export const STYLE = Object.fromEntries(STYLES.map((s, i) => [s.key, i]));

// each people's signs (the town the sign's plot belongs to: the server sends it as the tile's `cu`)
const CULTURE = { hearth: 'oak', iron: 'iron', sun: 'sun', frost: 'frost', verdant: 'verdant', aurelian: 'aurelian', meridian: 'meridian',
  ashen: 'ashen', stone: 'stone', elder: 'elder' };
const NEON = ['neon_pink', 'neon_cyan', 'neon_amber', 'neon_green'];

function hash3(x, y, z) {
  let h = (Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(z | 0, 2246822519)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return (h ^ (h >>> 16)) >>> 0;
}

// the style of a sign: its tile ({type: 'sign', text, cu: culture, glyphs}), the name of its block, where it is
export function signStyle(tile, blockName, x = 0, y = 0, z = 0) {
  if (tile && tile.glyphs) return STYLE.glyph;
  if (blockName === 'menu_board') return STYLE.chalk;
  const cu = tile && tile.cu;
  if (cu === 'neo') return STYLE[NEON[hash3(x, y, z) % NEON.length]];
  return STYLE[CULTURE[cu] || 'oak'];
}

// the text as it is shown: trimmed lines, no empty lines at the ends, capitals for the styles that letter in capitals
export function signLines(text, style) {
  const st = STYLES[style] || STYLES[0];
  let s = String(text || '').replace(/\r/g, '');
  if (st.upper) s = s.toUpperCase();
  const lines = s.split('\n').map((l) => l.replace(/\s+/g, ' ').trim());
  while (lines.length && !lines[0]) lines.shift();
  while (lines.length && !lines[lines.length - 1]) lines.pop();
  return lines;
}

// greedy word wrap of one paragraph at one size; a word wider than the line is broken between letters (info.broken)
export function wrap(par, size, maxW, measure, info) {
  const out = [];
  let cur = '';
  for (const word of par.split(' ')) {
    if (!word) continue;
    const tryLine = cur ? cur + ' ' + word : word;
    if (measure(tryLine, size) <= maxW) { cur = tryLine; continue; }
    if (cur) out.push(cur);
    cur = '';
    if (measure(word, size) <= maxW) { cur = word; continue; }
    if (info) info.broken = true;
    let piece = '';
    for (const ch of word) {
      if (piece && measure(piece + ch, size) > maxW) { out.push(piece); piece = ''; }
      piece += ch;
    }
    cur = piece;
  }
  if (cur) out.push(cur);
  return out;
}

// Lay the text out on the board: the first line is the name (bigger, unless it is the only one), the rest under it;
// the largest size at which everything fits word-wrapped to the board's width without breaking a word (failing that,
// the largest at which it fits at all, words broken between letters); if even the smallest size cannot hold it all, as
// many lines as fit with an ellipsis on the last. measure(text, sizePx) -> width in px.
// Returns {lines: [{t, size, y (centre), w}], size, cut, broken} in SIGN_W x SIGN_H pixels.
export function layoutSign(text, style, measure, opts = {}) {
  const st = STYLES[style] || STYLES[0];
  const W = opts.w || SIGN_W, H = opts.h || SIGN_H;
  const mx = W * (st.frame ? 0.075 : 0.055), my = H * (st.frame ? 0.1 : 0.075);
  const maxW = W - 2 * mx, maxH = H - 2 * my;
  const pars = signLines(text, style);
  if (!pars.length) return { lines: [], size: 0, cut: false };
  const titleK = pars.length > 1 ? (st.title || 1.32) : 1;
  const lead = 1.14;
  const minS = Math.max(9, H * 0.085), maxS = H * (pars.length > 1 ? 0.3 : 0.4);
  const spacing = (sz) => (st.spacing || 0) * sz / 30;
  const meas = (t, sz) => measure(t, sz) + spacing(sz) * Math.max(0, [...t].length - 1);
  const build = (s, info) => {
    const lines = [];
    pars.forEach((p, i) => {
      const sz = i === 0 ? s * titleK : s;
      for (const t of wrap(p, sz, maxW, meas, info)) lines.push({ t, size: sz, gap: i === 1 && lines.length ? s * 0.18 : 0 });
    });
    return lines;
  };
  const height = (lines) => lines.reduce((a, l) => a + l.size * lead + l.gap, 0);
  // from the largest size down: the first at which it all fits with whole words wins; else the first at which it fits
  let s = maxS / titleK, pick = null, fits = null, last = null;
  for (let k = 0; k < 80; k++) {
    const info = { broken: false };
    last = { s, lines: build(s, info), broken: info.broken };
    const ok = height(last.lines) <= maxH;
    if (ok && !info.broken) { pick = last; break; }
    if (ok && !fits) fits = last;
    if (s * 0.94 < minS) break;
    s *= 0.94;
  }
  pick = pick || fits || last;
  s = pick.s;
  let lines = pick.lines;
  const broken = pick.broken;
  let cut = false;
  if (height(lines) > maxH) {
    // too much for the board: the lines that fit, the last one ending in an ellipsis
    cut = true;
    const keep = [];
    let hsum = 0;
    for (const l of lines) { if (hsum + l.size * lead + l.gap > maxH) break; hsum += l.size * lead + l.gap; keep.push(l); }
    if (!keep.length) keep.push(lines[0]);
    const last = keep[keep.length - 1];
    let t = last.t;
    while (t && meas(t + '…', last.size) > maxW) t = t.slice(0, -1);
    last.t = t.replace(/\s+$/, '') + '…';
    lines = keep;
  }
  const total = height(lines);
  let y = (H - total) / 2;
  const out = lines.map((l) => {
    y += l.gap;
    const o = { t: l.t, size: Math.round(l.size * 10) / 10, y: y + l.size * lead / 2, w: meas(l.t, l.size) };
    y += l.size * lead;
    return o;
  });
  return { lines: out, size: s, cut, broken, mx, my };
}

// The lost age's script for a legend carved in stone: a rune for every letter (the same letter, the same rune), rows
// of them under the site's name. A rune is strokes between the points of a 3 x 4 grid (x 0..2, y 0..3): mostly a stave
// with one or two branches, now and then a diamond or a pair of staves.
const BRANCHES = [[1, 0, 2, 1], [1, 0, 0, 1], [1, 1, 2, 2], [1, 1, 0, 2], [1, 2, 2, 1], [1, 2, 0, 1], [1, 1, 2, 0], [1, 1, 0, 0],
  [1, 2, 2, 3], [1, 2, 0, 3], [0, 1, 2, 1], [0, 2, 2, 2]];
export function runeOf(ch) {
  const c = ch.toLowerCase().charCodeAt(0);
  const h = hash3(c, 17, 101);
  const kind = h % 7;
  if (kind === 0) return [[1, 0, 2, 1], [2, 1, 1, 2], [1, 2, 0, 1], [0, 1, 1, 0], [1, 2, 1, 3]];       // a diamond on a foot
  if (kind === 1) return [[0, 0, 0, 3], [2, 0, 2, 3], [[0, 1, 2, 2], [0, 2, 2, 1], [0, 1, 2, 1], [0, 0, 2, 1]][(h >>> 4) % 4]];
  const out = [[1, 0, 1, 3]];
  const a = (h >>> 4) % 12, b = (h >>> 9) % 12;
  out.push(BRANCHES[a]);
  if ((h >>> 14) & 1 && b !== a) out.push(BRANCHES[b]);
  return out;
}

// rows of runes for a legend (letters only, a gap for every space), as many as fit: [[rune strokes | null], ...]
export function runeRows(text, perRow, rows) {
  const out = [];
  let row = [];
  for (const ch of String(text || '')) {
    if (/\s/.test(ch)) { if (row.length && row[row.length - 1] !== null) row.push(null); }
    else if (/[\p{L}\p{N}]/u.test(ch)) row.push(runeOf(ch));
    else continue;
    if (row.length >= perRow) { out.push(row); row = []; if (out.length >= rows) return out; }
  }
  if (row.length && out.length < rows) out.push(row);
  return out;
}
