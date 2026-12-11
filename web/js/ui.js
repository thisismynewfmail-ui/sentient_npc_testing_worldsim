// The HUD - Rust & Bloom's instruments - and the window manager, item slots with drag & drop, and tooltips.
//
// Bottom left, the vitals cluster: a round brass dial whose three rings are your health, blood and stamina (the number
// in its heart is your health), the mode buttons on its rim (Live, Overseer = the F6 view, Creative = F4: lit for the
// one you are in, and clickable whenever the mouse is free), your purse under it; beside it the tray - no box of its own,
// each part an instrument: your portrait in a brass cameo, live (selfview.js: breathing, blinking, glancing the way you
// turn, its face and body showing how you are and what just happened to you, a thought bubble with what troubles you
// most) and glowing with your mood, the wellbeing gauge (a mood word and
// how well it is going on the whole) and six gauges for your needs - a brass medallion with the need's icon, a nameplate
// with its name and value in clear figures, a glass tube filling red to green, arrows while it rises or falls - and
// above the tray the conditions you are in (pain, bleeding, drink, out of breath, a drawn weapon...).
// In creative mode the tray folds away into the dial, the rings draw back and the dial turns its bloom face to you.
// Top: the compass with your heading, the day wheel and the date on its left, the weather on its right. Top right:
// where you are and what people call you, then the notices. Bottom: subtitles, the held item, the hotbar.
import { h, clear, clamp, fmtMoney, titleCase } from './util.js';
import { itemIcon } from './sprites.js';
import { keyName } from './input.js';
import { Portrait } from './portrait.js';
import { SelfView } from './selfview.js';
import { icon, iconUrl, kindIcon, weatherIcon, SEASON_ICON } from './icons.js';

// your needs, as the tray shows them: [key, label, icon, how well it is going (1: all is well)]
const NEEDS = [
  ['hunger', 'Food', 'food', (u) => u.hunger ?? 1],
  ['thirst', 'Water', 'water', (u) => u.thirst ?? 1],
  ['energy', 'Energy', 'energy', (u) => u.energy ?? 1],
  ['temp', 'Warmth', 'warmth', (u) => clamp(1 - Math.abs((u.temp ?? 37) - 37) / 4)],
  ['hygiene', 'Hygiene', 'hygiene', (u) => u.hygiene ?? 1],
  ['bladder', 'Bladder', 'bladder', (u) => 1 - (u.bladder || 0)],
];
const BAD_TAGS = ['thief', 'murderer', 'thug', 'enemy', 'traitor', 'kidnapper', 'captor'];
const GOOD_TAGS = ['hero', 'friend', 'benefactor', 'healer'];
const TREND_S = 6;                                // the needs' arrows: their slope over this many seconds
const COMPASS_W = 320, DEG_PX = 2;                // the compass strip: 2 px a degree (beacon.js places the marker likewise)
const CARD = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];

// red (0) - amber - green (1): the colour itself, and a glass tube's fill of it (lit from above)
function goodRgb(v) {
  const stops = [[0, [232, 72, 60]], [0.45, [240, 178, 74]], [1, [127, 214, 106]]];
  v = clamp(v);
  let i = 0;
  while (i < stops.length - 2 && v > stops[i + 1][0]) i++;
  const [a0, c0] = stops[i], [a1, c1] = stops[i + 1];
  const t = (v - a0) / (a1 - a0);
  return c0.map((x, k) => Math.round(x + (c1[k] - x) * t));
}
function goodColour(v) {
  const c = goodRgb(v);
  const hi = c.map((x) => Math.min(255, Math.round(x + (255 - x) * 0.45)));
  const lo = c.map((x) => Math.round(x * 0.72));
  return `linear-gradient(180deg, rgb(${hi}) 0%, rgb(${c}) 45%, rgb(${lo}) 100%)`;
}
// how it is going on the whole, in a word (the wellbeing gauge)
const MOODS = [[0.85, 'Thriving'], [0.68, 'Content'], [0.5, 'Getting by'], [0.32, 'Uneasy'], [0.16, 'Struggling'], [-1, 'Miserable']];
const moodWord = (v) => MOODS.find(([t]) => v >= t)[1];

// an arc of the dial's rings: from angle a0 to a1 (degrees, clockwise, 0 = east) about (100, 100)
function arc(r, a0 = 135, a1 = 405) {
  const p = (a) => [(100 + r * Math.cos(a * Math.PI / 180)).toFixed(2), (100 + r * Math.sin(a * Math.PI / 180)).toFixed(2)];
  const [x0, y0] = p(a0), [x1, y1] = p(a1);
  return `M${x0} ${y0}A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1} ${y1}`;
}
const at = (r, a) => [100 + r * Math.cos(a * Math.PI / 180), 100 + r * Math.sin(a * Math.PI / 180)];

// the dial: a brass bezel with bolts and patina, a dark glass face, three rings (health, blood, stamina) with their
// icons at the start, the bloom ring of creative mode, and the medallion at its heart
function dialSvg() {
  const bolts = [];
  for (let k = 0; k < 12; k++) {
    const [x, y] = at(91, k * 30 + 15);
    bolts.push(`<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.4" fill="url(#rbBolt)" stroke="#120d08" stroke-width="1"/>`);
  }
  const ticks = [];
  for (let k = 0; k <= 30; k++) {
    const a = 135 + k * 9, [x0, y0] = at(k % 5 ? 81 : 79.5, a), [x1, y1] = at(84, a);
    ticks.push(`<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}" stroke="${k % 5 ? 'rgba(241,211,142,.45)' : 'rgba(255,236,190,.85)'}" stroke-width="${k % 5 ? 1 : 1.6}"/>`);
  }
  const ring = (cls, r, w, grad) => `<path d="${arc(r)}" fill="none" stroke="rgba(0,0,0,.6)" stroke-width="${w + 3}" stroke-linecap="round"/>`
    + `<path d="${arc(r)}" fill="none" stroke="rgba(255,240,200,.06)" stroke-width="${w}" stroke-linecap="round"/>`
    + `<path class="arc-v ${cls}" d="${arc(r)}" fill="none" stroke="url(#${grad})" stroke-width="${w}" stroke-linecap="round" pathLength="100" stroke-dasharray="100 100" stroke-dashoffset="0"/>`;
  const cap = (name, r, a, s) => { const [x, y] = at(r, a); return `<image href="${iconUrl(name)}" x="${(x - s / 2).toFixed(1)}" y="${(y - s / 2).toFixed(1)}" width="${s}" height="${s}"/>`; };
  return `<svg viewBox="0 0 200 200" aria-hidden="true">
  <defs>
    <linearGradient id="rbRim" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff0c4"/><stop offset=".22" stop-color="#d8ad62"/><stop offset=".55" stop-color="#8a6a36"/><stop offset=".8" stop-color="#b99050"/><stop offset="1" stop-color="#4e3618"/></linearGradient>
    <radialGradient id="rbRust" cx=".78" cy=".82" r=".55"><stop offset="0" stop-color="#9a3c16" stop-opacity=".75"/><stop offset=".6" stop-color="#7a2c10" stop-opacity=".35"/><stop offset="1" stop-color="#7a2c10" stop-opacity="0"/></radialGradient>
    <radialGradient id="rbFace" cx=".42" cy=".36" r=".72"><stop offset="0" stop-color="#3a3529"/><stop offset=".7" stop-color="#16140f"/><stop offset="1" stop-color="#0a0907"/></radialGradient>
    <radialGradient id="rbCore" cx=".4" cy=".35" r=".75"><stop offset="0" stop-color="#3b3427"/><stop offset="1" stop-color="#0e0c09"/></radialGradient>
    <radialGradient id="rbBolt" cx=".35" cy=".3" r=".8"><stop offset="0" stop-color="#fff4d0"/><stop offset=".45" stop-color="#c9a160"/><stop offset="1" stop-color="#4e3618"/></radialGradient>
    <linearGradient id="rbHp" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#ff5a4a"/><stop offset="1" stop-color="#ffb4a4"/></linearGradient>
    <linearGradient id="rbBlood" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#7a0c18"/><stop offset="1" stop-color="#e2333c"/></linearGradient>
    <linearGradient id="rbSta" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#d0701a"/><stop offset="1" stop-color="#ffe8a0"/></linearGradient>
    <linearGradient id="rbBloom" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffc4dc"/><stop offset=".5" stop-color="#f283ae"/><stop offset="1" stop-color="#8ddc72"/></linearGradient>
  </defs>
  <circle cx="100" cy="100" r="99" fill="#120d08"/>
  <circle cx="100" cy="100" r="97" fill="url(#rbRim)"/>
  <circle cx="100" cy="100" r="97" fill="url(#rbRust)"/>
  <circle cx="148" cy="160" r="7" fill="#4fb894" opacity=".28"/><circle cx="160" cy="146" r="4" fill="#4fb894" opacity=".3"/><circle cx="34" cy="58" r="3.5" fill="#4fb894" opacity=".22"/>
  <circle cx="100" cy="100" r="92" fill="none" stroke="rgba(255,240,200,.35)" stroke-width="1"/>
  ${bolts.join('')}
  <circle cx="100" cy="100" r="86.5" fill="#120d08"/>
  <circle cx="100" cy="100" r="85" fill="url(#rbFace)"/>
  <circle cx="100" cy="100" r="85" fill="none" stroke="rgba(0,0,0,.6)" stroke-width="4"/>
  ${ticks.join('')}
  ${ring('hp', 71, 9, 'rbHp')}${ring('bl', 59, 7, 'rbBlood')}${ring('st', 49, 6, 'rbSta')}
  <g class="bloomring"><circle cx="100" cy="100" r="69" fill="none" stroke="url(#rbBloom)" stroke-width="3.5" stroke-dasharray="7 9" stroke-linecap="round"/>
    <circle cx="100" cy="100" r="56" fill="none" stroke="url(#rbBloom)" stroke-width="2" stroke-dasharray="2 7" stroke-linecap="round" opacity=".8"/></g>
  ${cap('health', 71, 121, 15)}${cap('blood', 59, 111, 13)}${cap('stamina', 49, 99, 12)}
  <circle cx="100" cy="100" r="42" fill="#120d08"/>
  <circle cx="100" cy="100" r="40.5" fill="url(#rbRim)"/>
  <circle cx="100" cy="100" r="36" fill="url(#rbCore)"/>
  <circle cx="100" cy="100" r="36" fill="none" stroke="rgba(0,0,0,.5)" stroke-width="3"/>
</svg>`;
}

