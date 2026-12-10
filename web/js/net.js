// HTTP API and the WebSocket link to the game server.
import { Emitter } from './util.js';

export async function apiGet(path) {
  const r = await fetch('/api/' + path, { cache: 'no-store' });
  const ct = r.headers.get('Content-Type') || '';
  if (ct.startsWith('application/json')) {
    const j = await r.json();
    if (!r.ok && j && j.error) throw new Error(j.error);
    return j;
  }
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r;
}

export async function apiPost(path, body) {
  const r = await fetch('/api/' + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok && j && j.error) throw new Error(j.error);
  return j;
}

export async function fetchChunk(cx, cz, signal) {
  const r = await fetch(`/chunk?cx=${cx}&cz=${cz}&wait=1.5`, { cache: 'no-store', signal });
  if (r.status === 202) return null;
  if (!r.ok) throw new Error('chunk ' + r.status);
  return await r.arrayBuffer();
}

export class Link extends Emitter {
  constructor() {
    super();
    this.ws = null;
    this.open = false;
    this.queue = [];
    this.rtt = 0;
    this.closedByUs = false;
    this.stats = { in: 0, out: 0, bytesIn: 0 };
  }

  connect() {
    return new Promise((resolve, reject) => {
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(proto + '//' + location.host + '/ws');
      this.ws = ws;
      let settled = false;
      ws.onopen = () => {
        this.open = true;
        for (const m of this.queue) ws.send(m);
        this.queue = [];
        this.emit('open');
        if (!settled) { settled = true; resolve(); }
        clearInterval(this._ping);
        this._ping = setInterval(() => this.send({ t: 'ping', c: performance.now() }), 4000);
      };
      ws.onmessage = (ev) => {
        this.stats.in++;
        this.stats.bytesIn += ev.data.length || 0;
        let m;
        try { m = JSON.parse(ev.data); } catch (e) {
          // never silently: a lost entity snapshot leaves everything on screen where it was (now and then is enough)
          const now = performance.now();
          if (!(now - (this._badT || -1e9) < 10000)) { this._badT = now; console.error('unreadable message from the server:', e.message, String(ev.data).slice(0, 160)); }
          return;
        }
        if (m.t === 'pong') { this.rtt = performance.now() - m.c; return; }
        this.emit('msg', m);
        this.emit(m.t, m);
      };
      ws.onclose = () => {
        this.open = false;
        clearInterval(this._ping);
        this.emit('close');
        if (!settled) { settled = true; reject(new Error('connection failed')); }
        if (!this.closedByUs) setTimeout(() => this.connect().catch(() => {}), 1500);
      };
      ws.onerror = () => {};
    });
  }

  send(obj) {
    const s = JSON.stringify(obj);
    this.stats.out++;
    if (this.open && this.ws.readyState === 1) this.ws.send(s);
    else if (this.queue.length < 200) this.queue.push(s);
  }

  close() {
    this.closedByUs = true;
    if (this.ws) this.ws.close();
  }
}
