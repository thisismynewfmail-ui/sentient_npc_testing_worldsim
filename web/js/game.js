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
import { TravelOverlay } from './travel.js';
import { MarkerBeacon } from './beacon.js';
import { Audio } from './audio.js';
import { SettingsWindow } from './settings.js';
import { Chain } from './chain.js';
import { SignBoards } from './signs.js';
import { signEditor } from './signedit.js';
import { DisplayFields } from './display.js';
import { displayMenu } from './displaymenu.js';
import { matureAck } from './mature.js';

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
    this.bookmarks = [];       // the map's address book: [{id, kind (town, site, spot), name, x, z, sub}], newest first
    this.panels = { read: (t, x) => this.openRead(t, x), write: (slot, it) => this.openWrite(slot, it) };
  }

  async start() {
    const scene = this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(this.settings.controls.fov || 90, window.innerWidth / window.innerHeight, 0.05, 1200);
    this.world = new World(this);
    this.world.viewDist = this.settings.graphics.view_distance || 7;
    this.world.init(this.reg, this.tex, scene);
    this.world.signs = new SignBoards(this, this.world);       // the lettering on signs (signs.js)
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
    this.travel = new TravelOverlay(this);
    this.beacon = new MarkerBeacon(this);         // the map marker in the world and on the compass (beacon.js)
    this.displays = new DisplayFields(this);      // NPC Display Stands: their fields, cuffs, glow and effects (display.js)
    this._bindActions();
    this._bindMessages();
    await this.link.connect();
    this.link.send({ t: 'join', mature: matureAck() });      // (the 18+ notice accepted in this browser: mature.js)
    // after a dropped connection the link reconnects by itself: join the world again
    let first = true;
    this._offs = this._offs || [];
    this._offs.push(this.link.on('open', () => { if (first) { first = false; return; } if (this.running) { this.link.send({ t: 'join', mature: matureAck() }); this.ui.notify('system', 'Reconnected to the world.'); } }));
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
      () => { for (const c of (this.chains || new Map()).values()) c.dispose(); this.chains = new Map(); this.leash = null; for (const id of [...(this.hooks || new Map()).keys()]) this._hookMesh(id, null); },
      () => { if (this._wpm) { this.scene.remove(this._wpm.grp); this._wpm.label.remove(); this._wpm.tex.dispose(); this._wpm = null; } this.waypoint = null; },
      () => { if (this.displays) this.displays.dispose(); this.displays = null; },
      () => this.world.dispose(),
      () => this.travel && this.travel.dispose(),
      () => { if (this.beacon) this.beacon.dispose(); this.beacon = null; this.marker = null; this.mapView = null; },
      () => this.debug.shutdown(),
      () => this.admin.disable(true),
      () => { for (const off of this._offs || []) off(); this._offs = []; },
      () => this.ui.dispose(),                       // (last: your live portrait stops, the HUD leaves the page)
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
      this.playerName = m.player.name || null;
      this.player.setPos(m.player.pos);
      this.player.yaw = m.player.yaw || 0;
      this.player.pitch = m.player.pitch || 0;
      this.player.ready = true;
      this.tags = m.player.tags || {};
      this.hud = m.player.hud;
      this.env.setClock(m.clock);
      this.env.setWeather(m.weather);
      this.favorite = m.favorite;
      if (this.travel) this.travel.onWelcome();
      this.ui.updatePortrait(true);
      this.ui.notify('world', 'Welcome to ' + m.world + '.');
    });
    on('inv', (m) => {
      this.inv.slots = m.inv.slots;
      this.inv.outfit = m.outfit || {};
      // (an inventory sent before the server heard of a slot you just picked would put the old one back - and Q would
      // then drop the wrong thing: a choice made in the last second stands)
      if (!(performance.now() - (this._hotbarT || -1e9) < 1000)) this.inv.hotbar = m.hotbar;
      this.inv.wallet = m.wallet;
      this.inv.grid = m.grid || [null, null, null, null];
      this.inv.ammo = m.ammo || {};
      this.ui.updateHotbar(this.inv);
      this.player.setOutfitColor(this.inv.outfit);
      for (const k of ['inventory', 'container', 'station', 'shop']) { const w = this.ui.find(k); if (w && w.obj) w.obj.refresh(); }
    });
    // the waypoint: where it stands (null: none set) - its marker is drawn through the world while shown (O)
    on('waypoint', (m) => { this.waypoint = m.pos || null; });
    // the world map's view and its marker, kept with the player on the server (map.js, beacon.js)
    on('map_state', (m) => { this.mapView = m.view || null; this.marker = m.marker || null; this.bookmarks = m.bookmarks || []; });
    // the map's address book, as the server keeps it (an open map lists it again)
    on('bookmarks', (m) => { this.bookmarks = m.list || []; const w = this.ui.find('map'); if (w && w.obj && w.obj.onBookmarks) w.obj.onBookmarks(); });
    on('marker', (m) => { this.marker = m.marker || null; const w = this.ui.find('map'); if (w && w.obj && w.obj.onMarker) w.obj.onMarker(); });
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
      if (!!m.hud.creative !== !!this.creative) {
        this.creative = !!m.hud.creative;
        this.ui.updateCanister(this.capsules || [], this.creative, this.capSel);
        const iw = this.ui.find('inventory');
        if (iw && iw.obj) iw.obj.render();             // the palette comes and goes with creative mode
      }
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
    on('correct', (m) => {
      this.player.setPos(m.pos);
      if (m.respawn) { this.player.dead = false; this.player.setFlying(false); const w = this.ui.find('death'); if (w) this.ui.close(w); }
    });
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
    on('sign_edit', (m) => this.openWin(signEditor(this, m), { sticky: true }));
    // the NPC Display Stand: its settings panel (docked on the right, the world still seen), its live state, the presets
    on('display_open', (m) => {
      const w = this.ui.find('display');
      if (w && w.obj && w.obj.samePos(m.pos)) w.obj.refresh(m); else this.openWin(displayMenu(this, m), { sticky: true, dim: false });
    });
    on('display_state', (m) => { if (this.displays) this.displays.onState(m); const w = this.ui.find('display'); if (w && w.obj) w.obj.onState(m); });
    on('display_presets', (m) => { const w = this.ui.find('display'); if (w && w.obj) w.obj.onPresets(m.list); });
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
    on('lightning', (m) => { if (!(this.travel && this.travel.active)) this.env.lightning(m); });
    // fast travel: the screen while on the road (travel.js); a hidden town found joins the map
    on('travel', (m) => this.travel.onMessage(m));
    // a town come into sight, a site come upon: on your map now (the map, if it is open, asks what is on it)
    on('map_found', () => { const w = this.ui.find('map'); if (w && w.obj) w.obj.refresh(); });
    on('map_dirty', async () => {
      try { this.mapInfo = await apiGet('worldmap.json'); const w = this.ui.find('map'); if (w && w.obj) w.obj.refresh(); } catch (e) { /* later */ }
    });
    on('news', (m) => this.ui.notify('news', m.item.text));
    on('news_all', (m) => { for (const n of m.news.slice(-3)) this.journal.push({ kind: 'news', text: n.text, t: Date.now() }); });
    on('pickup', (m) => { this.entities.forget(m.id); if (m.by === 'player') this.audio.pickup(); });   // gone at once, not a snapshot later
    on('close', () => {});
  }

  // creative mode: J on a person catches them in a capsule; J at a spot sets the last one caught down there; J at an NPC
  // Display Stand puts the chosen one into its field (or, with the canister empty, takes its occupant out)
  _capsule() {
    const p = this.player;
    const t = p.targetEnt;
    if (t && t.last && t.last.type === 'npc' && !t.last.dead) { this.link.send({ t: 'capsule', op: 'capture', id: t.id }); return; }
    const origin = this.camera.position.clone();
    const dir = new THREE.Vector3(0, 0, -1).applyQuaternion(this.camera.quaternion);
    const hit = this.world.raycast(origin, dir, 14);
    // (the stand before the nearest-looked cone, which would grab the person floating just above the plate, and before
    // the 'near' rule, which would grab a bystander beside it)
    if (hit && this.displays && hit.id === this.displays.standId) {
      const st = this.displays.standAt(hit.x, hit.y, hit.z);
      const occ = (st && st.occ) || (this.world.getTile(hit.x, hit.y, hit.z) || {}).occ || null;
      if (this.capsules && this.capsules.length) {
        const sel = this.capsules[this.capSel ?? this.capsules.length - 1];
        this.link.send({ t: 'capsule', op: 'display', x: hit.x, y: hit.y, z: hit.z, id: sel ? sel.id : null });
      } else if (occ) this.link.send({ t: 'capsule', op: 'capture', id: occ });
      else this.ui.notify('system', 'Catch someone with J first - then J at the stand puts them in its field.');
      return;
    }
    const n = this._nearestLooked();
    if (n && n.last && n.last.type === 'npc' && !n.last.dead) { this.link.send({ t: 'capsule', op: 'capture', id: n.id }); return; }
    if (!this.capsules || !this.capsules.length) { this.ui.notify('system', 'Look at someone and press J to catch them in a capsule.'); return; }
    if (!hit) { this.ui.notify('system', 'Look at the ground where they should go.'); return; }
    // aiming at the ground right beside someone (lying there, say): it's them you mean - catch them, don't set
    // someone else down on top of them
    const near = [...this.entities.map.values()].find((e) => e.last && e.last.type === 'npc' && !e.last.dead && e.pos &&
      Math.hypot(e.pos[0] - (hit.x + 0.5), e.pos[2] - (hit.z + 0.5)) < 1.4 && Math.abs(e.pos[1] - (hit.y + 1)) < 2);
    if (near) { this.link.send({ t: 'capsule', op: 'capture', id: near.id }); return; }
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
    if (typeof m.kind === 'string' && m.kind.startsWith('display_')) {
      // a Display Stand's field coming up, collapsing, breaking, pried at (display.js) - with the capsule's own burst
      // where someone comes out of one or is set down (not when they are caught out of it, nor for a death)
      if (this.displays) this.displays.onFx(m);
      const burst = m.kind === 'display_in' || (m.kind === 'display_out' && m.why !== 'capture' && m.why !== 'death');
      const at = m.pos || (Array.isArray(m.at) ? [m.at[0] + 0.5, m.at[1], m.at[2] + 0.5] : null);
      if (burst && at) this._capsuleFx(at, false);
      return;
    }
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
    } else if (m.kind === 'waypoint_tp') {
      this.audio.open && this.audio.open();
      this.ui.notify('system', 'Back at your waypoint.');
    } else if (m.kind === 'collar_hook' || m.kind === 'collar_unhook') {
      this.audio.chain(1.0, true);
      setTimeout(() => this.audio.chain(0.5, false), 120);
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
  // "Map" on a house or a lot for sale: the map opens on it, with a pin there (not your marker)
  mapMark(x, z, label) {
    this.mapPin = { x, z, label };
    this.mapView = { cx: x, cz: z, scale: Math.max(1, (this.mapView && this.mapView.scale) || 0) };
    this.openMap();
  }

  onUIClosed() {
    this.input.uiMode = false;
    // (after Escape, the pointer comes back once the key is up: input.js lockSoon)
    if (this.running && !this.admin.active && !this.player.dead) this.input.lockSoon();
  }

  selectHotbar(i) {
    this.inv.hotbar = i;
    this._hotbarT = performance.now();
    this.ui.updateHotbar(this.inv);
    this.link.send({ t: 'hotbar', i });
  }

  async quitToMenu() {
    if (this._quitting) return;              // a second click while saving does nothing
    this._quitting = true;
    try { this.ui.closeAll(); } catch (e) { console.error(e); }
    const note = h('div', { class: 'saving-note' }, h('i', { class: 'ri ri-seal' }), 'Saving the world...');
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
      if (this.travel && this.travel.active && a !== 'screenshot') return;      // on the road (travel.js)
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
        case 'waypoint_show':
          if (open) break;
          if (!this.waypoint) { this.ui.notify('system', 'No waypoint yet: set one down first (it\'s in your pack).'); break; }
          this.waypointShow = !this.waypointShow;
          try { localStorage.setItem('waypoint_show', this.waypointShow ? '1' : '0'); } catch (e2) { /* private mode */ }
          this.ui.notify('system', this.waypointShow ? 'Waypoint marker shown.' : 'Waypoint marker hidden.');
          break;
        case 'waypoint_tp': if (!open) this.link.send({ t: 'waypoint', op: 'tp' }); break;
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
        case 'pause': {
          // one press of Escape does one thing: close the window on top, leave the admin view, or pause - never two
          const esc = !!(e && e.code === 'Escape');
          if (esc && this.input.escUsed) break;
          if (esc && top && top.kind === 'pause' && performance.now() - (this._pauseByLock || -1e9) < 400) { this.input.escUsed = true; break; }
          if (esc) this.input.escUsed = true;
          if (open) { const w = this.ui.top(); if (w && w.kind !== 'death') this.ui.close(w); else if (!w) this.ui.closeChat(); }
          else if (this.admin.active) this.admin.toggle();
          else this.openWin(P.pauseWindow(this));
          break;
        }
        default: break;
      }
    });
    const offLock = this.input.on('lock', (locked) => {
      if (locked) { this._lockedOnce = true; this.ui.clickToPlay(false); return; }
      if (!this.running || this.ui.isOpen() || this.admin.active || this.player.dead || this.input.listening) return;
      // before the first capture (the browser needs a click) show a hint instead of pausing
      if (!this._lockedOnce) { this.ui.clickToPlay(true); return; }
      // let go by the very Escape press that has just closed a window: back to the game, not the pause menu
      if (this.input.escapeEcho()) { this.input.lockSoon(); return; }
      this.input.escUsed = true;
      this._pauseByLock = performance.now();
      this.openWin(P.pauseWindow(this));
    });
    const offErr = this.input.on('lockerror', () => { if (this.running && !this.ui.isOpen() && !this.admin.active) this.ui.clickToPlay(true); });
    const offEsc = this.input.on('escape', () => {
      if (this.input.escUsed) return;               // (Escape in a text field: it closes that window and nothing else)
      this.input.escUsed = true;
      if (this.ui.isOpen()) { const w = this.ui.top(); if (w) this.ui.close(w); else this.ui.closeChat(); }
    });
    this._offs = [off, offLock, offErr, offEsc];
  }

  _nearestLooked() {
    // the NPC closest to the crosshair within 8 m
    let best = null;
    const cam = this.camera;
    const dir = new THREE.Vector3(0, 0, -1).applyQuaternion(cam.quaternion);
    for (const e of this.entities.map.values()) {
      if (!e.pos || e.last.type !== 'npc') continue;
      const s = e.last;
      const lying = !!(s.dead || s.uncon || s.sleep || s.anim === 'faint' || s.anim === 'unconscious');
      // aim at the chest - or, for someone lying down, at the body on the ground (a wider cone: it is longer)
      const v = new THREE.Vector3(e.pos[0] - cam.position.x, e.pos[1] + (lying ? 0.3 : 1.4) - cam.position.y, e.pos[2] - cam.position.z);
      const d = v.length();
      if (d > 8) continue;
      const a = v.normalize().dot(dir);
      if (a > (lying ? 0.86 : 0.93) && (!best || a > best[0])) best = [a, e];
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
    // the camera drawn: the overseer's (F6) while in that view or flying between it and your eyes, else your own
    if (this.admin.camOn) this.admin.update(dt);
    const view = this.admin.camOn ? this.admin.camera : this.camera;
    this.env.update(dt, view.position);
    this.entities.update(dt, view);
    this._chains(dt);
    if (this.displays) this.displays.update(dt);     // (after the people are posed: the cuffs follow their joints)
    this._waypointMarker();
    if (this.beacon) this.beacon.update(dt);
    this.debug.update(dt);
    this.ui.tick();
    this._closeGoneNpcMenu();
    this.ui.updateCompass(p.yaw);
    this._targetText();
    document.getElementById('underwater').style.opacity = this.underwater ? '1' : '0';
    this.renderer.render(this.scene, view);
    this.player.renderViewmodel(this.renderer);          // (nothing while the arm is out of sight: player.js)
    this.input.endFrame();
  }

  // collar chains: the one in your hand runs from your hand to their collar; one nobody holds hangs from the collar
  // and trails along the ground behind them (see chain.js for the physics)
  _chains(dt) {
    this.chains = this.chains || new Map();
    const want = new Map();
    for (const e of this.entities.map.values()) {
      if (e.last && e.last.collar && !e.last.disp && e.model && e.model.collarPoint && !(e.dist > 48)) want.set(e.id, e);
    }
    for (const [id, c] of this.chains) if (!want.has(id)) { c.dispose(); this.chains.delete(id); this._hookMesh(id, null); }
    const b = this._chainB || (this._chainB = new THREE.Vector3());
    const a = this._chainA || (this._chainA = new THREE.Vector3());
    for (const [id, e] of want) {
      let c = this.chains.get(id);
      // the leash is measured body to body; the chain itself runs from the hand (half a metre out in front) to the
      // ring at the front of the collar - so it is that much shorter, and goes taut just as the leash does
      if (!c) { c = new Chain(this.scene, this.world, Math.max(1.5, ((this.leash && this.leash.len) || 4.2) - 0.75), 34, this.audio); this.chains.set(id, c); }
      if (!e.model.collarPoint(b)) continue;
      const hk = e.last.hook;
      this._hookMesh(id, hk);
      const full = (this.leash && this.leash.len) || 4.2;
      c.setLength(Math.max(1.5, hk ? full - 0.25 : full - 0.75));
      if (hk) {
        a.set(hk[0], hk[1], hk[2]);              // fixed to its hook on the wall
        c.update(dt, a, b);
      } else if (this.leash && this.leash.id === id && !this.player.dead) {
        if (this.admin.camOn) {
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

  // the waypoint's marker: a pillar of light from the stone up into the sky and a glowing diamond over it with the
  // distance, both drawn through everything in between so it can always be found (O shows or hides it)
  _waypointMarker() {
    if (this.waypointShow === undefined) {
      try { this.waypointShow = localStorage.getItem('waypoint_show') !== '0'; } catch (e) { this.waypointShow = true; }
    }
    const wp = this.waypoint;
    const on = !!(wp && this.waypointShow && !this.admin.camOn);
    if (!this._wpm) {
      if (!on) return;
      const grp = new THREE.Group();
      const beamMat = new THREE.MeshBasicMaterial({ color: 0x6ab8ff, transparent: true, opacity: 0.28, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending });
      const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 80, 8, 1, true), beamMat);
      beam.position.y = 40.5;
      beam.renderOrder = 998;
      const c = document.createElement('canvas'); c.width = c.height = 64;
      const x = c.getContext('2d');
      x.translate(32, 32); x.rotate(Math.PI / 4);
      x.fillStyle = 'rgba(120,200,255,0.95)'; x.fillRect(-16, -16, 32, 32);
      x.strokeStyle = 'rgba(255,255,255,0.95)'; x.lineWidth = 4; x.strokeRect(-16, -16, 32, 32);
      const tex = new THREE.CanvasTexture(c);
      const icon = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, depthWrite: false, transparent: true }));
      icon.renderOrder = 999;
      grp.add(beam, icon);
      this.scene.add(grp);
      const label = h('div', { class: 'wp-label' });         // (a small plate edged in the waypoint's blue: style.css)
      document.body.appendChild(label);
      this._wpm = { grp, beam, icon, label, tex };
    }
    const m = this._wpm;
    m.grp.visible = on;
    m.label.style.display = 'none';
    if (!on) return;
    const cam = this.camera;
    m.grp.position.set(wp[0] + 0.5, wp[1] + 1, wp[2] + 0.5);
    const d = Math.hypot(wp[0] + 0.5 - cam.position.x, wp[1] + 1 - cam.position.y, wp[2] + 0.5 - cam.position.z);
    const hy = 1.2 + Math.min(6, d * 0.04);
    m.icon.position.y = hy;
    const sc = Math.max(0.5, d * 0.045);                     // about the same size on screen, near or far
    m.icon.scale.set(sc, sc, 1);
    m.beam.material.opacity = Math.min(0.32, 0.08 + d * 0.004);
    const v = new THREE.Vector3(wp[0] + 0.5, wp[1] + 1 + hy, wp[2] + 0.5).project(cam);
    if (v.z < 1 && Math.abs(v.x) < 1.05 && Math.abs(v.y) < 1.05) {
      m.label.style.display = '';
      m.label.style.left = ((v.x + 1) / 2 * window.innerWidth) + 'px';
      m.label.style.top = ((1 - v.y) / 2 * window.innerHeight - 14) + 'px';
      m.label.textContent = 'Waypoint ' + Math.round(d) + ' m';
    }
  }

  // the hook a chain is fixed to: a steel plate on the block's face with a ring standing out from it
  _hookMesh(id, hk) {
    this.hooks = this.hooks || new Map();
    const cur = this.hooks.get(id);
    const key = hk ? hk.join(',') : null;
    if (cur && cur.key === key) return;
    if (cur) { this.scene.remove(cur.grp); cur.grp.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); }); this.hooks.delete(id); }
    if (!hk) return;
    const N = [[0, -1, 0], [0, 1, 0], [0, 0, -1], [0, 0, 1], [-1, 0, 0], [1, 0, 0]][hk[3]] || [0, 0, -1];
    const n = new THREE.Vector3(N[0], N[1], N[2]);
    const mat = new THREE.MeshPhongMaterial({ color: 0x7b8088, specular: 0xe6e9f0, shininess: 70, emissive: 0x16181c });
    const grp = new THREE.Group();
    const plate = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.24, 0.05), mat);
    plate.position.z = 0.025;
    const boss = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.06, 0.08), mat);
    boss.position.z = 0.07;
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.065, 0.016, 6, 14), mat);
    ring.rotation.y = Math.PI / 2;              // the ring stands out from the wall
    ring.position.z = 0.12;
    for (const bolt of [[-0.08, -0.08], [0.08, -0.08], [-0.08, 0.08], [0.08, 0.08]]) {
      const bm = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.03, 0.02), mat);
      bm.position.set(bolt[0], bolt[1], 0.055);
      grp.add(bm);
    }
    grp.add(plate, boss, ring);
    // on the block's face: the group's +z points out of the block
    grp.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
    grp.position.set(hk[4] + 0.5 + N[0] * 0.5, hk[5] + 0.5 + N[1] * 0.5, hk[6] + 0.5 + N[2] * 0.5);
    this.scene.add(grp);
    this.hooks.set(id, { grp, key });
  }

  // which person's chain is hooked to the block at (x, y, z), if any
  hookOn(x, y, z) {
    for (const e of this.entities.map.values()) {
      const hk = e.last && e.last.hook;
      if (hk && hk[4] === x && hk[5] === y && hk[6] === z) return e.id;
    }
    return null;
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
