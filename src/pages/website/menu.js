// our own right-click menu. Text fields and selected text keep the browser's, for copy and paste.
const menuBox = el('div', { className: 'menu', popover: 'auto' });
menuBox.setAttribute('role', 'menu');

// a place in the page can say what its menu has: node.menu = () => [[label, action, when], ...]
function openMenu(items, x, y) {
  items = items.filter(([, , when = true]) => when);
  // no lines next to each other or at the ends, plugins may have nothing to add
  items = items.filter(([label], i) => label || (i && items[i - 1][0]));
  if (items.length && !items.at(-1)[0]) items.pop();
  if (!items.length) return;
  menuBox.replaceChildren(
    ...items.map(([label, run]) => {
      if (!label) return el('hr');
      const b = el('button', { textContent: label });
      b.setAttribute('role', 'menuitem');
      b.onclick = async () => {
        menuBox.hidePopover();
        try {
          await run();
        } catch (e) {
          toast(e.message || 'That did not work. Try again.');
        }
      };
      return b;
    }),
  );
  // everything outside an open window or the full screen player can't be clicked
  (
    document.fullscreenElement ||
    [...document.querySelectorAll('dialog[open]')].at(-1) ||
    document.body
  ).append(menuBox);
  if (!menuBox.matches(':popover-open')) menuBox.showPopover();
  const { width, height } = menuBox.getBoundingClientRect();
  menuBox.style.left = Math.max(8, Math.min(x, innerWidth - width - 8)) + 'px';
  menuBox.style.top = Math.max(8, Math.min(y, innerHeight - height - 8)) + 'px';
  menuBox.querySelector('button').focus({ focusVisible: false });
}
menuBox.onkeydown = (e) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  e.stopPropagation(); // the player listens to the same keys
  if (!step) return;
  e.preventDefault();
  const all = [...menuBox.querySelectorAll('button')];
  all.at((all.indexOf(document.activeElement) + step) % all.length).focus();
};
for (const name of ['scroll', 'resize'])
  addEventListener(name, () => menuBox.isConnected && menuBox.hidePopover(), { passive: true });
const TYPING = 'input, textarea, select, .code';
function placeAt(node) {
  while (node && !node.menu) node = node.parentElement;
  return node;
}
document.addEventListener('contextmenu', (e) => {
  if (e.shiftKey || e.target.closest(TYPING) || String(getSelection())) return;
  e.preventDefault();
  if (menuBox.contains(e.target) || held.timer) return;
  const place = placeAt(e.target);
  // the menu key of a keyboard has no position
  const box = e.target.getBoundingClientRect();
  openMenu((place?.menu || pageMenu)(), e.clientX || box.left + 20, e.clientY || box.top + 20);
});

// holding a finger on something. iPhones have no contextmenu for that, on Android it can come a bit later
const held = { timer: 0, x: 0, y: 0, open: false, shut: false };
const letGo = () => {
  clearTimeout(held.timer);
  held.timer = 0;
};
document.addEventListener(
  'touchstart',
  (e) => {
    letGo();
    const [touch] = e.touches,
      place = placeAt(e.target);
    // a tap next to the menu only closes it
    held.shut = held.open && !menuBox.contains(e.target);
    if (held.shut) return menuBox.hidePopover();
    if (e.touches.length > 1 || !place || e.target.closest(TYPING)) return;
    Object.assign(held, { x: touch.clientX, y: touch.clientY });
    held.timer = setTimeout(() => {
      // an auto one closes when the finger goes up, because that began outside of it
      menuBox.popover = 'manual';
      openMenu(place.menu(), held.x, held.y);
      held.open = menuBox.matches(':popover-open');
      if (held.open) navigator.vibrate?.(10);
    }, 500);
  },
  { passive: true },
);
document.addEventListener(
  'touchmove',
  ({ touches: [touch] }) => Math.hypot(touch.clientX - held.x, touch.clientY - held.y) > 10 && letGo(),
  { passive: true },
);
document.addEventListener('touchcancel', letGo);
document.addEventListener('touchend', (e) => {
  letGo();
  // without this it would also open what is under the finger
  if (held.shut || (held.open && !menuBox.contains(e.target))) e.preventDefault();
});
menuBox.addEventListener('toggle', (e) => {
  if (e.newState !== 'closed' || !held.open) return;
  held.open = false;
  menuBox.popover = 'auto';
});

const pageMenu = () => [
  ['Refresh', () => $('refresh').click()],
  ['Search', () => $('q').focus(), !$('dlg').open],
  [''],
  ...tellPlugins('menu').flat(),
  ['Admin', () => $('admin').click(), !$('admin').hidden],
  [''],
  ['Sign Out', () => $('signout').requestSubmit()],
];
function titleMenu(key) {
  const t = everything().find((n) => n.key === key);
  if (!t) return pageMenu();
  if (t.closed)
    return [
      ['Watch', () => watchClosed(t)],
      ['Details', () => open(t)],
      [''],
      ['Refresh', () => $('refresh').click()],
    ];
  const plays = (f) => f.converted || playable(f);
  // where you left off, or the first one
  const f = t.files.find((f) => plays(f) && progress(f) < 0.95) || t.files.find(plays) || t.files[0];
  if (!f) return [['Details', () => open(t)]];
  const which = t.kind === 'tv' ? ' ' + episode(f) : '';
  return [
    [(progress(f) > 0.01 ? 'Continue' : 'Watch') + which, () => watch(f), plays(f)],
    ['Details', () => open(t)],
    [''],
    ...tellPlugins('titleMenu', t, f, which).flat(),
    [''],
    ['Refresh', () => $('refresh').click()],
  ];
}
// its files are not here before someone wants them
async function watchClosed(t) {
  toast('Loading…');
  await askPlugins('files', t);
  const plays = t.files.filter(playable);
  if (!plays.length) return open(t);
  watch(plays.find((f) => progress(f) < 0.95) || plays[0]);
}
$('stage').menu = () => [
  [video.paused ? 'Play' : 'Pause', toggle],
  [video.muted ? 'Sound On' : 'Mute', () => $('muted').click()],
  ['Subtitles On or Off', toggleSubs, video.textTracks.length > 0],
  ['Previous Episode', () => $('prev').click(), !$('prev').hidden],
  ['Next Episode', () => $('next').click(), !$('next').hidden],
  ['Skip Intro', skipIntro, !$('skipintro').hidden],
  ...tellPlugins('playerMenu').flat(),
  [''],
  [document.fullscreenElement ? 'Leave Full Screen' : 'Full Screen', fullscreen],
  ['Picture in Picture', () => $('pip').click(), !$('pip').hidden],
  [''],
  ['Back', () => $('back').click()],
];
