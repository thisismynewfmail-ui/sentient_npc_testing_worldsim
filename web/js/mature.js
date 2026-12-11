// The 18+ notice on the start menu: what the game contains (violence, injury and death; captivity and restraint;
// psychological distress) - and that there is no sexual content. Shown the first time in a browser before any game
// starts (Continue, Play and Create world wait for it; Boot.startGame itself is not gated, so programmatic starts keep
// working), acknowledged once and remembered in this browser. The browser tells the server on join (game.js): with the
// gameplay setting Strong language (Settings > Gameplay), that turns on the rawer, strong-language variants of what the
// people held in a Display Stand's field and those who see them say (sentient/ai/rating.py).
import { h } from './util.js';
import { icon } from './icons.js';

export const MATURE_KEY = 'sentient_mature_ok';

// has this browser accepted the notice? (private browsing, where storage throws: no - the notice shows each time)
export function matureAck() {
  try { return localStorage.getItem(MATURE_KEY) === '1'; } catch (e) { return false; }
}

// The notice as a card over the menu (inside container, so it goes when the menu does). Showing it again while it is
// up only changes what accepting it does next (the latest wish: Continue, Play, Create world, or nothing).
export function showMatureNotice(container, onAck) {
  if (!container) return null;
  let card = container.querySelector('#mature-notice');
  if (card) { card._onAck = onAck || null; return card; }
  const strong = (t) => h('strong', {}, t);
  const ack = h('button', { id: 'mature-ack', class: 'btn primary' }, icon('play'), 'I am 18 or older - continue');
  const leave = h('button', { id: 'mature-leave', class: 'btn' }, icon('door'), 'Leave');
  const btns = h('div', { class: 'mature-btns row' }, ack, leave);
  card = h('div', { id: 'mature-notice', class: 'mature-notice' },
    h('div', { class: 'panel brass mature-card' },
      h('div', { class: 'rivet tl' }), h('div', { class: 'rivet tr' }), h('div', { class: 'rivet bl' }), h('div', { class: 'rivet br' }),
      h('div', { class: 'pbody' },
        h('div', { class: 'mature-head' }, icon('warn'), 'For adults only'),
        h('p', {}, strong('For adults (18+).'), ' Rust & Bloom is a simulation for adults. The people in it live, feel and remember, and the world contains ',
          strong('violence, injury and death'), '; ', strong('captivity and restraint'), ' - people can be chained, locked up, caught and held against their will; and ',
          strong('psychological distress'), ' - fear, grief, humiliation and trauma that the people you meet feel and carry with them. ',
          'Strong language may be used (Settings > Gameplay > Strong language). ', strong('There is no sexual content.')),
        btns)));
  card._onAck = onAck || null;
  ack.addEventListener('click', () => {
    try { localStorage.setItem(MATURE_KEY, '1'); } catch (e) { /* private browsing: accepted for now, asked again next time */ }
    const fn = card._onAck;
    card.remove();
    if (fn) { try { fn(); } catch (e) { console.error(e); } }
  });
  leave.addEventListener('click', () => {
    btns.replaceChildren(h('div', { class: 'muted' }, 'You can close this tab now.'));
  });
  // (keys typed while it is up never reach anything behind it)
  card.addEventListener('keydown', (e) => e.stopPropagation());
  container.appendChild(card);
  return card;
}
