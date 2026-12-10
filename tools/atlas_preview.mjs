// Render the procedural block textures to PNG contact sheets, without a browser.
//
//   python3 -c "import json,sys; sys.path.insert(0,'.'); from sentient.app import App" ...   (see below)
//   node tools/atlas_preview.mjs registry.json out_dir [filter]
//
// registry.json: {"blocks": [...], "stations": [...]} as served by /api/registry (tools/dump_registry.py writes it).
// Writes out_dir/atlas_<n>.png pages (8 x 8 textures at 4x) and prints which texture is where.  An optional
// filter keeps only texture names containing that text.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { buildBlockTextures, hasPainter, S } from '../web/js/textures.js';

const [regPath, outDir, filter] = process.argv.slice(2);
const reg = JSON.parse(fs.readFileSync(regPath, 'utf8'));
const t0 = Date.now();
const tex = buildBlockTextures(reg.blocks, reg.stations);
console.log(`painted ${tex.count} textures (${S}x${S}) in ${Date.now() - t0} ms`);
const missing = tex.names.filter((n) => !hasPainter(n));
if (missing.length) console.log('no painter (fallback used):', missing.join(', '));
fs.mkdirSync(outDir, { recursive: true });

function png(w, h, rgba) {
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) { raw[y * (w * 4 + 1)] = 0; rgba.copy ? rgba.copy(raw, y * (w * 4 + 1) + 1, y * w * 4, (y + 1) * w * 4) : raw.set(rgba.subarray(y * w * 4, (y + 1) * w * 4), y * (w * 4 + 1) + 1); }
  const chunk = (type, data) => {
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const crc = Buffer.alloc(4); crc.writeUInt32BE(zlib.crc32(td) >>> 0);
    return Buffer.concat([len, td, crc]);
  };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 6; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

const idx = tex.names.map((n, i) => [n, i]).filter(([n]) => !filter || n.includes(filter));
const COLS = 8, ROWS = 8, SC = 4, PAD = 6, CELL = S * SC + PAD;
for (let page = 0; page * COLS * ROWS < idx.length; page++) {
  const items = idx.slice(page * COLS * ROWS, (page + 1) * COLS * ROWS);
  const W = COLS * CELL + PAD, Hh = Math.ceil(items.length / COLS) * CELL + PAD;
  const img = new Uint8Array(W * Hh * 4);
  for (let k = 0; k < W * Hh; k++) { const c = ((k % W >> 4) + ((k / W | 0) >> 4)) % 2 ? 58 : 46; img[k * 4] = c; img[k * 4 + 1] = c; img[k * 4 + 2] = c + 6; img[k * 4 + 3] = 255; }
  const lines = [];
  items.forEach(([name, layer], j) => {
    const gx = PAD + (j % COLS) * CELL, gy = PAD + Math.floor(j / COLS) * CELL;
    for (let y = 0; y < S * SC; y++) for (let x = 0; x < S * SC; x++) {
      const si = (layer * S * S + Math.floor(y / SC) * S + Math.floor(x / SC)) * 4;
      const a = tex.data[si + 3] / 255;
      const di = ((gy + y) * W + gx + x) * 4;
      for (let c = 0; c < 3; c++) img[di + c] = Math.round(tex.data[si + c] * a + img[di + c] * (1 - a));
    }
    lines.push(`${j % COLS},${Math.floor(j / COLS)} ${name}`);
  });
  const file = path.join(outDir, `atlas_${page}.png`);
  fs.writeFileSync(file, png(W, Hh, Buffer.from(img.buffer)));
  console.log(`${file}: ${lines.join(' | ')}`);
}
