// A question or a message in Rust & Bloom's own style, in place of the browser's confirm() and alert(): a brass-bound
// card over a dimmed screen, with an icon, the words and its buttons. uiConfirm(text, opts) resolves true (the first
// button, or Enter) or false (the second, Escape, or a click beside the card); uiAlert(text, opts) resolves once it is
// read. While it is up, every key goes to it alone - Escape never also closes a window or leaves the overseer's view
// behind it, nothing walks, nothing fires.
import { h, panel } from './util.js';
import { icon } from './icons.js';

let open = 0;
export const dialogOpen = () => open > 0;

function show(text, opts, withCancel) {
  return new Promise((resolve) => {
    const ok = h('button', { class: 'btn ' + (opts.danger ? 'danger' : 'primary') }, icon(opts.okIcon || (opts.danger ? 'warn' : 'play')), opts.ok || 'OK');
    const cancel = withCancel ? h('button', { class: 'btn' }, icon('close'), opts.cancel || 'Cancel') : null;
    const card = panel(opts.title || (withCancel ? 'Are you sure?' : 'Rust & Bloom'), { icon: opts.icon || (opts.danger ? 'warn' : 'info'), noclose: true, cls: 'rb-dialog-card' });
    card.body.appendChild(h('div', { class: 'rb-dialog-text' }, text));
    card.body.appendChild(h('div', { class: 'row rb-dialog-btns' }, cancel, ok));
    const veil = h('div', { class: 'rb-dialog' }, card);
    let done = false;
    const finish = (v) => {
      if (done) return;
      done = true;
      open -= 1;
      window.removeEventListener('keydown', onKey, true);
      veil.classList.add('gone');
      setTimeout(() => veil.remove(), 180);
      resolve(v);
    };
    const onKey = (e) => {
      // (stopped here, at the window in the capture phase: the game's key actions in input.js never hear it)
      e.stopImmediatePropagation();
      if (e.key === 'Enter') { e.preventDefault(); finish(!(cancel && document.activeElement === cancel)); } else if (e.key === 'Escape') { e.preventDefault(); finish(!withCancel); }
    };
    ok.addEventListener('click', () => finish(true));
    if (cancel) cancel.addEventListener('click', () => finish(false));
    veil.addEventListener('mousedown', (e) => { if (e.target === veil) finish(!withCancel); });
    window.addEventListener('keydown', onKey, true);
    open += 1;
    document.body.appendChild(veil);
    setTimeout(() => ok.focus(), 30);
  });
}

export function uiConfirm(text, opts = {}) { return show(text, opts, true); }
export function uiAlert(text, opts = {}) { return show(text, opts, false); }
