// our own right-click menu. Text fields and selected text keep the browser's, for copy and paste.
const menuBox = el('div', { className: 'menu', popover: 'auto' });
menuBox.setAttribute('role', 'menu');

// a place in the page can say what its menu has: node.menu = () => [[label, action, when], ...]
function openMenu(items, x, y) {
  items = items.filter(([, , when = true]) => when);
  while (items.length && !items[0][0]) items.shift();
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
  menuBox.showPopover();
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
addEventListener('scroll', () => menuBox.matches(':popover-open') && menuBox.hidePopover(), {
  passive: true,
});
document.addEventListener('contextmenu', (e) => {
  if (e.shiftKey || e.target.closest('input, textarea, select, .code') || String(getSelection())) return;
  e.preventDefault();
  if (menuBox.contains(e.target)) return;
  let place = e.target;
  while (place && !place.menu) place = place.parentElement;
  // the menu key of a keyboard has no position
  const box = e.target.getBoundingClientRect();
  openMenu((place?.menu || pageMenu)(), e.clientX || box.left + 20, e.clientY || box.top + 20);
});

const shown = (tab) => !$('tabs').querySelector(`[data-f=${tab}]`).hidden;
const pageMenu = () => [
  ['Refresh', () => $('refresh').click()],
  ['Search', () => $('q').focus(), !$('dlg').open],
  [''],
  ...musicMenu(),
  ['Request a Movie or Series', () => $('wish').click()],
  ['Invite a Friend', () => $('invite').click()],
  ['IPTV Details', () => $('iptv').click()],
  ['My Jellyfin', openJellyfins, shown('jellyfin')],
  ['Admin', () => $('admin').click(), !$('admin').hidden],
  [''],
  ['Sign Out', () => $('signout').requestSubmit()],
];
const musicMenu = () => [
  [audio.paused ? 'Play Music' : 'Pause Music', toggleMusic, !!playingSong()],
  ['Next Song', () => nextSong(), !!playingSong()],
  ['', null, !!playingSong()],
];

async function vrchatLink(f) {
  if (f.converted) return fileUrl(f);
  if (f.server) return jellyfinLink(f);
  const r = await ask('web/link/stream?' + new URLSearchParams({ id: f.source.id }));
  if (!r.ok) throw new Error('Could not copy the link');
  return new URL((await r.json()).url, home).href;
}
const copyVrchat = async (f) => {
  await copy(await vrchatLink(f));
  toast('VRChat link copied');
};
function titleMenu(key) {
  const t = everything().find((n) => n.key === key);
  if (!t) return pageMenu();
  const plays = (f) => f.converted || playable(f);
  // where you left off, or the first one
  const f = t.files.find((f) => plays(f) && progress(f) < 0.95) || t.files.find(plays) || t.files[0];
  const which = t.kind === 'tv' && f ? ' ' + episode(f) : '';
  const waiting = t.files.filter((f) => !f.server && !f.converted && !f.download && !active(jobOf(f)));
  const busy = t.files.filter((f) => active(jobOf(f)));
  const linked = f.converted || f.server || (f.source && status.transcode);
  return [
    [(progress(f) > 0.01 ? 'Continue' : 'Watch') + which, () => watch(f), plays(f)],
    ['Copy VRChat Link' + (which && ` for${which}`), () => copyVrchat(f), !!linked],
    ['Details', () => open(t)],
    ['', null, status.canConvert && waiting.length + busy.length > 0],
    [
      waiting.length > 1 ? `Convert ${waiting.length} Episodes` : 'Convert',
      () => send('convert', waiting),
      status.canConvert && waiting.length > 0,
    ],
    ['Cancel Converting', () => send('cancel', busy), status.canConvert && busy.length > 0],
    [''],
    ['Refresh', () => $('refresh').click()],
  ];
}
$('stage').menu = () => [
  [video.paused ? 'Play' : 'Pause', toggle],
  [video.muted ? 'Sound On' : 'Mute', () => $('muted').click()],
  ['Subtitles On or Off', toggleSubs, video.textTracks.length > 0],
  ['Previous Episode', () => $('prev').click(), !$('prev').hidden],
  ['Next Episode', () => $('next').click(), !$('next').hidden],
  ['Skip Intro', skipIntro, !$('skipintro').hidden],
  ['Watch Together', () => $('partybtn').click(), !$('partybtn').hidden],
  [''],
  [document.fullscreenElement ? 'Leave Full Screen' : 'Full Screen', fullscreen],
  ['Picture in Picture', () => $('pip').click(), !$('pip').hidden],
  ['Copy VRChat Link', () => copyVrchat(now.file), !!now && !now.title.external],
  [''],
  ['Back', () => $('back').click()],
];
$('tunes').menu = () => [
  ...musicMenu(),
  ['Previous Song', previousSong],
  ['Copy Song Link', () => $('tunes-link').click()],
  ['Playing Next', () => $('tunes-list').click()],
  [''],
  ['Stop and Close', stopMusic],
];
