// The sign editor: writing on a sign you have just put up, one of your own, or a blank one ({t: 'sign_edit'} from the
// server; {t: 'sign_write'} back). The sign itself is drawn as you type - the same lettering, in the same style, as it
// will have in the world (signs.js).
import { h, panel } from './util.js';
import { icon } from './icons.js';
import { T } from './shapes.js';
import { SIGN_W, SIGN_H, signStyle } from './signtext.js';
import { drawSignPreview } from './signs.js';

const LINE_CHARS = 40;

export function signEditor(game, m) {
  const w = game.world;
  const id = w.get(m.x, m.y, m.z);
  const name = m.block || (T.shape[id] === 'sign' ? T.name[id] : 'sign');     // (the block itself may not have arrived yet)
  const tile = w.getTile(m.x, m.y, m.z) || {};
  const style = signStyle(tile, name, m.x, m.y, m.z);
  const maxLines = name === 'menu_board' ? 8 : 4;
  const p = panel(m.text ? 'Your sign' : 'Write on the sign', { style: { width: '450px' }, icon: 'sign' });
  const cv = h('canvas', { width: SIGN_W, height: SIGN_H, class: 'sign-preview',
    style: { width: '384px', height: '240px', display: 'block', margin: '2px auto 10px', boxShadow: '0 3px 14px rgba(0,0,0,.65)' } });
  const ta = h('textarea', { rows: maxLines, autofocus: true, spellcheck: false, maxlength: maxLines * (LINE_CHARS + 1),
    placeholder: 'The first line is the name; the lines under it are smaller.',
    style: { width: '100%', resize: 'none', font: '15px/1.35 Georgia, serif', textAlign: 'center' } });
  ta.value = m.text || '';
  const left = h('span', { class: 'muted' });
  const tidy = () => {
    // at most maxLines lines of at most LINE_CHARS letters (the server keeps to the same)
    const lines = ta.value.replace(/\r/g, '').split('\n');
    const fixed = lines.slice(0, maxLines).map((l) => l.slice(0, LINE_CHARS)).join('\n');
    if (fixed !== ta.value) {
      const at = Math.min(ta.selectionStart, fixed.length);
      ta.value = fixed;
      ta.selectionStart = ta.selectionEnd = at;
    }
    const n = ta.value ? ta.value.split('\n').length : 0;
    left.textContent = `${n} / ${maxLines} lines`;
    drawSignPreview(cv, ta.value, style);
  };
  const win = { kind: 'sign', el: p };
  const done = () => {
    game.link.send({ t: 'sign_write', x: m.x, y: m.y, z: m.z, text: ta.value });
    game.ui.closeAll();
  };
  ta.addEventListener('input', tidy);
  // (typing is not walking: input.js leaves keys typed into a textarea alone, and Escape there closes the window)
  ta.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); done(); }
    else if (e.key === 'Enter' && ta.value.split('\n').length >= maxLines) e.preventDefault();
  });
  p.body.appendChild(cv);
  p.body.appendChild(ta);
  p.body.appendChild(h('div', { class: 'row', style: { marginTop: '8px' } }, left,
    h('span', { class: 'muted right', style: { fontSize: '11px' } }, 'Ctrl+Enter'),
    h('button', { class: 'btn', onclick: () => game.ui.closeAll() }, icon('close'), 'Cancel'),
    h('button', { class: 'btn primary', onclick: done }, icon('seal'), 'Done')));
  tidy();
  return win;
}
