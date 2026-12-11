// Boot: load the registry and settings, paint all textures, create the renderer and input,
// then show the main menu. Switches between the menu and a running game.
import * as THREE from 'three';
import { apiGet } from './net.js';
import { setup as setupShapes } from './shapes.js';
import { buildBlockTextures } from './textures.js';
import { initSprites } from './sprites.js';
import { initModels, setPersonOptions } from './models.js';
import { Input } from './input.js';
import { Audio } from './audio.js';
import { Menu } from './menu.js';
import { Game } from './game.js';
import { installIcons } from './icons.js';
import { uiAlert } from './dialog.js';

const bar = document.getElementById('boot-bar');
const msg = document.getElementById('boot-msg');
const step = (f, text) => { bar.style.width = Math.round(f * 100) + '%'; msg.textContent = text; };

class Boot {
  async start() {
    try {
      installIcons();                     // (every icon of the interface, as CSS classes: icons.js)
      step(0.05, 'Checking graphics');
      const canvas = document.getElementById('game');
      const gl = canvas.getContext('webgl2', { antialias: false, powerPreference: 'high-performance' });
      if (!gl) throw new Error('This game needs WebGL2. Please use a current Chrome, Edge or Firefox with hardware acceleration enabled.');
      this.canvas = canvas;
      this.renderer = new THREE.WebGLRenderer({ canvas, context: gl, antialias: false, powerPreference: 'high-performance', preserveDrawingBuffer: true });
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.setClearColor(0x000000, 1);
      step(0.15, 'Contacting the world server');
      const [reg, settings, state] = await Promise.all([apiGet('registry'), apiGet('settings'), apiGet('state')]);
      this.reg = reg;
      this.title = state.title || 'Sentient World';
      this.version = state.version || '';
      document.title = this.title;
      step(0.35, 'Shaping ' + reg.blocks.length + ' kinds of block');
      setupShapes(reg.blocks);
      await new Promise((r) => setTimeout(r, 10));
      step(0.5, 'Painting textures');
      this.tex = buildBlockTextures(reg.blocks, reg.stations);
      step(0.8, 'Forging ' + Object.keys(reg.items).length + ' item icons');
      initSprites(reg, this.tex);
      initModels(reg);
      this.input = new Input(canvas);
      this.audio = new Audio(null);
      this.applySettings(settings);
      step(1, 'Ready');
      document.getElementById('boot').remove();
      this.menu = new Menu(this);
      // a world may already be running (the page was reloaded): offer it via Continue
      await this.showMenu();
      window.__boot = this;
    } catch (e) {
      console.error(e);
      msg.textContent = String(e.message || e);
      msg.style.color = '#ff7a6a';
    }
  }

  applySettings(s) {
    const skinny = !!(s.gameplay && s.gameplay.skinny);
    const reshape = this.settings && !!(this.settings.gameplay && this.settings.gameplay.skinny) !== skinny;
    setPersonOptions({ skinny });
    this.settings = s;
    this.input.setKeys(s.controls.keys);
    this.audio.setVolumes(s.audio);
    if (this.game) {
      const g = this.game;
      g.settings = s;
      if (g.world.viewDist !== s.graphics.view_distance) g.world.viewDist = s.graphics.view_distance;
      g.env.clouds && (g.env.clouds.visible = s.graphics.clouds !== false);
      g._resize && g._resize();
      if (s.gameplay && s.gameplay.subtitles === false && g.ui && g.ui.subtitle) g.ui.subtitle.textContent = '';   // switched off: clear at once
      if (reshape && g.entities) g.entities.rebuildAll();
      if (g.ui && g.ui.updatePortrait) g.ui.updatePortrait(false);     // (your look, changed in Settings: the tray's portrait)
    }
  }

  async showMenu() {
    if (this.game) { this.game = null; }
    this.renderer.setClearColor(0x05080a, 1);
    this.renderer.clear();
    await this.menu.show();
  }

  async startGame() {
    // one game at a time: a double click on Continue (or Play) started a second game beside the first - its frame
    // loop ran on unseen, its name tags stayed fixed on the screen, and it was never stopped when you left the world
    if (this._starting || (this.game && this.game.running)) return;
    this._starting = true;
    try {
      this.menu.hide();
      const g = new Game(this);
      this.game = g;
      try {
        await g.start();
      } catch (e) {
        console.error(e);
        this.game = null;
        await this.showMenu();
        uiAlert('Could not start the game: ' + e.message, { title: 'The world would not open', icon: 'warn' });
      }
    } finally {
      this._starting = false;
    }
  }
}

new Boot().start();