// the day wheel: the sky turning behind a little hill - the sun up by day, the moon and stars by night
function dayWheelSvg() {
  const stars = [[12, 30], [27, 33], [20, 36], [8, 25], [32, 26]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r=".8" fill="#fff6d8"/>`).join('');
  return `<svg viewBox="0 0 40 40" aria-hidden="true">
  <defs>
    <linearGradient id="rbSky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5fb4ea"/><stop offset=".9" stop-color="#ffe2a0"/></linearGradient>
    <linearGradient id="rbNight" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#070b1c"/><stop offset="1" stop-color="#1c2c58"/></linearGradient>
    <radialGradient id="rbSun" cx=".4" cy=".35" r=".7"><stop offset="0" stop-color="#fff6c8"/><stop offset=".6" stop-color="#ffb64c"/><stop offset="1" stop-color="#d0601a"/></radialGradient>
  </defs>
  <g class="disc">
    <circle cx="20" cy="20" r="20" fill="url(#rbNight)"/>
    <path d="M0 20A20 20 0 0 1 40 20z" fill="url(#rbSky)"/>
    <circle cx="20" cy="7.6" r="4.4" fill="url(#rbSun)" stroke="#8a3c12" stroke-width=".8"/>
    <path d="M19 27.8a5 5 0 1 0 4.6 7.4 4 4 0 0 1-4.6-7.4z" fill="#f6efd0"/>${stars}
  </g>
  <path d="M0 23c5-3 9-3.4 13-1.6 3-2.6 7.6-3.4 12-1.2 4-1.6 9-1.2 15 1.4V40H0z" fill="#21341d"/>
  <path d="M0 23c5-3 9-3.4 13-1.6 3-2.6 7.6-3.4 12-1.2 4-1.6 9-1.2 15 1.4" fill="none" stroke="#5fae4e" stroke-width="1.1"/>
  <path d="M20 .8l-2.6 3.6h5.2z" fill="#f1d38e" stroke="#120d08" stroke-width=".8"/>
</svg>`;
}

export class UI {
  constructor(game) {
    this.game = game;
    this.root = document.getElementById('ui');
    this.windows = [];
    this.drag = null;
    this.trend = {};             // need -> [[time, value]...]: how fast each need is moving (the tray's arrows)
    this.condEls = new Map();    // condition key -> its chip
  }

  init() {
    const g = this.game;
    this.hud = h('div', { id: 'hud', class: 'hidden' },
      h('div', { id: 'vignette' }), h('div', { id: 'underwater' }), h('div', { id: 'damageflash' }), h('div', { id: 'blackout' }),
      this.crosshair = h('div', { id: 'crosshair' }, h('i', { class: 'ch-t' }), h('i', { class: 'ch-r' }), h('i', { class: 'ch-b' }), h('i', { class: 'ch-l' }), h('i', { class: 'ch-d' })),
      this.targetEl = h('div', { id: 'target' }),
      this.breakbar = h('div', { id: 'breakbar', class: 'hidden' }, h('div')),
      this.topbar = h('div', { id: 'topbar' },
        h('div', { class: 'pod pod-clock' }, this.dayWheel = h('div', { class: 'daywheel', html: dayWheelSvg() }),
          h('div', { class: 'pod-txt' }, this.clockEl = h('div', { class: 'pod-main' }, '--:--'), this.dateEl = h('div', { class: 'pod-sub' }))),
        h('div', { class: 'compass-wrap' },
          this.compass = h('div', { id: 'compass' }, this.strip = h('div', { class: 'strip' }), h('div', { class: 'needle' })),
          this.headingEl = h('div', { class: 'heading' }, 'N 0°')),
        h('div', { class: 'pod pod-weather' }, this.wxIcon = icon('sun'),
          h('div', { class: 'pod-txt' }, this.weatherEl = h('div', { class: 'pod-main' }, ''), this.tempEl = h('div', { class: 'pod-sub' })))),
      this.modestyEl = h('div', { id: 'modesty' }),
      this.rightCol = h('div', { id: 'rightcol' },
        this.status = h('div', { id: 'status' }),
        this.creativeEl = h('div', { id: 'creativebadge', class: 'hidden' }, icon('creative'), h('span', { class: 'cb-t' }, 'CREATIVE'),
          h('span', { class: 'fly' }, icon('fly'), this.flyTxt = h('span'))),
        this.notes = h('div', { id: 'notify' })),
      this.chatEl = h('div', { id: 'chat' }),
      this.subtitle = h('div', { id: 'subtitle' }),
      this.heldName = h('div', { id: 'helditem' }),
      this.meters = h('div', { id: 'meters' }),
      this.hotbar = h('div', { id: 'hotbar' }),
      this.sleepEl = h('div', { id: 'sleepfx' }, icon('sleep'), h('div', {}, 'SLEEPING'), h('div', { class: 'zz' }, 'z  z  z')),
      this.canister = h('div', { id: 'canister', class: 'hidden' },
        h('div', { class: 'can-title' }, icon('capsule'), 'CAPSULES'), this.canSlots = h('div', { class: 'can-slots' }), this.canHint = h('div', { class: 'can-hint' })),
      this.viewEl = h('div', { id: 'viewshift' }, h('div', { class: 'vs-ring' }), h('div', { class: 'vs-blades' })),
      this.modeCardEl = h('div', { id: 'modecard' }));
    this.root.appendChild(this.hud);
    this._buildCompass();
    this._buildCluster();
    for (let i = 0; i < 9; i++) this.hotbar.appendChild(h('div', { class: 'hslot' }, h('span', { class: 'key' }, i + 1)));
    // chat input
    this.chatIn = h('input', { id: 'chatin', type: 'text', class: 'hidden', maxlength: 300, placeholder: 'Say something (or /command)...' });
    this.chatIn.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const v = this.chatIn.value.trim();
        if (v) this.game.link.send({ t: 'chat', text: v });
        this.closeChat();
        e.preventDefault();
      } else if (e.key === 'Escape') { this.closeChat(); e.preventDefault(); }
      e.stopPropagation();
    });
    this.hud.appendChild(this.chatIn);
    // drag icon and tooltip
    this.dragIcon = h('div', { id: 'dragicon', class: 'hidden' }, h('div', { class: 'icon' }), h('span', { class: 'cnt' }));
    this.tooltip = h('div', { id: 'tooltip', class: 'hidden' });
    document.body.appendChild(this.dragIcon);
    document.body.appendChild(this.tooltip);
    window.addEventListener('mousemove', (e) => {
      if (this.drag) { this.dragIcon.style.left = (e.clientX - 20) + 'px'; this.dragIcon.style.top = (e.clientY - 20) + 'px'; }
      if (!this.tooltip.classList.contains('hidden')) { this.tooltip.style.left = Math.min(window.innerWidth - 310, e.clientX + 16) + 'px'; this.tooltip.style.top = Math.min(window.innerHeight - 160, e.clientY + 12) + 'px'; }
    });
    window.addEventListener('mouseup', (e) => {
      if (!this.drag) return;
      const tgt = document.elementFromPoint(e.clientX, e.clientY);
      const slot = tgt && tgt.closest ? tgt.closest('.slot') : null;
      const d = this.drag;
      this.drag = null;
      this.dragIcon.classList.add('hidden');
      if (slot && slot.dataset.addr) {
        if (slot.dataset.addr !== d.addr) this.game.link.send({ t: 'inv', op: 'xfer', a: d.addr, b: slot.dataset.addr, n: d.n });
      } else if (!tgt || !tgt.closest || !tgt.closest('.panel')) {
        this.game.link.send({ t: 'inv', op: 'drop_ref', a: d.addr, n: d.n });
      }
    });
    this._layout = () => this.layout();
    this.setCreative(!!g.creative);
  }

  // the compass strip: cardinal letters, the points between, a tick every 15 degrees - five turns of it, so it never runs out
  _buildCompass() {
    const frag = [];
    for (let i = -2; i < 3; i++) {
      for (let k = 0; k < 8; k++) {
        const d = k * 45 + i * 360;
        frag.push(h('span', { class: 'cm' + (k === 0 ? ' n' : '') + (k % 2 ? ' ic' : ''), style: { left: (d * DEG_PX) + 'px' } }, CARD[k]));
        for (const t of [15, 30]) frag.push(h('span', { class: 'tk' + (t === 30 ? '' : ' m'), style: { left: ((d + t) * DEG_PX) + 'px' } }));
      }
    }
    for (const el of frag) this.strip.appendChild(el);
  }

  // the vitals cluster: the dial, its mode buttons, the purse, the tray of needs and the conditions above it
  _buildCluster() {
    const g = this.game;
    this.dial = h('div', { class: 'dial', html: dialSvg() });
    const svg = this.dial.firstElementChild;
    this.arcs = { hp: svg.querySelector('.arc-v.hp'), bl: svg.querySelector('.arc-v.bl'), st: svg.querySelector('.arc-v.st') };
    this.hpIcon = icon('health');
    this.hpNum = h('div', { class: 'hp' }, '100');
    this.hpSub = h('div', { class: 'sub' }, 'Health');
    this.dial.appendChild(h('div', { class: 'dial-core' },
      h('div', { class: 'face f-vit' }, this.hpIcon, this.hpNum, this.hpSub),
      h('div', { class: 'face f-cre' }, icon('creative'), h('div', { class: 'sub' }, 'Creative'))));
    // the mode buttons on the dial's rim (their place: round the dial's centre, 96 px out)
    const keys = (a, d) => { const k = ((g.settings.controls.keys || {})[a] || [])[0]; return keyName(k || d); };
    const mode = (kind, ic, angle, hint, fn) => {
      const x = 4 + 90 + Math.cos(angle * Math.PI / 180) * 98 - 23, y = 26 + 90 + Math.sin(angle * Math.PI / 180) * 98 - 23;
      const b = h('div', { class: 'mode-btn hud-click', title: hint, style: { left: x.toFixed(1) + 'px', bottom: y.toFixed(1) + 'px' } }, icon(ic), h('span', { class: 'k' }));
      b.addEventListener('mousedown', (e) => { e.preventDefault(); e.stopPropagation(); try { fn(); } catch (err) { console.error(err); } });
      b.dataset.kind = kind;
      return b;
    };
    this.modeBtns = {
      live: mode('live', 'live', 140, 'Live: first person', () => { if (g.admin && g.admin.active) g.admin.toggle(); }),
      overseer: mode('overseer', 'overseer', 100, 'Overseer view', () => { if (g.admin && !g.admin.active) g.admin.toggle(); }),
      creative: mode('creative', 'creative', 60, 'Creative mode', () => g.link.send({ t: 'creative', on: !g.creative })),
    };
    // (the keys under the buttons follow the bindings, rebound in Settings)
    this.modeKeys = () => {
      for (const [b, t] of [[this.modeBtns.live, 'LIVE'], [this.modeBtns.overseer, keys('admin', 'F6')], [this.modeBtns.creative, keys('creative', 'F4')]]) {
        if (b.lastChild.textContent !== t) b.lastChild.textContent = t;
      }
    };
    this.modeKeys();
    this.modeBtns.live.classList.add('on');
    this.walletEl = h('div', { class: 'wallet' }, icon('coin'), this.walletAmt = h('span', { class: 'amt' }, fmtMoney(0)));
    // the tray: your portrait in its cameo, the wellbeing gauge, a gauge for each need - each its own instrument, a
    // medallion and a nameplate (no box round them all)
    this.portraitCv = h('canvas', { width: 140, height: 160 });
    this.portraitName = h('div', { class: 'pname' }, '');
    // (the cameo: your live portrait, a layer for its looks - frost, a flush, a flash - and a thought bubble beside it)
    this.thought = h('div', { class: 'thought hidden' }, h('span', { class: 'tb tb1' }), h('span', { class: 'tb tb2' }), this.thoughtIc = h('i', { class: 'ri ri-sun' }));
    this.portraitEl = h('div', { class: 'portrait hud-look' }, h('div', { class: 'pframe' }, this.portraitCv, h('div', { class: 'pfx' })), this.portraitName, this.thought);
    const gauge = (cls, ic, label, extra) => {
      const fill = h('div', { class: 'fill' }), num = h('span', { class: 'val' }), tr = h('span', { class: 'tr' });
      const el = h('div', { class: cls }, h('div', { class: 'medal' }, icon(ic)),
        h('div', { class: 'plate' }, h('div', { class: 'top' }, h('span', { class: 'lab' }, label), extra || null, tr, num), h('div', { class: 'tube' }, fill)));
      return { el, fill, num, tr };
    };
    this.wellWord = h('span', { class: 'word' }, '');
    const wb = gauge('wb', 'wellbeing', 'Wellbeing', this.wellWord);
    wb.el.style.setProperty('--i', '0');
    wb.el.title = 'Wellbeing: every need, your health, your blood, pain and sickness, weighed together';
    this.wellEl = wb.el; this.wellFill = wb.fill; this.wellNum = wb.num;
    this.needEls = {};
    const gauges = h('div', { class: 'gauges' }, wb.el);
    NEEDS.forEach(([k, label, ic], i) => {
      const n = gauge('need', ic, label);
      n.el.dataset.k = k;
      n.el.style.setProperty('--i', String(i + 1));
      this.needEls[k] = { row: n.el, fill: n.fill, num: n.num, tr: n.tr };
      gauges.appendChild(n.el);
    });
    this.tray = h('div', { class: 'tray' },
      this.portraitEl,
      gauges);
    this.conds = h('div', { class: 'conds' });
    for (const el of [this.tray, this.conds, this.dial, ...Object.values(this.modeBtns), this.walletEl]) this.meters.appendChild(el);
  }

  // sizes: the whole HUD scales with the window (and on a narrow one the tray leaves your portrait out, so the needs
  // keep their names and figures as large as can be), so the cluster on the left and the hotbar in the middle never meet
  layout() {
    if (!this.hud) return;
    const vw = window.innerWidth, vh = window.innerHeight;
    const fit = (w) => Math.min(1.12, (vw / 2 - 28) / (w + 300), vh / 880);
    let s = fit(620), compact = false;
    if (s < 0.8) { s = fit(532); compact = true; }
    s = Math.max(0.6, s);
    this.hud.style.setProperty('--hs', s.toFixed(3));
    this.hud.classList.toggle('compact', compact);
    this._cHalf = 0;                                   // (the compass's window, measured again on the next frame)
  }

  show(on) {
    this.hud.classList.toggle('hidden', !on);
    if (on) {
      window.addEventListener('resize', this._layout);
      this.layout();
      this.updatePortrait(true);
    } else window.removeEventListener('resize', this._layout);
  }

  // ------------------------------------------------------------------ windows
  isOpen() { return this.windows.length > 0 || !this.chatIn.classList.contains('hidden'); }

  open(el, opts = {}) {
    // one modal at a time unless stacked explicitly (swapping one window for another never hands the mouse back to
    // the game in between - that would lock the pointer just as the new window opens)
    this.game.input.uiMode = true;
    if (!opts.stack) { this._swapping = true; try { this.closeAll(true); } finally { this._swapping = false; } }
    const dim = opts.dim === false ? null : h('div', { class: 'dimmer', onmousedown: () => { if (!opts.sticky) this.close(win); } });
    const win = { el, dim, onclose: opts.onclose, kind: opts.kind };
    el.classList.add('win');
    if (dim) this.root.appendChild(dim);
    this.root.appendChild(el);
    if (el.closeBtn) el.closeBtn.addEventListener('click', () => this.close(win));
    this.windows.push(win);
    this.game.input.uiMode = true;
    this.game.input.unlock();
    const af = el.querySelector('[autofocus]');
    if (af) { af.focus(); setTimeout(() => af.focus(), 60); }
    return win;
  }

  close(win) {
    const i = this.windows.indexOf(win);
    if (i < 0) return;
    this.windows.splice(i, 1);
    win.el.remove();
    if (win.dim) win.dim.remove();
    this.hideTip();
    if (win.onclose) win.onclose();
    if (!this.windows.length && !this._swapping) this.game.onUIClosed();
  }

  closeAll(silent) {
    // every window goes, even if one of them fails to clean up after itself
    for (const w of [...this.windows]) {
      try { this.close(w); } catch (e) {
        console.error('close:', e);
        const i = this.windows.indexOf(w);
        if (i >= 0) this.windows.splice(i, 1);
        if (w.el) w.el.remove();
        if (w.dim) w.dim.remove();
      }
    }
    this.hideTip();
    this.cancelDrag();
  }

  // every frame: nothing left floating that belongs to something no longer there (a tooltip whose slot was redrawn
  // under the mouse never gets its mouseleave; a drag whose window closed never gets its mouseup)
  tick() {
    if (!this.tooltip.classList.contains('hidden') && (!this._tipSrc || !this._tipSrc.isConnected)) this.hideTip();
    if (this.drag && !this.windows.length) this.cancelDrag();
  }

  cancelDrag() {
    this.drag = null;
    if (this.dragIcon) this.dragIcon.classList.add('hidden');
  }

  top() { return this.windows[this.windows.length - 1] || null; }
  find(kind) { return this.windows.find((w) => w.kind === kind) || null; }

  openChat(prefix = '') {
    this.chatIn.classList.remove('hidden');
    this.chatIn.value = prefix;
    this.game.input.uiMode = true;
    this.game.input.unlock();
    setTimeout(() => this.chatIn.focus(), 10);
  }
  closeChat() {
    this.chatIn.classList.add('hidden');
    this.chatIn.blur();
    if (!this.windows.length) this.game.onUIClosed();
  }

  // ------------------------------------------------------------------ HUD updates
  breakProgress(f) {
    this.breakbar.classList.toggle('hidden', f <= 0);
    this.breakbar.firstChild.style.width = Math.round(clamp(f) * 100) + '%';
  }

  notify(kind, text) {
    // the same notice again while it is still showing (a creature biting again and again, a repeated warning):
    // one line with a count that stays up, not a column of copies pushing everything else away
    const key = (kind || '') + '|' + text;
    this._noteLive = this._noteLive || new Map();
    const live = this._noteLive.get(key);
    if (live && live.el.isConnected) {
      live.n += 1;
      live.badge.textContent = '×' + live.n;
      live.badge.style.display = '';
      live.el.style.opacity = '1';
      this.notes.appendChild(live.el);            // the newest goes to the bottom
      this._noteTimers(live, key);
      if (live.entry) { live.entry.text = text + ' (×' + live.n + ')'; live.entry.t = Date.now(); }
      return;
    }
    if (this.selfView) this.selfView.notice(kind);            // (a gift, a death, a discovery: your portrait's face for a moment)
    const badge = h('span', { class: 'count', style: { display: 'none' } });
    const n = h('div', { class: 'note ' + (kind || '') }, icon(kindIcon(kind), 'note-ic'), text, badge);
    this.notes.appendChild(n);
    while (this.notes.children.length > 7) this.notes.firstChild.remove();
    const entry = { kind, text, t: Date.now() };
    const rec = { el: n, badge, n: 1, entry, timers: [] };
    this._noteLive.set(key, rec);
    this._noteTimers(rec, key);
    this.game.journal && this.game.journal.push(entry);
  }

  _noteTimers(rec, key) {
    for (const t of rec.timers) clearTimeout(t);
    rec.timers = [
      setTimeout(() => { rec.el.style.opacity = '0'; rec.el.style.transform = 'translateX(24px)'; }, 5500),
      setTimeout(() => { rec.el.remove(); if (this._noteLive.get(key) === rec) this._noteLive.delete(key); }, 6400),
    ];
    if (rec.el.style) rec.el.style.transform = '';
  }

  chat(who, text, cls = '') {
    if (this.selfView && who && who === this.game.playerName) this.selfView.speak(text);     // (your portrait says it too)
    const line = h('div', { class: 'line ' + cls }, h('span', { class: 'who' }, who + ': '), text);
    this.chatEl.appendChild(line);
    while (this.chatEl.children.length > 9) this.chatEl.firstChild.remove();
    setTimeout(() => { line.style.opacity = '0'; }, 15000);
    setTimeout(() => line.remove(), 16500);
  }

  say(name, text) {
    if (this.game.settings.gameplay.subtitles === false) return;
    clear(this.subtitle).appendChild(h('span', {}, h('span', { class: 'who' }, name + ': '), text));
    clearTimeout(this._subT);
    this._subT = setTimeout(() => clear(this.subtitle), 2500 + text.length * 55);
  }

  damageFlash(v) {
    const el = document.getElementById('damageflash');
    el.style.transition = 'none'; el.style.opacity = String(clamp(v));
    requestAnimationFrame(() => { el.style.transition = 'opacity 0.8s'; el.style.opacity = '0'; });
  }

  updateHotbar(inv) {
    const slots = inv.slots || [];
    for (let i = 0; i < 9; i++) {
      const el = this.hotbar.children[i];
      el.classList.toggle('sel', i === inv.hotbar);
      const it = slots[i];
      const key = it ? it.k + ':' + it.n + ':' + (it.d ?? '') + ':' + (it.col || '') : '';
      if (el.dataset.key !== key) {
        if (el.dataset.key && it && el.dataset.key.split(':')[0] === it.k && +el.dataset.key.split(':')[1] < it.n) { el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump'); }
        el.dataset.key = key;
        for (const c of [...el.children]) if (!c.classList.contains('key')) c.remove();
        if (it) for (const c of slotContent(this.game, it)) el.appendChild(c);
      }
    }
    const held = slots[inv.hotbar];
    const nm = held ? itemName(this.game, held) : '';
    if (nm !== this._heldName) {
      this._heldName = nm;
      this.heldName.textContent = nm;
      this.heldName.style.opacity = '1';
      clearTimeout(this._heldT);
      this._heldT = setTimeout(() => { this.heldName.style.opacity = '0'; }, 2200);
    }
    if (inv.outfit) this.updatePortrait(false);
  }

  // the capsule canister (creative mode): people caught with J, the last one caught set down first
  updateCanister(list, creative, sel) {
    list = list || [];
    sel = sel === undefined || sel === null ? list.length - 1 : sel;
    this.setCreative(creative);
    this.creativeEl.classList.toggle('hidden', !creative);
    this.canister.classList.toggle('hidden', !creative && !list.length);
    this.canister.classList.toggle('dim', !creative);
    const key = list.map((c) => c.id).join(',') + '|' + (creative ? 1 : 0) + '|' + sel;
    if (this._canKey && this._canKey.split('|')[0] === key.split('|')[0] && this._canKey.split('|')[1] === key.split('|')[1]) {
      // only the selection moved: re-highlight without redrawing the portraits
      [...this.canSlots.children].forEach((el, i) => el.classList.toggle('next', i === sel && i < list.length));
      this._canKey = key;
      return;
    }
    if (this._canKey === key) return;
    this._canKey = key;
    clear(this.canSlots);
    list.forEach((c, i) => {
      const cv = h('canvas', { class: 'can-face' });
      this.canSlots.appendChild(h('div', { class: 'can-slot' + (i === sel ? ' next' : '') },
        h('div', { class: 'can-glass' }, cv), h('div', { class: 'can-name' }, (c.name || '?').split(' ')[0])));
      if (c.app) {
        // a still portrait: a few frames from the shared portrait renderer, then it lets go (the picture stays)
        requestAnimationFrame(() => {
          try {
            const pt = new Portrait(cv, { fov: 22, mode: 'bust' });
            pt.setApp(c.app);
            pt.setState({ anim: 'idle', expr: ['content', 0.3] });
            setTimeout(() => pt.dispose(), 700);
          } catch (e) { /* no picture, just the name */ }
        });
      }
    });
    for (let i = list.length; i < 6; i++) this.canSlots.appendChild(h('div', { class: 'can-slot empty' }, h('div', { class: 'can-glass' })));
    const keys = (this.game.settings.controls.keys || {});
    const kn = (a, d) => keyName(((keys[a] || [])[0]) || d);
    this.canHint.textContent = !creative ? kn('creative', 'F4') + ' for creative mode to use them'
      : (list.length ? kn('capsule_prev', 'PageUp') + ' / ' + kn('capsule_next', 'PageDown') + ': choose. ' + kn('capsule', 'KeyJ') + ': set the chosen one down where you look, put them in a Display Stand\'s field, or catch someone'
        : kn('capsule', 'KeyJ') + ': look at someone to catch them');
  }

  // F4: creative mode on or off - the needs fold away into the dial (or unfold out of it), the dial turns its face
  setCreative(on) {
    on = !!on;
    if (this._creative === on) return;
    const first = this._creative === undefined;
    this._creative = on;
    if (!this.hud) return;
    this.hud.classList.toggle('creative', on);
    if (this.modeBtns) this.modeBtns.creative.classList.toggle('on', on);
    this.trend = {};                                   // (held full, or let go: no trend across the change)
    if (first) return;
    if (!on && this.tray) {
      this.tray.classList.remove('unfold');
      void this.tray.offsetWidth;
      this.tray.classList.add('unfold');
      clearTimeout(this._unfoldT);
      this._unfoldT = setTimeout(() => this.tray && this.tray.classList.remove('unfold'), 1500);
    }
    this.modeCard(on ? 'creative' : 'live', on ? 'Creative mode' : 'Survival', on ? 'Your needs are held full - build, fly, catch' : 'Your needs are your own again');
  }

  // creative flight: the badge says so
  setFlying(on) {
    if (!this.creativeEl) return;
    this.creativeEl.classList.toggle('flying', !!on);
    this.flyTxt.textContent = on ? ' · FLYING' : '';
  }

  // F6: the overseer's view or your own eyes - the mode buttons follow, a card says which, the iris turns
  setOverseer(on) {
    if (!this.modeBtns) return;
    this.modeBtns.overseer.classList.toggle('on', !!on);
    this.modeBtns.live.classList.toggle('on', !on);
    this.viewShift();
    if (on) this.modeCard('overseer', 'Overseer view', keyName(((this.game.settings.controls.keys || {}).admin || [])[0] || 'F6') + ' or the Live button to return');
    else this.modeCard('live', 'First person', 'Back in your own eyes');
  }

  viewShift() {
    const v = this.viewEl;
    if (!v) return;
    v.classList.remove('go');
    void v.offsetWidth;
    v.classList.add('go');
  }

  modeCard(ic, title, sub) {
    const c = this.modeCardEl;
    if (!c) return;
    clear(c);
    c.appendChild(icon(ic));
    c.appendChild(h('div', {}, h('div', { class: 'mc-t' }, title), h('div', { class: 'mc-s' }, sub || '')));
    c.classList.remove('go');
    void c.offsetWidth;
    c.classList.add('go');
  }

  updateHud(hud, clock, weather) {
    if (!hud) return;
    this._vitals(hud);
    this._needs(hud);
    if (this.selfView) this.selfView.update(hud, this._wb ?? 1);
    this._conditions(hud);
    this._wallet(hud.wallet || 0);
    if (clock) this._clock(clock);
    if (weather) this._weather(weather, clock || this._lastClock);
    this._status(hud);
    const mod = +hud.modesty || 0;
    const mtxt = mod > 0.6 ? 'You are practically naked - people will stare' : mod > 0.25 ? 'You are not properly dressed' : '';
    if (this._modTxt !== mtxt) {
      this._modTxt = mtxt;
      clear(this.modestyEl);
      if (mtxt) { this.modestyEl.appendChild(icon('garment')); this.modestyEl.appendChild(document.createTextNode(mtxt)); }
    }
    document.getElementById('vignette').style.opacity = String(0.55 + (1 - hud.health) * 0.9);
    document.getElementById('blackout').style.opacity = String(clamp(1 - (hud.conscious ?? 1) * 1.15));
    if (this.modeKeys) this.modeKeys();
  }

  // the dial: health, blood and stamina rings, the health number in its heart
  _vitals(u) {
    const set = (el, v, warn) => {
      if (!el) return;
      v = clamp(v);
      el.style.strokeDashoffset = String((100 - v * 100).toFixed(2));
      el.style.opacity = v < 0.004 ? '0' : '1';
      el.classList.toggle('warn', !!warn);
    };
    set(this.arcs.hp, u.health ?? 1, (u.health ?? 1) < 0.3);
    set(this.arcs.bl, u.blood ?? 1, (u.bleed || 0) > 0.05);
    set(this.arcs.st, u.stamina ?? 1, (u.stamina ?? 1) < 0.15);
    const hp = Math.round((u.health ?? 1) * 100);
    if (this.hpNum.textContent !== String(hp)) this.hpNum.textContent = String(hp);
    this.hpNum.classList.toggle('low', hp < 30);
    this.hpIcon.classList.toggle('beat', hp < 30 || (u.bleed || 0) > 0.3);
    const blood = u.blood ?? 1;
    const sub = blood < 0.98 ? 'Blood ' + Math.round(blood * 100) + '%' : (u.stamina ?? 1) < 0.25 ? 'Winded' : 'Health';
    if (this.hpSub.textContent !== sub) this.hpSub.textContent = sub;
    this.hpSub.classList.toggle('alarm', blood < 0.8 || (u.stamina ?? 1) < 0.25);
  }

  // the tray: six needs with their trend, and the wellbeing gauge over them all
  _needs(u) {
    const now = performance.now() / 1000;
    for (const [k, label, , val] of NEEDS) {
      const el = this.needEls[k];
      const v = clamp(val(u));
      this._gauge(el, v);
      // the figure beside the name: a percentage - and the warmth in degrees (37 is as it should be)
      const temp = k === 'temp';
      const txt = temp ? (u.temp ?? 37).toFixed(1) : String(Math.round(v * 100));
      if (el.txt !== txt) {
        el.txt = txt;
        clear(el.num).appendChild(document.createTextNode(txt));
        el.num.appendChild(h('small', {}, temp ? '°' : '%'));
        el.row.title = label + ': ' + txt + (temp ? ' °C (37 is as it should be)' : '%');
      }
      el.row.classList.toggle('alert', v < 0.2);
      // how fast it is moving: the slope over the last few seconds (the server rounds to a thousandth, so a single
      // step is no trend; a jump - a respawn, a change of mode - starts the reckoning afresh)
      const hist = this.trend[k] || (this.trend[k] = []);
      const last = hist[hist.length - 1];
      if (last && Math.abs(v - last[1]) > 0.35) hist.length = 0;
      if (!last || now - last[0] > 0.05) hist.push([now, v]);
      while (hist.length > 2 && now - hist[0][0] > TREND_S) hist.shift();
      const span = hist.length > 1 ? hist[hist.length - 1][0] - hist[0][0] : 0;
      const r = span >= 1.4 ? (hist[hist.length - 1][1] - hist[0][1]) / span : 0, a = Math.abs(r);
      const n = a > 0.03 ? 3 : a > 0.006 ? 2 : a > 0.0012 ? 1 : 0;
      const arrows = n ? (r > 0 ? '▲' : '▼').repeat(n) : '';
      if (el.tr.textContent !== arrows) { el.tr.textContent = arrows; el.tr.className = 'tr' + (n ? (r > 0 ? ' up' : ' down') : ''); }
    }
    // wellbeing: how it is going on the whole - every need, your health, your blood, pain and sickness, weighed
    const parts = [[u.health ?? 1, 3], [clamp(((u.blood ?? 1) - 0.6) / 0.4), 1.5], [1 - (u.pain || 0), 1.5], [1 - (u.nausea || 0), 0.4]];
    for (const [k, , , val] of NEEDS) parts.push([clamp(val(u)), k === 'thirst' ? 1.2 : k === 'hygiene' || k === 'bladder' ? 0.5 : 1]);
    let sw = 0, sv = 0;
    for (const [v, w] of parts) { sv += clamp(v) * w; sw += w; }
    const wb = sw ? sv / sw : 1;
    this._gauge(this._wbGauge || (this._wbGauge = { fill: this.wellFill, row: this.wellEl }), wb);
    this._wb = wb;
    const pct = String(Math.round(wb * 100)), word = moodWord(wb);
    if (this.wellNum.dataset.v !== pct) { this.wellNum.dataset.v = pct; clear(this.wellNum).appendChild(document.createTextNode(pct)); this.wellNum.appendChild(h('small', {}, '%')); }
    if (this.wellWord.textContent !== word) this.wellWord.textContent = word;
    // the mood's colour: the word, and the glow round your portrait
    const c = goodRgb(wb).join(',');
    if (this._moodC !== c) { this._moodC = c; this.tray.style.setProperty('--mood', `rgb(${c})`); this.tray.style.setProperty('--mood-glow', `rgba(${c},.42)`); }
  }

  // a gauge's tube: filled to v, coloured red to green, glowing its own colour
  _gauge(el, v) {
    el.fill.style.width = (v * 100).toFixed(1) + '%';
    const col = goodColour(v);
    if (el.col !== col) {
      el.col = col;
      el.fill.style.background = col;
      el.fill.style.setProperty('--glow', `rgba(${goodRgb(v).join(',')},.55)`);
    }
  }

  // what you are going through just now, as chips over the tray: [key, icon, words, colour, urgent]
  _conditions(u) {
    const pct = (v) => Math.round(clamp(v) * 100) + '%';
    const list = [];
    if ((u.pain || 0) > 0.02) list.push(['pain', 'pain', 'Pain ' + pct(u.pain), '#ff8a4a', u.pain > 0.6]);
    if ((u.bleed || 0) > 0.05) list.push(['bleed', 'bleeding', u.bleed > 0.6 ? 'Bleeding badly' : 'Bleeding', '#ff5a48', u.bleed > 0.6]);
    if ((u.breath ?? 1) < 0.995) list.push(['air', 'air', 'Air ' + pct(u.breath ?? 1), '#7fd0ee', (u.breath ?? 1) < 0.3]);
    if ((u.shock || 0) > 0) list.push(['shock', 'pulse', 'Shock ' + ['', 'I', 'II', 'III'][Math.min(3, u.shock)], '#ff7a64', u.shock >= 2]);
    if ((u.conscious ?? 1) < 0.8) list.push(['daze', 'spark', 'Dazed', '#ffd36a', (u.conscious ?? 1) < 0.4]);
    if ((u.bac || 0) > 0.005) list.push(['bac', 'alcohol', (u.bac < 0.05 ? 'Tipsy' : u.bac < 0.15 ? 'Drunk' : 'Very drunk') + ' ' + u.bac.toFixed(2), '#b98ae8', u.bac > 0.25]);
    if ((u.nausea || 0) > 0.15) list.push(['nausea', 'nausea', 'Nauseous', '#86e08c', u.nausea > 0.6]);
    if ((u.temp ?? 37) < 35) list.push(['cold', 'cold', 'Freezing', '#7fd0ee', u.temp < 33.5]);
    else if ((u.temp ?? 37) > 38.8) list.push(['hot', 'hot', 'Overheating', '#ff8a4a', u.temp > 40]);
    if ((u.wet || 0) > 0.3) list.push(['wet', 'wet', u.wet > 0.7 ? 'Soaked' : 'Wet', '#7fd0ee', false]);
    if (u.drawn) list.push(['drawn', 'weapon', 'Weapon drawn', '#c9a160', false]);
    if (u.sitting) list.push(['sit', 'sitting', 'Seated', '#c9a160', false]);
    if (u.sleeping) list.push(['sleep', 'sleep', 'Asleep', '#9fb4e6', false]);
    if (u.god && !u.creative) list.push(['god', 'god', 'God mode', '#ffd84a', false]);
    for (const e of u.effects || []) list.push(['fx:' + e, 'effect', titleCase(e), '#b98ae8', false]);
    const keep = new Set(list.map((c) => c[0]));
    for (const [k, el] of this.condEls) if (!keep.has(k)) { el.remove(); this.condEls.delete(k); }
    for (const [k, ic, text, col, urgent] of list) {
      let el = this.condEls.get(k);
      if (!el) {
        el = h('div', { class: 'cond' }, icon(ic), h('span'));
        el.style.setProperty('--cc', col);
        this.condEls.set(k, el);
        this.conds.appendChild(el);
      }
      if (el.lastChild.textContent !== text) el.lastChild.textContent = text;
      el.classList.toggle('urgent', !!urgent);
    }
  }

  _wallet(v) {
    const txt = fmtMoney(v);
    if (this.walletAmt.textContent === txt) return;
    const up = this._walletV !== undefined && v > this._walletV, down = this._walletV !== undefined && v < this._walletV;
    this._walletV = v;
    this.walletAmt.textContent = txt;
    if (up || down) {
      this.walletEl.classList.remove('up', 'down');
      void this.walletEl.offsetWidth;
      this.walletEl.classList.add(up ? 'up' : 'down');
    }
  }

  // the day wheel turns with the time of day; the time, the date and the season beside it (and the speed, if it is not x1)
  _clock(c) {
    this._lastClock = c;
    const m = /(\d{1,2}):(\d{2})/.exec(c.label || '');
    const time = m ? m[1].padStart(2, '0') + ':' + m[2] : (c.label || '--:--');
    if (this.clockEl.textContent !== time) this.clockEl.textContent = time;
    const date = String(c.label || '').split(' - ')[0];
    const key = date + '|' + (c.season_i ?? '') + '|' + (c.paused ? 'p' : c.scale);
    if (this._dateKey !== key) {
      this._dateKey = key;
      clear(this.dateEl);
      if (c.season_i !== undefined) this.dateEl.appendChild(icon(SEASON_ICON[c.season_i] || 'spring'));
      this.dateEl.appendChild(document.createTextNode(date));
      if (c.paused) this.dateEl.appendChild(h('span', { class: 'speed paused' }, 'PAUSED'));
      else if (c.scale && Math.abs(c.scale - 1) > 0.01) this.dateEl.appendChild(h('span', { class: 'speed' }, '×' + (+c.scale).toFixed(c.scale < 10 ? 1 : 0)));
    }
    if (typeof c.tod === 'number') {
      const disc = this.dayWheel.querySelector('.disc');
      if (disc) {
        // noon: the sun at the top; six in the morning: rising on the left; six at night: setting on the right
        let deg = (c.tod - 0.5) * 360;
        const prev = this._wheelDeg;
        if (prev !== undefined) { while (deg - prev > 180) deg -= 360; while (deg - prev < -180) deg += 360; }
        this._wheelDeg = deg;
        disc.style.transform = `rotate(${deg.toFixed(2)}deg)`;
      }
    }
  }

  _weather(w, clock) {
    const night = clock ? ((clock.sun ?? 1) < -0.05 || (clock.light ?? 1) < 0.22) : false;
    const ic = weatherIcon(w.label, night);
    if (this._wxIc !== ic) { this._wxIc = ic; this.wxIcon.className = 'ri ri-' + ic; }
    const label = w.label || '';
    if (this.weatherEl.textContent !== label) this.weatherEl.textContent = label;
    const temp = w.temp !== undefined ? Math.round(w.temp) + '°C' : '';
    const windy = (w.speed || 0) > 7;
    const key = temp + (windy ? 'w' : '');
    if (this._tempKey !== key) {
      this._tempKey = key;
      clear(this.tempEl);
      if (windy) this.tempEl.appendChild(icon('wind'));
      this.tempEl.appendChild(document.createTextNode((windy ? 'Windy · ' : '') + temp));
    }
  }

  // top right: the town you are in and how you stand there, what people call you, a bounty on your head
  _status(u) {
    const g = this.game;
    const tags = Object.entries(g.tags || {}).filter(([, v]) => v > 0.15).sort((a, b) => b[1] - a[1]).slice(0, 4);
    const key = [g.townName || '', g.standing || '', tags.map((t) => t[0]).join(','), Math.round(u.bounty || 0)].join('|');
    if (this._statusKey === key) return;
    this._statusKey = key;
    const st = clear(this.status);
    if (!g.townName && !tags.length && !(u.bounty > 0)) return;
    const standing = String(g.standing || '');
    const sdCls = /hero|ally|friend|honou?red|beloved|trusted|liked|welcome/.test(standing) ? 'good' : /hated|enemy|outlaw|wanted|despised|hostile|disliked/.test(standing) ? 'bad' : 'neutral';
    st.appendChild(h('div', { class: 'st-plate' },
      g.townName ? h('div', { class: 'st-town' }, icon('crest'), h('span', { class: 'tn' }, g.townName), standing ? h('span', { class: 'sd ' + sdCls }, titleCase(standing)) : null) : null,
      tags.length ? h('div', { class: 'st-tags' }, tags.map(([k]) => {
        const bad = BAD_TAGS.includes(k), good = GOOD_TAGS.includes(k);
        return h('span', { class: 'tag' + (bad ? ' bad' : good ? ' good' : '') }, icon(bad ? 'brand' : good ? 'laurel' : 'scroll'), titleCase(k));
      })) : null,
      u.bounty > 0 ? h('div', { class: 'st-bounty' }, icon('bounty'), 'Bounty ' + fmtMoney(u.bounty)) : null));
  }

  // your own portrait in the tray, live (selfview.js): made once, its figure built anew when your clothes or your look
  // change (force: anew in any case). It draws itself while it can be seen - never while the tray is folded away or
  // left out of a narrow window - and as soon as it can.
  updatePortrait(force) {
    const g = this.game;
    if (!this.portraitCv) return;
    if (this.portraitName) {
      const nm = g.playerName || 'You';
      if (this.portraitName.textContent !== nm) this.portraitName.textContent = nm;
    }
    let app;
    try { app = Object.assign({}, g.playerApp(), { outfit: (g.inv && g.inv.outfit) || {} }); } catch (e) { return; }
    const key = JSON.stringify([app.sex, app.skin, app.hair, app.hairstyle, app.eye, app.form, app.fat, app.h, app.outfit]);
    if (!this.selfView) {
      try {
        this.selfView = new SelfView(this.portraitCv, g, { root: this.portraitEl, bubble: this.thought, bubbleIcon: this.thoughtIc });
      } catch (e) { console.error('portrait:', e); return; }
      if (g.hud) this.selfView.update(g.hud, this._wb ?? 1);
      force = true;
    }
    if (!force && key === this._portraitKey) return;
    this._portraitKey = key;
    try { this.selfView.setApp(app); } catch (e) { console.error('portrait:', e); }
  }

  // the game is over: your portrait stops (its frames, its figure) and the HUD, the tooltip and the drag icon leave the
  // page (the next game makes its own)
  dispose() {
    if (this.selfView) { try { this.selfView.dispose(); } catch (e) { /* gone */ } this.selfView = null; }
    window.removeEventListener('resize', this._layout);
    for (const el of [this.hud, this.tooltip, this.dragIcon]) if (el && el.parentNode) el.remove();
  }

  updateCompass(yaw) {
    // yaw 0 faces north; heading in degrees clockwise from north
    let hd = (-yaw * 180 / Math.PI) % 360;
    if (hd < 0) hd += 360;
    // (centred on the needle: half the strip's window inside its rim, as beacon.js measures it too)
    if (!this._cHalf) this._cHalf = this.compass.clientWidth / 2;      // (measured once a layout - layout() - while shown)
    const half = this._cHalf || COMPASS_W / 2;
    this.strip.style.transform = `translateX(${(half - hd * DEG_PX).toFixed(1)}px)`;
    const deg = Math.round(hd) % 360;
    if (deg !== this._hdg) {
      this._hdg = deg;
      this.headingEl.textContent = CARD[Math.round(deg / 45) % 8] + ' ' + deg + '°';
    }
  }

  setTarget(text, sub, cls) {
    const key = (text || '') + '|' + (sub || '') + '|' + (cls || '');
    if (key !== this._targetKey) {
      this._targetKey = key;
      this.targetEl.innerHTML = '';
      if (text) {
        this.targetEl.appendChild(h('div', {}, text));
        if (sub) this.targetEl.appendChild(h('div', { class: 'sub' }, sub));
      }
    }
    if (this.crosshair.className !== (cls || '')) this.crosshair.className = cls || '';
  }

  sleepOverlay(on) { this.sleepEl.style.opacity = on ? '0.95' : '0'; }

  clickToPlay(on) {
    if (!this._ctp) {
      this._ctp = h('div', { class: 'ctp' }, icon('mouse'), 'Click to play');
      this.hud.appendChild(this._ctp);
    }
    this._ctp.style.display = on ? '' : 'none';
  }

  // ------------------------------------------------------------------ slots
  slot(addr, item, opts = {}) {
    const el = h('div', { class: 'slot' + (opts.cls ? ' ' + opts.cls : '') + (item ? '' : ' empty-slot'), 'data-addr': addr, 'data-hint': opts.hint || '' });
    if (item) for (const c of slotContent(this.game, item)) el.appendChild(c);
    el.addEventListener('mousedown', (e) => {
      if (!item) return;
      e.preventDefault();
      if (e.shiftKey && e.button === 0) { this.game.link.send({ t: 'inv', op: 'quick', a: addr }); return; }
      if (opts.onclick && e.button === 0 && opts.clickOnly) { opts.onclick(e); return; }
      const n = e.button === 2 ? Math.ceil(item.n / 2) : null;
      this.drag = { addr, n, item };
      this.dragIcon.classList.remove('hidden');
      this.dragIcon.firstChild.style.backgroundImage = `url(${itemIcon(item)})`;
      this.dragIcon.lastChild.textContent = (n || item.n) > 1 ? (n || item.n) : '';
      this.dragIcon.style.left = (e.clientX - 20) + 'px'; this.dragIcon.style.top = (e.clientY - 20) + 'px';
      this.hideTip();
    });
    el.addEventListener('dblclick', () => { if (opts.ondbl && item) opts.ondbl(item); });
    el.addEventListener('mouseenter', () => { if (item && !this.drag) this.showTip(item, undefined, el); });
    el.addEventListener('mouseleave', () => this.hideTip());
    return el;
  }

  showTip(item, extra, src) {
    clear(this.tooltip).appendChild(tooltipContent(this.game, item, extra));
    this.tooltip.classList.remove('hidden');
    this._tipSrc = src || (this.windows.length ? this.windows[this.windows.length - 1].el : null);
  }
  hideTip() { this.tooltip.classList.add('hidden'); this._tipSrc = null; }
}

export function itemName(game, it) {
  if (!it) return '';
  if (it.name && (it.k.startsWith('cloth:') || it.author || it.k === 'deed')) return it.name;
  const d = game.reg.items[it.k];
  return d ? d.name : it.k;
}

export function slotContent(game, it) {
  const out = [h('div', { class: 'icon', style: { backgroundImage: `url(${itemIcon(it)})` } })];
  if (it.n > 1) out.push(h('span', { class: 'cnt' }, it.n));
  const d = game.reg.items[it.k];
  const dur = d && d.tool ? d.tool.dur : null;
  if (it.d !== undefined && dur) {
    const f = clamp(it.d / dur);
    if (f < 0.999) out.push(h('div', { class: 'dur' }, h('div', { style: { width: (f * 100) + '%', background: f > 0.5 ? '#7fd66a' : f > 0.2 ? '#f0c040' : '#e84a3a' } })));
  }
  if (it.k.startsWith('cloth:') && it.q > 1) out.push(h('span', { class: 'qual', style: { color: ['', '#9f9', '#dd8', '#e95', '#f66', '#f44'][it.q] } }, 'Q' + it.q));
  return out;
}

const QUAL = ['', 'New', 'Good', 'Worn', 'Shabby', 'Filthy & torn'];

export function tooltipContent(game, it, extra) {
  const d = game.reg.items[it.k];
  const box = h('div');
  box.appendChild(h('div', { class: 'tt-name' }, itemName(game, it) + (it.n > 1 ? ' ×' + it.n : '')));
  if (it.k.startsWith('cloth:')) {
    const t = game.reg.clothes[it.k.split(':')[1]];
    box.appendChild(h('div', { class: 'tt-cat' }, 'Clothing — ' + titleCase(it.slot || (t && t.slot) || '')));
    box.appendChild(h('div', { class: 'tt-line' }, 'Condition: ' + (QUAL[it.q || 1] || '')));
    if (it.pat && it.pat !== 'solid') box.appendChild(h('div', { class: 'tt-line' }, 'Pattern: ' + it.pat));
    box.appendChild(h('div', { class: 'tt-line muted' }, 'Selling or trading lowers its condition by one step.'));
  } else if (d) {
    box.appendChild(h('div', { class: 'tt-cat' }, titleCase(d.cat)));
    if (d.tool) box.appendChild(h('div', { class: 'tt-line' }, `Tool: ${d.tool.kind} (tier ${d.tool.tier})` + (it.d !== undefined ? ` — ${it.d}/${d.tool.dur}` : '')));
    if (d.weapon) box.appendChild(h('div', { class: 'tt-line' }, `Damage ${d.weapon.dmg} ${d.weapon.type}, reach ${d.weapon.reach}` + (d.weapon.ammo ? `, ammo: ${game.reg.items[d.weapon.ammo]?.name || d.weapon.ammo}` : '')));
    if (d.food) box.appendChild(h('div', { class: 'tt-line' }, `Nutrition ${d.food.nutrition || 0}, water ${d.food.hydration || 0}` + (d.food.alcohol ? `, alcohol ${Math.round(d.food.alcohol * 100)}%` : '')));
    if (d.potion) box.appendChild(h('div', { class: 'tt-line' }, 'Effects: ' + (d.potion.effects || []).map((e) => e[0].replace(/_/g, ' ')).join(', ')));
    if (d.seed) box.appendChild(h('div', { class: 'tt-line' }, 'Plant on ' + (d.seed.plant === 'crop' ? 'tilled farmland' : 'soil') + ' (right click).'));
    if (d.tags && d.tags.length) box.appendChild(h('div', { class: 'tt-line muted' }, d.tags.slice(0, 6).join(', ')));
    box.appendChild(h('div', { class: 'tt-line', style: { color: '#f1d38e' } }, 'Value ' + fmtMoney(d.value * (it.n || 1))));
  }
  if (it.g) box.appendChild(h('div', { class: 'tt-line', style: { color: '#9fd' } }, 'Carries a genome — breedable'));
  if (it.author) box.appendChild(h('div', { class: 'tt-line muted' }, 'by ' + it.author));
  if (it.text) box.appendChild(h('div', { class: 'tt-line', style: { fontStyle: 'italic' } }, it.text.slice(0, 140) + (it.text.length > 140 ? '…' : '')));
  if (it.fav) box.appendChild(h('div', { class: 'tt-line tt-fav' }, icon('star'), 'A treasured possession'));
  if (extra) box.appendChild(extra);
  return box;
}

export function keyHint(game, action) {
  const k = game.settings.controls.keys[action] || [];
  return k.filter(Boolean).map(keyName).join(' / ');
}
