// Input: two bindings per action (keyboard codes or Mouse0..4), pointer lock, wheel, rebinding.
import { Emitter } from './util.js';

export const ACTION_LABELS = {
  forward: 'Move forward', back: 'Move back', left: 'Strafe left', right: 'Strafe right', jump: 'Jump / swim up', sprint: 'Sprint',
  crouch: 'Crouch / sneak', interact: 'Interact (talk, open, use)', attack: 'Attack / break', use: 'Use item / place', inventory: 'Inventory',
  drop: 'Drop item', map: 'World map', chat: 'Chat / speak', inspect_npc: 'Inspect NPC (F2)', admin: 'Admin view (F6)', debug: 'Debug overlay (F7)', npc_debug: 'Full NPC debug (F10)',
  creative: 'Creative mode (F4)', capsule: 'Capsule: catch / set down a person (creative)',
  capsule_prev: 'Capsules: select the one above (creative)', capsule_next: 'Capsules: select the one below (creative)',
  waypoint_show: 'Waypoint: show / hide its marker', waypoint_tp: 'Waypoint: go back to it',
  party: 'Party & reputation', journal: 'Journal & news', market: 'Stock market', thoughts: 'Read thoughts', pause: 'Pause menu',
  screenshot: 'Screenshot', hotbar1: 'Hotbar 1', hotbar2: 'Hotbar 2', hotbar3: 'Hotbar 3', hotbar4: 'Hotbar 4', hotbar5: 'Hotbar 5',
  hotbar6: 'Hotbar 6', hotbar7: 'Hotbar 7', hotbar8: 'Hotbar 8', hotbar9: 'Hotbar 9', zoom: 'Zoom', walk_toggle: 'Walk toggle',
  lean_left: 'Lean left', lean_right: 'Lean right', holster: 'Draw / holster weapon', sit: 'Sit down',
};

// browser shortcuts we never want while playing
const BLOCK_DEFAULT = new Set(['Tab', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'Space', 'ArrowUp', 'ArrowDown', 'PageUp', 'PageDown',
  'ArrowLeft', 'ArrowRight', 'AltLeft', 'AltRight', 'Quote', 'Slash', 'Backspace', 'ContextMenu']);

