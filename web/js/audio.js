// Procedural sound: everything is synthesised (noise bursts, filtered tones), no audio files.
import { strHash, clamp } from './util.js';

const MAT = {
  stone: [1800, 0.08, 0.5], wood: [700, 0.09, 0.6], dirt: [400, 0.1, 0.5], grass: [900, 0.1, 0.35], sand: [2600, 0.12, 0.3], gravel: [1500, 0.12, 0.5],
  metal: [2600, 0.12, 0.7], glass: [3400, 0.15, 0.5], cloth: [600, 0.08, 0.25], leaves: [2200, 0.1, 0.3], snow: [1200, 0.12, 0.25], plant: [1800, 0.07, 0.25],
  water: [500, 0.2, 0.4],
};

export class Audio {
  constructor(game) {
    this.game = game;
    this.ctx = null;
    this.master = null;
    this.vol = { master: 0.8, music: 0.5, effects: 0.8, voices: 0.8 };
    this.ambience = null;
    const unlock = () => { this.ensure(); window.removeEventListener('pointerdown', unlock); window.removeEventListener('keydown', unlock); };
    window.addEventListener('pointerdown', unlock);
    window.addEventListener('keydown', unlock);
  }

  setVolumes(v) { Object.assign(this.vol, v || {}); if (this.master) this.master.gain.value = this.vol.master; }

  ensure() {
    if (this.ctx) { if (this.ctx.state === 'suspended') this.ctx.resume(); return true; }
    try {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      this.master = this.ctx.createGain();
      this.master.gain.value = this.vol.master;
      this.master.connect(this.ctx.destination);
      const len = this.ctx.sampleRate * 2;
      this.noise = this.ctx.createBuffer(1, len, this.ctx.sampleRate);
      const d = this.noise.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
      this._ambience();
      return true;
    } catch (e) { return false; }
  }

  _burst(freq, dur, gain, q = 1, type = 'bandpass', delay = 0) {
    if (!this.ctx) return;
    const t = this.ctx.currentTime + delay;
    const src = this.ctx.createBufferSource();
    src.buffer = this.noise;
    src.playbackRate.value = 0.8 + Math.random() * 0.4;
    const f = this.ctx.createBiquadFilter();
    f.type = type; f.frequency.value = freq; f.Q.value = q;
    const g = this.ctx.createGain();
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(gain * this.vol.effects, t + 0.005);
    g.gain.exponentialRampToValueAtTime(0.0005, t + dur);
    src.connect(f); f.connect(g); g.connect(this.master);
    src.start(t, Math.random()); src.stop(t + dur + 0.05);
  }

  _tone(freq, dur, gain, type = 'sine', slide = 0, delay = 0) {
    if (!this.ctx) return;
    const t = this.ctx.currentTime + delay;
    const o = this.ctx.createOscillator();
    o.type = type; o.frequency.setValueAtTime(freq, t);
    if (slide) o.frequency.exponentialRampToValueAtTime(Math.max(20, freq * slide), t + dur);
    const g = this.ctx.createGain();
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(gain * this.vol.effects, t + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0005, t + dur);
    o.connect(g); g.connect(this.master);
    o.start(t); o.stop(t + dur + 0.05);
  }

