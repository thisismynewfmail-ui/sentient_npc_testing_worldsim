// The running game: renderer, scene, server messages, main loop and global key actions.
import * as THREE from 'three';
import { Emitter, clamp, titleCase, h } from './util.js';
import { Link, apiGet, apiPost } from './net.js';
import { World } from './world.js';
import { Environment } from './env.js';
import { Entities } from './entities.js';
import { Player } from './player.js';
import { UI } from './ui.js';
import * as P from './panels.js';
import { Admin } from './admin.js';
import { Debug } from './debug.js';
import { MapWindow } from './map.js';
import { Audio } from './audio.js';
import { SettingsWindow } from './settings.js';
import { Chain } from './chain.js';

export class Game extends Emitter {
  constructor(boot) {
    super();
    this.boot = boot;
    this.reg = boot.reg;
    this.tex = boot.tex;
    this.settings = boot.settings;
    this.input = boot.input;
    this.canvas = boot.canvas;
    this.renderer = boot.renderer;
    this.link = new Link();
    this.inv = { slots: [], outfit: {}, hotbar: 0, wallet: 0, grid: [null, null, null, null] };
    this.hud = null;
    this.tags = {};
    this.journal = [];
    this.running = false;
    this.underwater = false;
    this.mapInfo = null;
    this.panels = { read: (t, x) => this.openRead(t, x), write: (slot, it) => this.openWrite(slot, it) };
  }