export function keyName(code) {
  if (!code) return '—';
  if (code.startsWith('Key')) return code.slice(3);
  if (code.startsWith('Digit')) return code.slice(5);
  const m = { Mouse0: 'LMB', Mouse1: 'MMB', Mouse2: 'RMB', Mouse3: 'Mouse 4', Mouse4: 'Mouse 5', ShiftLeft: 'L-Shift', ShiftRight: 'R-Shift',
    ControlLeft: 'L-Ctrl', ControlRight: 'R-Ctrl', AltLeft: 'L-Alt', AltRight: 'R-Alt', Space: 'Space', Escape: 'Esc', ArrowUp: '↑',
    ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', CapsLock: 'Caps', PageUp: 'Page Up', PageDown: 'Page Down', Enter: 'Enter', Backquote: '`', WheelUp: 'Wheel ↑', WheelDown: 'Wheel ↓' };
  return m[code] || code;
}

export class Input extends Emitter {
  constructor(canvas) {
    super();
    this.canvas = canvas;
    this.down = new Set();
    this.pressed = new Set();     // codes pressed since last frame
    this.released = new Set();
    this.keys = {};
    this.code2actions = new Map();
    this.mdx = 0; this.mdy = 0;
    this.wheel = 0;
    this.locked = false;
    this.listening = null;
    this.uiMode = true;          // menus/panels open: game actions off
    this.typing = false;
    this.wantLock = false;
    // Escape: one press does one thing. escUsed: the press going on has done it (closed a window, opened the pause
    // menu); escDown: it is still held - the pointer is taken back only once it is up (lockSoon)
    this.escAt = -1e9; this.escUpAt = -1e9; this.escDown = false; this.escUsed = false;
    this._lockAfterEsc = false;
    this.taps = new Map();       // code -> {prev, last, used}: the last two presses of a key (double presses)
    this._bind();
  }

  setKeys(keys) {
    this.keys = keys;
    this.code2actions.clear();
    for (const a in keys) for (const c of keys[a]) {
      if (!c) continue;
      if (!this.code2actions.has(c)) this.code2actions.set(c, []);
      this.code2actions.get(c).push(a);
    }
  }

  _bind() {
    const isTyping = (e) => {
      const t = e.target;
      return t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable);
    };
    // Escape is seen first (capture), wherever it lands - a text field, the chat box - before anything acts on it
    window.addEventListener('keydown', (e) => {
      if (e.code === 'Escape' && !e.repeat) { this.escAt = performance.now(); this.escDown = true; this.escUsed = false; }
    }, true);
    window.addEventListener('keyup', (e) => {
      if (e.code === 'Escape') { this.escDown = false; this.escUpAt = performance.now(); this._escReleased(false); }
    }, true);
    window.addEventListener('blur', () => { if (this.escDown) { this.escDown = false; this._escReleased(false); } });
    window.addEventListener('keydown', (e) => {
      if (this.listening) {
        e.preventDefault();
        const cb = this.listening; this.listening = null;
        cb(e.code === 'Escape' ? null : e.code === 'Backspace' ? '' : e.code);
        return;
      }
      if (isTyping(e)) {
        if (e.code === 'Escape') { e.target.blur(); this.emit('escape'); e.preventDefault(); }
        return;
      }
      if (BLOCK_DEFAULT.has(e.code) || this.code2actions.has(e.code)) e.preventDefault();
      if (e.ctrlKey && ['KeyS', 'KeyD', 'KeyF', 'KeyP', 'KeyG', 'KeyH', 'KeyJ', 'KeyR', 'KeyU'].includes(e.code)) e.preventDefault();
      if (!e.repeat) {
        // (timed by the key event itself, not by when a busy page got round to it)
        const tp = this.taps.get(e.code);
        this.taps.set(e.code, { prev: tp && !tp.used ? tp.last : -1e9, last: e.timeStamp || performance.now(), used: false });
        this.down.add(e.code);
        this.pressed.add(e.code);
        this.emit('key', e.code);
        for (const a of this.code2actions.get(e.code) || []) this.emit('action', a, e);
      }
    });
    window.addEventListener('keyup', (e) => {
      if (BLOCK_DEFAULT.has(e.code)) e.preventDefault();
      this.down.delete(e.code);
      this.released.add(e.code);
    });
    window.addEventListener('blur', () => { this.down.clear(); });
    const mcode = (b) => 'Mouse' + b;
    this.canvas.addEventListener('mousedown', (e) => {
      if (this.listening) { e.preventDefault(); const cb = this.listening; this.listening = null; cb(mcode(e.button)); return; }
      if (!this.locked && this.wantLock && !this.uiMode) { this.lock(); return; }
      const c = mcode(e.button);
      this.down.add(c);
      this.pressed.add(c);
      this.emit('mousedown', e.button, e);
      for (const a of this.code2actions.get(c) || []) this.emit('action', a, e);
    });
    window.addEventListener('mousedown', (e) => {
      if (this.listening && e.target !== this.canvas) { e.preventDefault(); const cb = this.listening; this.listening = null; cb(mcode(e.button)); }
    }, true);
    window.addEventListener('mouseup', (e) => { const c = mcode(e.button); this.down.delete(c); this.released.add(c); this.emit('mouseup', e.button, e); });
    window.addEventListener('mousemove', (e) => {
      if (this.locked) { this.mdx += e.movementX; this.mdy += e.movementY; }
      this.mouseX = e.clientX; this.mouseY = e.clientY;
    });
    this.canvas.addEventListener('wheel', (e) => { this.wheel += Math.sign(e.deltaY); e.preventDefault(); }, { passive: false });
    document.addEventListener('contextmenu', (e) => e.preventDefault());
    document.addEventListener('pointerlockchange', () => {
      this.locked = document.pointerLockElement === this.canvas;
      if (this.locked && this.uiMode) {
        // a lock that was asked for a moment ago landed after a menu opened: a menu always has the mouse
        document.exitPointerLock();
        this.locked = false;
        return;
      }
      this.emit('lock', this.locked);
      if (!this.locked) { for (const c of [...this.down]) if (c.startsWith('Mouse')) this.down.delete(c); }
    });
    document.addEventListener('pointerlockerror', () => { this.locked = false; this.emit('lockerror'); });
  }

  lock() {
    if (this.locked || this.uiMode) return;
    try {
      const p = this.canvas.requestPointerLock({ unadjustedMovement: true });
      if (p && p.catch) p.catch(() => { try { this.canvas.requestPointerLock(); } catch (e) { /* ignore */ } });
    } catch (e) {
      try { this.canvas.requestPointerLock(); } catch (e2) { /* ignore */ }
    }
  }
  unlock() { if (document.pointerLockElement) document.exitPointerLock(); }

  // Back to the game after a window closed: take the pointer back - but if Escape closed it and is still held, only
  // once the key is up. A browser that locks the pointer while Escape is down lets it go again as the key comes up,
  // and the game would see the lock lost - the pause menu - after a single press.
  lockSoon() {
    if (!this.escDown) { this.lock(); return; }
    this._lockAfterEsc = true;
    clearTimeout(this._escT);
    this._escT = setTimeout(() => this._escReleased(true), 4000);   // (a key-up never seen: focus moved away)
  }

  _escReleased(late) {
    if (!this._lockAfterEsc) return;
    this._lockAfterEsc = false;
    clearTimeout(this._escT);
    setTimeout(() => { if (!this.uiMode && this.wantLock) this.lock(); }, late ? 0 : 40);
  }

  // The pointer lock lost because of the Escape press that has just done its one thing (closed a window): an echo of
  // that press, not a request to pause.
  escapeEcho() {
    const now = performance.now();
    const held = this.escDown && now - this.escAt < 3000;      // (a key-up the page never saw doesn't count for ever)
    return this.escUsed && (held || now - this.escUpAt < 150);
  }

  // The action's key pressed twice in quick succession (within ms) - a double-press, counted once per pair: Space in
  // creative mode takes off or lands. Works at any frame rate (the presses keep their own times).
  doublePressed(action, ms = 320) {
    const k = this.keys[action];
    if (!k) return false;
    for (const c of k) {
      if (!c || !this.pressed.has(c)) continue;
      const tp = this.taps.get(c);
      if (tp && !tp.used && tp.last - tp.prev < ms) { tp.used = true; return true; }
    }
    return false;
  }

  isDown(action) {
    const k = this.keys[action];
    if (!k) return false;
    return (k[0] && this.down.has(k[0])) || (k[1] && this.down.has(k[1]));
  }
  wasPressed(action) {
    const k = this.keys[action];
    if (!k) return false;
    return (k[0] && this.pressed.has(k[0])) || (k[1] && this.pressed.has(k[1]));
  }
  consumeMouse() { const r = [this.mdx, this.mdy]; this.mdx = 0; this.mdy = 0; return r; }
  consumeWheel() { const w = this.wheel; this.wheel = 0; return w; }
  endFrame() { this.pressed.clear(); this.released.clear(); }

  listen(cb) { this.listening = cb; }
}
