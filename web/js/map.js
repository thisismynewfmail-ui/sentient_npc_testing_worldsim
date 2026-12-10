// World map: the server's terrain map image, towns, roads and rivers, with pan, zoom, markers and
// a detailed view of loaded chunks near you.
import { h, panel, clear, titleCase } from './util.js';

const TYPE_ICON = { metropolis: '◆', city: '◆', town: '■', village: '▪', hamlet: '·', fortress: '♖', monastery: '✠',
  mining: '⚒', fishing: '⚓', farm: '❀', industrial: '⚙', camp: '△', ruins: '☠' };

export class MapWindow {
  constructor(game) {
    this.game = game;
    this.kind = 'map';
    this.el = panel('World Map', { id: 'mapwin', extra: h('span', { class: 'legend' }, 'Drag to pan • wheel to zoom • double-click to centre on you') });
    this.canvas = h('canvas');
    this.info = h('div', { class: 'legend', style: { padding: '6px 2px' } });
    this.el.body.style.display = 'flex';
    this.el.body.style.flexDirection = 'column';
    this.el.body.style.flex = '1';
    this.el.body.appendChild(this.canvas);
    this.el.body.appendChild(this.info);
    this.img = new Image();
    this.img.onload = () => this.draw();
    this.img.src = '/api/worldmap.png?' + Date.now();
    const p = game.player.pos;
    this.cx = p[0]; this.cz = p[2];
    this.scale = 0.5;      // pixels per block
    this._bind();
    setTimeout(() => this.draw(), 30);
  }
  refresh() { this.draw(); }
  _bind() {
    let drag = null;
    this.canvas.addEventListener('mousedown', (e) => { drag = [e.clientX, e.clientY, this.cx, this.cz]; this.canvas.style.cursor = 'grabbing'; });
    window.addEventListener('mouseup', () => { drag = null; this.canvas.style.cursor = 'grab'; });
    window.addEventListener('mousemove', (e) => {
      if (drag) { this.cx = drag[2] - (e.clientX - drag[0]) / this.scale; this.cz = drag[3] - (e.clientY - drag[1]) / this.scale; this.draw(); }
      const r = this.canvas.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        const wx = this.cx + (e.clientX - r.left - r.width / 2) / this.scale, wz = this.cz + (e.clientY - r.top - r.height / 2) / this.scale;
        this.hover = [wx, wz];
        this._info();
      }
    });
    // (the largest worlds zoom out further: the whole map fits the window)
    const minScale = () => Math.min(0.08, 0.9 * Math.min(this.canvas.clientWidth || 800, this.canvas.clientHeight || 600) / ((this.game.mapInfo && this.game.mapInfo.size) || 4096));
    this.canvas.addEventListener('wheel', (e) => { e.preventDefault(); this.scale = Math.max(minScale(), Math.min(8, this.scale * (e.deltaY < 0 ? 1.25 : 0.8))); this.draw(); }, { passive: false });
    this.canvas.addEventListener('dblclick', () => { const p = this.game.player.pos; this.cx = p[0]; this.cz = p[2]; this.draw(); });
  }
  _info() {
    const mi = this.game.mapInfo;
    if (!mi || !this.hover) return;
    const [x, z] = this.hover;
    let best = null;
    for (const t of mi.towns) { const d = Math.hypot(t.x - x, t.z - z); if (d < Math.max(t.r, 12 / this.scale) && (!best || d < best[0])) best = [d, t]; }
    clear(this.info).appendChild(document.createTextNode(`x ${Math.round(x)}  z ${Math.round(z)}` + (best ? `  —  ${best[1].name}: ${titleCase(best[1].type)}, ${titleCase(best[1].culture)}${best[1].destroyed ? ' (ruined)' : ''}, population ${best[1].pop}` : '')));
  }
  draw() {
    const c = this.canvas;
    const w = c.clientWidth, hh = c.clientHeight;
    if (!w || !hh) return;
    if (c.width !== w || c.height !== hh) { c.width = w; c.height = hh; }
    const g = c.getContext('2d');
    g.imageSmoothingEnabled = false;
    g.fillStyle = '#0b0e10'; g.fillRect(0, 0, w, hh);
    const mi = this.game.mapInfo;
    const size = mi ? mi.size : 4096;
    const toX = (x) => w / 2 + (x - this.cx) * this.scale, toY = (z) => hh / 2 + (z - this.cz) * this.scale;
    if (this.img.complete && this.img.naturalWidth) {
      const k = size / this.img.naturalWidth;
      g.drawImage(this.img, toX(0), toY(0), size * this.scale, size * this.scale);
      void k;
    }
    // loaded chunks drawn at block resolution when zoomed in
    if (this.scale >= 1.5) {
      const world = this.game.world, reg = this.game.reg, avg = this.game.tex.avg, idx = this.game.tex.index;
      for (const ch of world.chunks.values()) {
        if (!ch.ids) continue;
        for (let lx = 0; lx < 16; lx++) for (let lz = 0; lz < 16; lz++) {
          const y = Math.max(0, ch.height[(lz << 4) | lx] - 1);
          const id = ch.ids[((lx << 4) | lz) * 128 + y];
          if (!id) continue;
          const b = reg.blocks[id];
          const tn = b.tex.top || b.tex.all || b.tex.side;
          const col = avg[idx.get(tn) || 0];
          const shade = 0.75 + (y % 8) * 0.03;
          g.fillStyle = `rgb(${col[0] * shade | 0},${col[1] * shade | 0},${col[2] * shade | 0})`;
          g.fillRect(toX(ch.cx * 16 + lx), toY(ch.cz * 16 + lz), Math.ceil(this.scale), Math.ceil(this.scale));
        }
      }
    }
    if (mi) {
      g.lineWidth = Math.max(1, this.scale * 1.5);
      g.strokeStyle = 'rgba(90,150,230,0.8)';
      for (const r of mi.rivers || []) { g.beginPath(); r.pts.forEach((p, i) => (i ? g.lineTo(toX(p[0]), toY(p[1])) : g.moveTo(toX(p[0]), toY(p[1])))); g.stroke(); }
      g.strokeStyle = 'rgba(200,170,120,0.75)';
      g.lineWidth = Math.max(1, this.scale);
      for (const r of mi.roads || []) { g.beginPath(); r.pts.forEach((p, i) => (i ? g.lineTo(toX(p[0]), toY(p[1])) : g.moveTo(toX(p[0]), toY(p[1])))); g.stroke(); }
      const civ = {};
      for (const cv of mi.civs || []) civ[cv.id] = cv;
      g.textAlign = 'center';
      for (const t of mi.towns) {
        const x = toX(t.x), y = toY(t.z);
        if (x < -40 || y < -40 || x > w + 40 || y > hh + 40) continue;
        const col = t.destroyed ? '#777' : (civ[t.civ] && civ[t.civ].color) || '#e0c07a';
        g.strokeStyle = col; g.globalAlpha = 0.5;
        g.beginPath(); g.arc(x, y, Math.max(3, t.r * this.scale), 0, 7); g.stroke();
        g.globalAlpha = 1;
        g.fillStyle = col; g.font = (this.scale > 0.4 ? 14 : 11) + 'px Georgia';
        g.fillText(TYPE_ICON[t.type] || '▪', x, y + 5);
        if (this.scale > 0.22 || ['city', 'metropolis'].includes(t.type)) {
          g.font = '12px Georgia'; g.fillStyle = '#000'; g.fillText(t.name, x + 1, y - 9);
          g.fillStyle = t.destroyed ? '#aaa' : '#f0e6d0'; g.fillText(t.name, x, y - 10);
        }
      }
    }
    // markers and the player
    const mk = this.game.mapMarker;
    if (mk) { g.fillStyle = '#ff4a3d'; g.beginPath(); g.arc(toX(mk.x), toY(mk.z), 6, 0, 7); g.fill(); g.fillText(mk.label || '', toX(mk.x), toY(mk.z) - 10); }
    const p = this.game.player;
    const px = toX(p.pos[0]), py = toY(p.pos[2]);
    g.save(); g.translate(px, py); g.rotate(-p.yaw);
    g.fillStyle = '#ffffff'; g.strokeStyle = '#000'; g.lineWidth = 2;
    g.beginPath(); g.moveTo(0, -10); g.lineTo(6, 7); g.lineTo(0, 3); g.lineTo(-6, 7); g.closePath(); g.stroke(); g.fill();
    g.restore();
    for (const e of this.game.entities.map.values()) {
      if (!e.pos || !e.last) continue;
      if (e.last.type === 'npc') g.fillStyle = e.last.party ? '#79ffa0' : '#56d6e8';
      else if (e.last.type === 'creature') g.fillStyle = e.last.hostile ? '#ff4a3d' : '#d8c070';
      else continue;
      g.fillRect(toX(e.pos[0]) - 2, toY(e.pos[2]) - 2, 4, 4);
    }
    // scale bar
    const meters = 100 * Math.pow(10, Math.floor(Math.log10(120 / this.scale / 100 + 1e-9)));
    g.fillStyle = '#ddd'; g.fillRect(16, hh - 20, meters * this.scale, 3); g.font = '11px Consolas'; g.textAlign = 'left'; g.fillText(meters + ' m', 16, hh - 26);
  }
}