  async start() {
    const scene = this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(this.settings.controls.fov || 90, window.innerWidth / window.innerHeight, 0.05, 1200);
    this.world = new World(this);
    this.world.viewDist = this.settings.graphics.view_distance || 7;
    this.world.init(this.reg, this.tex, scene);
    this.env = new Environment(this);
    this.env.init(scene, this.camera);
    this.entities = new Entities(this);
    this.entities.init(scene);
    this.ui = boot_ui(this);
    this.player = new Player(this);
    this.player.init(this.camera);
    this.audio = this.boot.audio || new Audio(this);
    this.audio.game = this;
    this.admin = new Admin(this);
    this.debug = new Debug(this);
    this._bindActions();
    this._bindMessages();
    await this.link.connect();
    this.link.send({ t: 'join' });
    // after a dropped connection the link reconnects by itself: join the world again
    let first = true;
    this._offs = this._offs || [];
    this._offs.push(this.link.on('open', () => { if (first) { first = false; return; } if (this.running) { this.link.send({ t: 'join' }); this.ui.notify('system', 'Reconnected to the world.'); } }));
    this._offs.push(this.link.on('close', () => { if (this.running) this.ui.notify('system', 'Connection to the world server lost - retrying...'); }));
    this.running = true;
    this.last = performance.now();
    this.ui.show(true);
    this._frame = this._frame.bind(this);
    requestAnimationFrame(this._frame);
    this._resize = () => {
      const pr = Math.min(window.devicePixelRatio || 1, 2) * (this.settings.graphics.pixel_ratio || 1);
      this.renderer.setPixelRatio(pr);
      this.renderer.setSize(window.innerWidth, window.innerHeight, false);
      this.camera.aspect = window.innerWidth / window.innerHeight;
      this.camera.updateProjectionMatrix();
    };
    window.addEventListener('resize', this._resize);
    this._resize();
    this._unload = (e) => { if (this.running) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('beforeunload', this._unload);
    try { this.mapInfo = await apiGet('worldmap.json'); } catch (e) { /* the map is optional */ }
    this.repTimer = setInterval(() => this.link.send({ t: 'party_view', silent: true }), 20000);
    this.input.wantLock = true;
    this.input.uiMode = false;
    this.input.lock();
  }

  stop() {
    this.running = false;
    // every step on its own: one failing must never leave the game half torn down (and the menu never shown)
    const steps = [
      () => clearInterval(this.repTimer),
      () => window.removeEventListener('resize', this._resize),
      () => window.removeEventListener('beforeunload', this._unload),
      () => { this.input.wantLock = false; this.input.unlock(); },
      () => this.ui.closeAll(),
      () => this.ui.show(false),
      () => this.link.close(),
      () => this.entities.clear(),
      () => { for (const c of (this.chains || new Map()).values()) c.dispose(); this.chains = new Map(); this.leash = null; },
      () => this.world.dispose(),
      () => this.debug.shutdown(),
      () => this.admin.disable(true),
      () => { for (const off of this._offs || []) off(); this._offs = []; },
    ];
    for (const fn of steps) { try { fn(); } catch (e) { console.error('stop:', e); } }
  }

  playerApp() {
    const a = this.settings.gameplay.appearance || {};
    return { sex: a.sex || 'm', age: 28, h: a.height || 1.78, w: 72, fat: a.fat ?? 0.18, build: 0, skin: a.skin || '#e6bc98', eye: a.eye || '#4a6a8a',
      hair: a.hair || '#3a2a1a', hairtex: 'straight', hairstyle: { style: a.style || (a.sex === 'f' ? 'shoulder' : 'crew'), facial: a.facial || 'none' },
      face: a.sex === 'f' ? { hips: 0.4, shoulders: -0.3, jaw: -0.3, bust: 0.4, eye_size: 0.4 } : { shoulders: 0.3, jaw: 0.3 }, traits: [], outfit: this.inv.outfit || {}, seed: 4242,
      form: a.form || null };
  }

  // ------------------------------------------------------------------ messages
  _bindMessages() {
    const L = this.link;
    const on = (t, fn) => { this._offs = this._offs || []; this._offs.push(L.on(t, fn)); };
    on('welcome', (m) => {
      this.worldName = m.world;
      this.player.setPos(m.player.pos);
      this.player.yaw = m.player.yaw || 0;
      this.player.pitch = m.player.pitch || 0;
      this.player.ready = true;
      this.tags = m.player.tags || {};
      this.hud = m.player.hud;
      this.env.setClock(m.clock);
      this.env.setWeather(m.weather);
      this.favorite = m.favorite;
      this.ui.notify('system', 'Welcome to ' + m.world + '.');
    });
    on('inv', (m) => {
      this.inv.slots = m.inv.slots;
      this.inv.outfit = m.outfit || {};
      this.inv.hotbar = m.hotbar;
      this.inv.wallet = m.wallet;
      this.inv.grid = m.grid || [null, null, null, null];
      this.inv.ammo = m.ammo || {};
      this.ui.updateHotbar(this.inv);
      this.player.setOutfitColor(this.inv.outfit);
      for (const k of ['inventory', 'container', 'station', 'shop']) { const w = this.ui.find(k); if (w && w.obj) w.obj.refresh(); }
    });
    // the NPC Collar: whose chain is in your hand (null: none)
    on('leash', (m) => { this.leash = m.id ? { id: m.id, len: m.len || 4.2 } : null; });
    on('capsules', (m) => {
      const before = (this.capsules || []).map((c) => c.id);
      this.capsules = m.list || [];
      if (m.creative !== undefined) this.creative = !!m.creative;
      // someone new caught: they're selected; otherwise keep the selection on the same person if they're still in there
      const n = this.capsules.length;
      const fresh = this.capsules.find((c) => !before.includes(c.id));
      const keepId = before[this.capSel ?? -1];
      if (fresh) this.capSel = this.capsules.indexOf(fresh);
      else if (keepId && this.capsules.some((c) => c.id === keepId)) this.capSel = this.capsules.findIndex((c) => c.id === keepId);
      else this.capSel = n ? Math.min(this.capSel ?? n - 1, n - 1) : null;
      this.ui.updateCanister(this.capsules, this.creative, this.capSel);
    });
    on('hud', (m) => {
      const prev = this.hud;
      this.hud = m.hud;
      if (!!m.hud.creative !== !!this.creative) { this.creative = !!m.hud.creative; this.ui.updateCanister(this.capsules || [], this.creative, this.capSel); }
      this.env.setClock(m.clock);
      this.env.setWeather(m.weather);
      this.ui.updateHud(m.hud, m.clock, m.weather);
      if (prev && m.hud.health < prev.health - 0.02) { this.ui.damageFlash(clamp((prev.health - m.hud.health) * 4, 0.25, 0.9)); this.audio.hurt(); }
      if (!m.hud.alive && !this.player.dead) { this.player.dead = true; this.openWin(P.deathWindow(this, ''), { sticky: true }); }
      if (m.hud.alive && this.player.dead) this.player.dead = false;
      this._townCheck();
    });
    on('blocks', (m) => { for (const b of m.list) this.world.set(b[0], b[1], b[2], b[3], b[4], b[5] || null); });
    on('ents', (m) => this.entities.onSnapshot(m));
    on('npc_app', (m) => this.entities.onApps(m.apps));
    on('npc_look', (m) => this.entities.onLook(m));
    on('player_look', (m) => { this.inv.outfit = m.outfit; });
    on('correct', (m) => { this.player.setPos(m.pos); if (m.respawn) { this.player.dead = false; const w = this.ui.find('death'); if (w) this.ui.close(w); } });
    on('notify', (m) => { this.ui.notify(m.kind, m.text); if (m.kind === 'damage') this.audio.hurt(); });
    on('chat', (m) => this.ui.chat(m.from, m.text));
    on('say', (m) => {
      this.entities.say(m.id, m.text, m.name);
      const e = this.entities.map.get(m.id);
      if (e && e.dist < 14) { this.ui.say(m.name || '', m.text); this.audio.voice(m.id, m.text, e.dist); }
    });
    on('npc_reply', (m) => {
      this.entities.say(m.id, m.text);
      const w = this.ui.find('npc');
      if (w && w.obj.id === m.id) w.obj.refresh(m); else this.ui.say(this.entities.map.get(m.id)?.last?.name || '', m.text);
      this.audio.voice(m.id, m.text, 2);
    });
    on('npc_menu', (m) => this.openWin(new P.NPCMenu(this, m)));
    on('npc_rel', (m) => { const w = this.ui.find('npc'); if (w && w.obj.id === m.id) w.obj.refresh(m); });
    on('npc_thoughts', (m) => {
      const w = this.ui.find('npc');
      if (w && w.obj.id === m.id) w.obj.refresh(m);
      else this.openRead(m.name + "'s thoughts", m.thoughts.slice().reverse().map((t) => '“' + t[1] + '”').join('\n') + '\n\n' + (m.emotions || []).map(([k, v, why]) => `${k} ${Math.round(v * 100)}%${why ? ' — ' + why : ''}`).join('\n'));
    });
    on('npc_inspect', (m) => {
      if (this.admin.active) { this.admin.onInspect(m.data); return; }
      const w = this.ui.find('inspect');
      if (w && w.obj.data.id === m.data.id) w.obj.refresh(m); else this.openWin(new P.InspectWindow(this, m.data));
    });
    on('shop', (m) => { const w = this.ui.find('shop'); if (w) w.obj.refresh(m); else this.openWin(new P.ShopWindow(this, m.view)); });
    on('market', (m) => { const w = this.ui.find('market'); if (w) w.obj.refresh(m); else this.openWin(new P.MarketWindow(this, m.view)); });
    on('container', (m) => { const w = this.ui.find('container'); if (w) w.obj.refresh(m); else this.openWin(new P.ContainerWindow(this, m)); this.audio.open(); });
    on('container_close', () => { const w = this.ui.find('container'); if (w) this.ui.close(w); });
    on('station', (m) => { const w = this.ui.find('station'); if (w) w.obj.refresh(m); else this.openWin(new P.StationWindow(this, m)); });
    on('read', (m) => this.openRead(m.title, m.text));
    on('realty', (m) => { const w = this.ui.find('realty'); if (w) w.obj.refresh(m); else this.openWin(new P.RealtyWindow(this, m)); });
    on('party', (m) => {
      this.tags = m.tags || this.tags;
      this.rep = m.rep;
      this._townCheck();
      const w = this.ui.find('party');
      if (w) w.obj.refresh(m); else if (this._wantParty) { this._wantParty = false; this.openWin(new P.PartyWindow(this, m)); }
    });
    on('crafted', () => this.audio.craft());
    on('reload', (m) => { this.ui.notify('combat', 'Reloading (' + m.n + ')'); this.audio.reload(); });
    on('sleep', (m) => {
      if (m.on) { this.player.sleeping = { head: m.head, pos: m.pos }; this.ui.sleepOverlay(true); this.ui.closeAll(); }
      else { this.player.sleeping = null; this.ui.sleepOverlay(false); }
    });
    on('sit', (m) => { this.player.sitting = m; this.player.setPos(m.pos); this.player.yaw = m.yaw; });
    on('stand', (m) => { this.player.sitting = null; this.player.setPos(m.pos); });
    on('fx', (m) => this._fx(m));
    on('combat', (m) => { if (m.a === 'player' || m.t2 === 'player') this.ui.notify('combat', m.text); this.audio.impact(m.res && m.res.hit); });
    on('lightning', (m) => this.env.lightning(m));
    on('news', (m) => this.ui.notify('news', m.item.text));
    on('news_all', (m) => { for (const n of m.news.slice(-3)) this.journal.push({ kind: 'news', text: n.text, t: Date.now() }); });
    on('pickup', (m) => { if (m.by === 'player') this.audio.pickup(); });
    on('close', () => {});
  }

  // creative mode: J on a person catches them in a capsule; J at a spot sets the last one caught down there
  _capsule() {
    const p = this.player;
    const t = p.targetEnt || this._nearestLooked();
    if (t && t.last && t.last.type === 'npc' && !t.last.dead) { this.link.send({ t: 'capsule', op: 'capture', id: t.id }); return; }
    if (!this.capsules || !this.capsules.length) { this.ui.notify('system', 'Look at someone and press J to catch them in a capsule.'); return; }
    const origin = this.camera.position.clone();
    const dir = new THREE.Vector3(0, 0, -1).applyQuaternion(this.camera.quaternion);
    const hit = this.world.raycast(origin, dir, 14);
    if (!hit) { this.ui.notify('system', 'Look at the ground where they should go.'); return; }
    const off = [[0, -1, 0], [0, 1, 0], [0, 0, -1], [0, 0, 1], [-1, 0, 0], [1, 0, 0]][hit.face] || [0, 1, 0];
    const sel = this.capsules[this.capSel ?? this.capsules.length - 1];
    this.link.send({ t: 'capsule', op: 'release', x: hit.x + off[0], y: hit.y + off[1], z: hit.z + off[2], id: sel ? sel.id : null });
  }

  _capsuleFx(pos, into) {
    // a glowing sphere: shrinking into a streak toward you when someone is caught, bursting open when set down
    const geo = new THREE.SphereGeometry(0.9, 18, 12);
    const mat = new THREE.MeshBasicMaterial({ color: 0x7fe8ff, transparent: true, opacity: 0.75, blending: THREE.AdditiveBlending, depthWrite: false });
    const ball = new THREE.Mesh(geo, mat);
    const start = new THREE.Vector3(pos[0], pos[1] + 1.0, pos[2]);
    ball.position.copy(start);
    this.scene.add(ball);
    const t0 = performance.now();
    const dur = into ? 520 : 650;
    const step = () => {
      const f = Math.min(1, (performance.now() - t0) / dur);
      if (into) {
        const eye = this.camera.position;
        ball.position.lerpVectors(start, new THREE.Vector3(eye.x, eye.y - 0.4, eye.z), f * f);
        ball.scale.setScalar(Math.max(0.02, 1.2 * (1 - f)));
        mat.opacity = 0.8 * (1 - f * 0.5);
      } else {
        ball.scale.setScalar(0.1 + f * 1.6);
        mat.opacity = 0.8 * (1 - f);
      }
      if (f >= 1) { this.scene.remove(ball); geo.dispose(); mat.dispose(); return; }
      requestAnimationFrame(step);
    };
    step();
    this.audio && this.audio.pickup && this.audio.pickup();
  }

  _fx(m) {
    if (m.kind === 'capsule_in' || m.kind === 'capsule_out') { if (m.pos) this._capsuleFx(m.pos, m.kind === 'capsule_in'); return; }
    if (m.kind === 'shot') {
      this.audio.gunshot(m.from ? Math.hypot(m.from[0] - this.player.pos[0], m.from[2] - this.player.pos[2]) : 0);
      if (m.from && m.to) {
        const g = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...m.from), new THREE.Vector3(...m.to)]);
        const line = new THREE.Line(g, new THREE.LineBasicMaterial({ color: 0xffe0a0, transparent: true, opacity: 0.9 }));
        this.scene.add(line);
        const t0 = performance.now();
        const fade = () => { const f = 1 - (performance.now() - t0) / 180; if (f <= 0) { this.scene.remove(line); g.dispose(); return; } line.material.opacity = f; requestAnimationFrame(fade); };
        fade();
      }
    } else if (m.kind === 'block_hit' || m.kind === 'block_break') {
      // someone pounding on a door or a wall (or breaking through it): heard, fading with distance
      const d = m.pos ? Math.hypot(m.pos[0] - this.player.pos[0], m.pos[1] - this.player.pos[1], m.pos[2] - this.player.pos[2]) : 0;
      if (d < 48) {
        const loud = Math.max(0.08, 1 - d / 48) * (m.kind === 'block_hit' ? 1.6 : 1.2);
        if (m.kind === 'block_hit') this.audio.hit(m.mat, loud); else this.audio.breakBlock(m.mat, loud);
      }
    } else if (m.kind === 'collar_tug') {
      const c = this.chains && this.chains.get(m.id);
      if (c && c.tug && !(this.leash && this.leash.id === m.id)) c.tug();     // (your own yank already moved it)
    } else if (m.kind === 'collar') {
      // the collar snapping shut (or opening): a heavy metallic clack
      this.audio.chain(1.0, true);
      setTimeout(() => this.audio.chain(0.6, false), 90);
    } else if (m.kind === 'music') this.audio.music(m.inst, m.skill);
    else if (m.kind === 'privacy') this.ui.notify('npc', m.text || 'They want some privacy.');
    else if (m.text) this.ui.notify('npc', m.text);
  }

  _townCheck() {
    if (!this.mapInfo) return;
    const p = this.player.pos;
    let best = null;
    for (const t of this.mapInfo.towns) {
      const d = Math.hypot(t.x - p[0], t.z - p[2]);
      if (d < t.r * 1.15 && (!best || d < best[0])) best = [d, t];
    }
    const t = best ? best[1] : null;
    if ((t && t.id) !== (this.currentTown && this.currentTown.id)) {
      this.currentTown = t;
      this.townName = t ? t.name : null;
      if (t) this.ui.notify('town', 'You enter ' + t.name + ' (' + titleCase(t.type) + ')');
    }
    if (t && this.rep) { const r = this.rep.find((x) => x.key === t.id); this.standing = r ? r.standing : 'stranger'; } else this.standing = t ? 'stranger' : null;
  }

  // ------------------------------------------------------------------ windows
  openWin(obj, opts = {}) {
    const el = obj.el;
    const win = this.ui.open(el, Object.assign({ kind: obj.kind, onclose: () => { if (obj.dispose) obj.dispose(); } }, opts));
    win.obj = obj;
    return win;
  }
  openRead(title, text) { this.openWin(P.readWindow(this, title, text), {}); }
  openWrite(slot, it) { this.openWin(P.writeWindow(this, slot, it), { sticky: true }); }
  openSettings() { this.openWin(new SettingsWindow(this.boot, this), { sticky: true }); }
  openJournal(tab) { this.openWin(new P.JournalWindow(this, tab)); }
  openMap() { this.openWin(new MapWindow(this)); }
  mapMark(x, z, label) { this.mapMarker = { x, z, label }; this.openMap(); }

  onUIClosed() {
    this.input.uiMode = false;
    if (this.running && !this.admin.active && !this.player.dead) this.input.lock();
  }

  selectHotbar(i) {
    this.inv.hotbar = i;
    this.ui.updateHotbar(this.inv);
    this.link.send({ t: 'hotbar', i });
  }

  async quitToMenu() {
    if (this._quitting) return;              // a second click while saving does nothing
    this._quitting = true;
    try { this.ui.closeAll(); } catch (e) { console.error(e); }
    const note = document.createElement('div');
    note.className = 'saving-note';
    note.textContent = 'Saving the world...';
    document.body.appendChild(note);
    // the server answers once the save is on disk; never wait forever for it
    const saved = apiPost('quit', {}).then(() => true, () => false);
    const ok = await Promise.race([saved, new Promise((r) => setTimeout(() => r(null), 45000))]);
    if (ok === null) console.warn('quit: the server is taking unusually long to save; returning to the menu');
    this.stop();
    note.remove();
    try { await this.boot.showMenu(); } catch (e) { console.error(e); }
  }

  creatureMenu(e) { this.openWin(P.creatureWindow(this, e)); }

  _bindActions() {
    this.ui.creatureMenu = (e) => this.creatureMenu(e);
    const off = this.input.on('action', (a, e) => {
      if (!this.running || this.input.listening) return;
      const open = this.ui.isOpen();
      const top = this.ui.top();
      const toggle = (kind, fn) => { const w = this.ui.find(kind); if (w) { this.ui.close(w); return; } if (!open || (top && top.kind !== 'death')) fn(); };
      switch (a) {
        case 'inventory': if (top && top.kind !== 'inventory' && open) { this.ui.closeAll(); return; } toggle('inventory', () => this.openWin(new P.InventoryWindow(this))); break;
        case 'map': toggle('map', () => this.openMap()); break;
        case 'journal':
          // in creative mode J is the capsule key (it shares J with the journal by default)
          if (this.creative && e && (this.settings.controls.keys.capsule || []).includes(e.code)) break;
          toggle('journal', () => this.openJournal()); break;
        case 'creative': this.link.send({ t: 'creative', on: !this.creative }); break;
        case 'capsule': if (this.creative && !open) this._capsule(); break;
        case 'capsule_prev': case 'capsule_next':
          if (this.creative && this.capsules && this.capsules.length) {
            const n = this.capsules.length;
            this.capSel = ((this.capSel ?? n - 1) + (a === 'capsule_prev' ? -1 : 1) + n) % n;
            this.ui.updateCanister(this.capsules, this.creative, this.capSel);
          }
          break;
        case 'party': toggle('party', () => { this._wantParty = true; this.link.send({ t: 'party_view' }); }); break;
        case 'market': toggle('market', () => this.link.send({ t: 'market_open' })); break;
        case 'chat': if (!open) this.ui.openChat(e && e.code === 'Slash' ? '/' : ''); break;
        case 'inspect_npc': {
          const t = this.player.targetEnt || this._nearestLooked();
          if (t && t.last.type === 'npc') { this.link.send({ t: 'npc_inspect', id: t.id }); this.input.unlock(); }
          else this.ui.notify('system', 'Look at someone to inspect them.');
          break;
        }
        case 'thoughts': {
          const t = this.player.targetEnt || this._nearestLooked();
          if (t && t.last.type === 'npc') this.link.send({ t: 'npc_action', id: t.id, a: 'thoughts' });
          else this.ui.notify('system', 'Look at someone to read their thoughts.');
          break;
        }
        case 'admin': this.admin.toggle(); break;
        case 'debug': this.debug.toggle(); break;
        case 'npc_debug': this.debug.setNpcDebug(!this.debug.npcDebug); this.ui.notify('system', 'Full NPC debug ' + (this.debug.npcDebug ? 'on' : 'off')); break;
        case 'screenshot': this._screenshot(); break;
        case 'pause':
          if (open) { const w = this.ui.top(); if (w && w.kind !== 'death') this.ui.close(w); else if (!w) this.ui.closeChat(); }
          else if (this.admin.active) this.admin.toggle();
          else this.openWin(P.pauseWindow(this));
          break;
        default: break;
      }
    });
    const offLock = this.input.on('lock', (locked) => {
      if (locked) { this._lockedOnce = true; this.ui.clickToPlay(false); return; }
      if (!this.running || this.ui.isOpen() || this.admin.active || this.player.dead || this.input.listening) return;
      // before the first capture (the browser needs a click) show a hint instead of pausing
      if (!this._lockedOnce) { this.ui.clickToPlay(true); return; }
      this.openWin(P.pauseWindow(this));
    });
    const offErr = this.input.on('lockerror', () => { if (this.running && !this.ui.isOpen() && !this.admin.active) this.ui.clickToPlay(true); });
    const offEsc = this.input.on('escape', () => { if (this.ui.isOpen()) { const w = this.ui.top(); if (w) this.ui.close(w); else this.ui.closeChat(); } });
    this._offs = [off, offLock, offErr, offEsc];
  }

  _nearestLooked() {
    // the NPC closest to the crosshair within 8 m
    let best = null;
    const cam = this.camera;
    const dir = new THREE.Vector3(0, 0, -1).applyQuaternion(cam.quaternion);
    for (const e of this.entities.map.values()) {
      if (!e.pos || e.last.type !== 'npc') continue;
      const v = new THREE.Vector3(e.pos[0] - cam.position.x, e.pos[1] + 1.4 - cam.position.y, e.pos[2] - cam.position.z);
      const d = v.length();
      if (d > 8) continue;
      const a = v.normalize().dot(dir);
      if (a > 0.93 && (!best || a > best[0])) best = [a, e];
    }
    return best ? best[1] : null;
  }

  _screenshot() {
    this.renderer.render(this.scene, this.camera);
    const url = this.canvas.toDataURL('image/png');
    const a = document.createElement('a');
    a.href = url; a.download = 'sentient-' + Date.now() + '.png'; a.click();
    this.ui.notify('system', 'Screenshot saved to your downloads.');
  }

  // ------------------------------------------------------------------ loop
  _frame(t) {
    if (!this.running) return;
    requestAnimationFrame(this._frame);
    const maxFps = this.settings.graphics.max_fps || 0;
    if (maxFps && t - this.last < 1000 / maxFps - 1) return;
    const dt = Math.min(0.1, (t - this.last) / 1000);
    this.last = t;
    this.fps = this.fps ? this.fps * 0.95 + (1 / Math.max(dt, 1e-3)) * 0.05 : 60;
    const p = this.player;
    this.world.setCenter(this.admin.active ? this.admin.focus.x : p.pos[0], this.admin.active ? this.admin.focus.z : p.pos[2]);
    this.world.update();
    this.player.update(dt);
    if (this.admin.active) this.admin.update(dt);
    this.env.update(dt, (this.admin.active ? this.admin.camera : this.camera).position);
    this.entities.update(dt, this.admin.active ? this.admin.camera : this.camera);
    this._chains(dt);
    this.debug.update(dt);
    this.ui.tick();
    this._closeGoneNpcMenu();
    this.ui.updateCompass(p.yaw);
    this._targetText();
    document.getElementById('underwater').style.opacity = this.underwater ? '1' : '0';
    const cam = this.admin.active ? this.admin.camera : this.camera;
    this.renderer.render(this.scene, cam);
    if (!this.admin.active) this.player.renderViewmodel(this.renderer);
    this.input.endFrame();
  }

  // collar chains: the one in your hand runs from your hand to their collar; one nobody holds hangs from the collar
  // and trails along the ground behind them (see chain.js for the physics)
  _chains(dt) {
    this.chains = this.chains || new Map();
    const want = new Map();
    for (const e of this.entities.map.values()) {
      if (e.last && e.last.collar && e.model && e.model.collarPoint && !(e.dist > 48)) want.set(e.id, e);
    }
    for (const [id, c] of this.chains) if (!want.has(id)) { c.dispose(); this.chains.delete(id); }
    const b = this._chainB || (this._chainB = new THREE.Vector3());
    const a = this._chainA || (this._chainA = new THREE.Vector3());
    for (const [id, e] of want) {
      let c = this.chains.get(id);
      // the leash is measured body to body; the chain itself runs from the hand (half a metre out in front) to the
      // ring at the front of the collar - so it is that much shorter, and goes taut just as the leash does
      if (!c) { c = new Chain(this.scene, this.world, Math.max(1.5, ((this.leash && this.leash.len) || 4.2) - 0.75), 34, this.audio); this.chains.set(id, c); }
      if (!e.model.collarPoint(b)) continue;
      if (this.leash && this.leash.id === id && !this.player.dead) {
        if (this.admin.active) {
          const p = this.player;
          a.set(p.pos[0] - Math.sin(p.yaw) * 0.35 + Math.cos(p.yaw) * 0.25, p.pos[1] + 1.05, p.pos[2] - Math.cos(p.yaw) * 0.35 - Math.sin(p.yaw) * 0.25);
        } else {
          this.camera.updateMatrixWorld();
          a.set(0.27, -0.3, -0.5);
          this.camera.localToWorld(a);       // in your hand, where the viewmodel's hand is
        }
        c.update(dt, a, b);
      } else c.update(dt, null, b);
    }
  }

  // the collar chain at its end: walking on away from them means dragging them - slower the harder they pull back -
  // and at the end of the slack, no further.  {ux, uz: away from them, k: share of the outward speed it takes}
  leashPull(pos) {
    if (!this.leash) return null;
    const e = this.entities.map.get(this.leash.id);
    if (!e || !e.pos || !e.last) return null;
    const dx = pos[0] - e.pos[0], dz = pos[2] - e.pos[2];
    const d = Math.hypot(dx, dz);
    const over = d - this.leash.len;
    if (over <= 0 || d < 1e-3) return null;
    const res = e.last.leash ?? 0.3;
    const k = over > 1.3 ? 1 : Math.min(1, (over / 1.3) * (0.3 + res * 0.65));
    return { ux: dx / d, uz: dz / d, k };
  }

  // a conversation window whose person has died, vanished (caught, gone out of range) or walked off: it closes
  _closeGoneNpcMenu() {
    const w = this.ui.find('npc');
    if (!w || !w.obj) return;
    const e = this.entities.map.get(w.obj.id);
    const gone = !e || !e.last || e.last.dead || (e.pos && Math.hypot(e.pos[0] - this.player.pos[0], e.pos[2] - this.player.pos[2]) > 14);
    if (gone) { this._npcGoneT = (this._npcGoneT || 0) + 1; if (this._npcGoneT > 20) { this._npcGoneT = 0; this.ui.close(w); } } else this._npcGoneT = 0;
  }

  _targetText() {
    const p = this.player;
    const e = p.targetEnt;
    if (e && e.last) {
      const s = e.last;
      if (s.type === 'npc') this.ui.setTarget(s.name, (s.act || '') + (s.dead ? ' (dead)' : s.uncon ? ' (unconscious)' : ''), 'npc');
      else if (s.type === 'creature') this.ui.setTarget(s.name || titleCase(s.sp), s.dead ? 'dead' : s.hostile ? 'hostile' : '', s.hostile ? 'hostile' : 'npc');
      else this.ui.setTarget('', '', '');
      return;
    }
    this.ui.setTarget('', '', '');            // blocks and things on the ground are not labelled under the crosshair
  }
}

function boot_ui(game) {
  const ui = new UI(game);
  ui.init();
  return ui;
}