  step(mat, loud = 1) { const m = MAT[mat] || MAT.stone; this._burst(m[0] * (0.8 + Math.random() * 0.4), m[1], m[2] * 0.35 * loud, 1.2); }
  hit(mat, loud = 1) { const m = MAT[mat] || MAT.stone; this._burst(m[0], 0.06, m[2] * 0.4 * loud, 2); }
  breakBlock(mat, loud = 1) { const m = MAT[mat] || MAT.stone; this._burst(m[0] * 0.7, 0.25, m[2] * 0.7 * loud, 0.8); this._burst(m[0] * 1.4, 0.15, m[2] * 0.3 * loud, 1, 'bandpass', 0.04); }
  place(mat) { const m = MAT[mat] || MAT.stone; this._burst(m[0] * 0.6, 0.09, m[2] * 0.6, 1.5); }
  // the collar chain: a sharp clink as it snaps taut, a light rattle as it swings
  chain(loud = 0.5, taut = false) {
    if (taut) { this._burst(3400, 0.05, 0.32 * loud, 7); this._burst(2300, 0.07, 0.22 * loud, 5, 'bandpass', 0.03); this._tone(1650, 0.08, 0.05 * loud, 'triangle', 0.98, 0.01); }
    else { this._burst(4200 + Math.random() * 1600, 0.03, 0.12 * loud, 8); this._burst(2800 + Math.random() * 900, 0.025, 0.08 * loud, 8, 'bandpass', 0.02 + Math.random() * 0.03); }
  }
  swing(ranged) { if (ranged) return; this._burst(900, 0.12, 0.15, 0.6, 'highpass'); }
  impact(hit) { if (hit) { this._burst(300, 0.15, 0.6, 1); this._tone(90, 0.12, 0.3, 'sine', 0.5); } }
  gunshot(dist = 0) { const f = clamp(1 - dist / 120, 0.08, 1); this._burst(1200, 0.35, 0.9 * f, 0.5, 'lowpass'); this._tone(70, 0.3, 0.6 * f, 'sine', 0.4); this._burst(3000, 0.5, 0.15 * f, 0.4, 'bandpass', 0.05); }
  reload() { this._burst(2500, 0.05, 0.3, 3); this._burst(1800, 0.06, 0.3, 3, 'bandpass', 0.25); this._burst(2200, 0.05, 0.3, 3, 'bandpass', 0.55); }
  hurt() { this._tone(220, 0.18, 0.25, 'sawtooth', 0.6); this._burst(500, 0.1, 0.25, 1); }
  pickup() { this._tone(660, 0.06, 0.18, 'triangle'); this._tone(990, 0.08, 0.15, 'triangle', 1, 0.05); }
  craft() { this._burst(1600, 0.06, 0.3, 2); this._burst(1100, 0.08, 0.3, 2, 'bandpass', 0.1); this._tone(520, 0.12, 0.12, 'triangle', 1, 0.18); }
  open() { this._burst(500, 0.18, 0.35, 1.5); this._tone(160, 0.2, 0.08, 'sawtooth', 1.3); }
  click() { this._tone(1400, 0.03, 0.12, 'square'); }
  thunder(dist = 50) {
    if (!this.ensure()) return;
    const f = clamp(1 - dist / 400, 0.15, 1);
    const delay = dist / 343;
    this._burst(90, 2.5, 0.9 * f, 0.4, 'lowpass', delay);
    this._burst(200, 1.2, 0.5 * f, 0.5, 'lowpass', delay + 0.1);
  }
  music(inst, skill = 0.3) {
    // a short phrase on a pentatonic scale; better players play more notes in tune
    const scale = [261.6, 293.7, 329.6, 392, 440, 523.3, 587.3];
    const type = inst === 'flute' ? 'sine' : inst === 'drum' ? 'triangle' : 'triangle';
    const n = 4 + Math.floor(skill * 6);
    for (let i = 0; i < n; i++) {
      const f = inst === 'drum' ? 110 : scale[Math.floor(Math.random() * scale.length)] * (Math.random() < 0.2 ? 0.5 : 1) * (1 + (Math.random() - 0.5) * (1 - skill) * 0.06);
      this._tone(f, 0.35, 0.12, type, inst === 'drum' ? 0.5 : 1, i * 0.22);
    }
  }
  voice(id, text, dist = 3) {
    // babble: syllables pitched per person
    if (!this.ctx || this.vol.voices <= 0) return;
    const h = strHash(String(id));
    const base = 110 + (h % 140);
    const n = Math.min(14, Math.ceil((text || '').length / 5));
    const f = clamp(1 - dist / 20, 0.05, 1) * this.vol.voices;
    for (let i = 0; i < n; i++) {
      const t = this.ctx.currentTime + i * 0.09;
      const o = this.ctx.createOscillator();
      o.type = 'sawtooth';
      o.frequency.setValueAtTime(base * (0.9 + Math.random() * 0.35), t);
      const flt = this.ctx.createBiquadFilter();
      flt.type = 'bandpass'; flt.frequency.value = 600 + Math.random() * 1400; flt.Q.value = 4;
      const g = this.ctx.createGain();
      g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.05 * f, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0005, t + 0.08);
      o.connect(flt); flt.connect(g); g.connect(this.master);
      o.start(t); o.stop(t + 0.1);
    }
  }

  _ambience() {
    // continuous wind and rain beds, mixed by the weather every frame
    const mk = (freq, type) => {
      const src = this.ctx.createBufferSource();
      src.buffer = this.noise; src.loop = true;
      const f = this.ctx.createBiquadFilter(); f.type = type; f.frequency.value = freq;
      const g = this.ctx.createGain(); g.gain.value = 0;
      src.connect(f); f.connect(g); g.connect(this.master);
      src.start();
      return { f, g };
    };
    this.wind = mk(400, 'lowpass');
    this.rainBed = mk(5000, 'highpass');
    this.ambience = true;
  }

  updateAmbience(env, indoors) {
    if (!this.ctx || !this.ambience || !env) return;
    const c = env.cur;
    const shelter = indoors ? 0.35 : 1;
    this.wind.g.gain.value = clamp((0.02 + c.wind * 0.08 + c.storm * 0.12) * shelter) * this.vol.effects;
    this.wind.f.frequency.value = 250 + c.wind * 500 + Math.sin(performance.now() / 1700) * 80;
    this.rainBed.g.gain.value = clamp(c.rain * 0.12 * shelter + c.snow * 0.01) * this.vol.effects;
  }
}
