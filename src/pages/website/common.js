// small helpers and what the other files share
// where the server is, this page can be hosted somewhere else
const hosted = !!document.body.dataset.home,
  home = document.body.dataset.home || location.origin + '/',
  // the tabs the hosted website can fill by itself
  ownTabs = document.body.dataset.tabs.split(' '),
  isAdmin = document.body.dataset.admin === 'yes';
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
let offline = false,
  checking = null;
// whether the host answers at all, everyone who wonders waits for the same answer
const answers = () =>
  (checking ??= fetch(new URL('web/status', home), { credentials: 'include', cache: 'no-store' })
    .then((r) => r.status < 502)
    .catch(() => false)
    .finally(() => (checking = null)));
async function ask(path, options) {
  let r;
  try {
    const send = () => fetch(new URL(path, home), { credentials: 'include', ...options });
    r = await send();
    if (r.status === 401 && hosted && (await connected())) r = await send();
    // unread answers fill up what a browser keeps for these, and then it refuses all that follow
    if (options?.keepalive) r.clone().arrayBuffer().catch(() => {});
    return r;
  } finally {
    // the tunnel answers by itself when the pc is off
    const failed = !r || r.status >= 502;
    // one request that fails, or that an ad blocker stops, does not mean that the host is off
    const down = failed && (offline || !(await answers()));
    if (down !== offline) {
      offline = down;
      showTabs();
      draw();
      tellPlugins('connection', down);
    }
  }
}
// what is on, in the page itself, for browser extensions like PreMiD. docs/plugins.md says what is in it.
// player is the id of the <video> or <audio>, that knows the place and whether it is paused
let playingIn = '';
const pictures = new Map();
// PreMiD only looks at the address, and that is another one for every server. So all have ?awoovie in it,
// unless it is turned off in the settings
const MARK = document.body.dataset.premid === 'yes' ? '?awoovie' : '';
function markAddress() {
  if (location.search !== MARK) history.replaceState(history.state, '', location.pathname + MARK + location.hash);
}
markAddress();
function showPlaying(player, about) {
  if (about) markAddress(); // something may have changed it
  if (!about && playingIn !== player) return; // something else plays by now
  playingIn = about ? player : '';
  const { dataset } = document.documentElement;
  if (!about) return delete dataset.playing;
  const { id, image: shown, ...rest } = about,
    // others get to see this, so not the address of someone's server. The link goes through this one
    theirs = jelly.servers.some((s) => s.pictures && shown?.startsWith(s.pictures + '/')),
    image = theirs ? id && 'cover/' + id : shown,
    show = (image) => (dataset.playing = JSON.stringify({ player, ...rest, image }));
  if (!image || /^https?:/.test(image)) return show(image || '');
  // our own pictures need a sign-in, but there are links for just one of them
  const name = image.replace('web/jellyfin/', '').replace(/^cover\/.*/, 'cover/' + id);
  const mine = show(pictures.get(name) || '');
  if (pictures.has(name)) return;
  ask('web/picture?of=' + encodeURIComponent(name))
    .then((r) => r.json())
    .then(({ url }) => {
      if (!url) return;
      pictures.set(name, url);
      if (dataset.playing === mine) show(url);
    })
    .catch(() => {});
}
const signIn = () => (location = hosted ? 'logout.php' : home + 'login');
let titles = [],
  filter = 'all';
function toast(text) {
  const t = $('toast');
  t.textContent = text;
  if (t.matches(':popover-open')) t.hidePopover();
  t.showPopover();
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.hidePopover(), 2800);
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const t = el('textarea', { value: text });
    // only what is in the open window can be selected
    ([...document.querySelectorAll('dialog[open]')].pop() || document.body).append(t);
    t.select();
    document.execCommand('copy');
    t.remove();
  }
}
// converted files have a link with a key, it plays without signing in
const fileUrl = (f) => new URL(f.play || f.url, home).href;
function copyButton(label, url, primary, plain) {
  const b = el('button', { textContent: label, className: primary ? 'primary' : '' });
  b.onclick = async () => {
    await copy(plain ? url : new URL(url, home).href);
    b.textContent = 'Copied!';
    setTimeout(() => (b.textContent = label), 1500);
  };
  return b;
}
function copyOriginal(f) {
  const label = 'Copy Original Link',
    b = el('button', {
      textContent: label,
      title: 'For VLC, mpv and other players. Works for 7 days without signing in.',
    });
  b.onclick = async () => {
    const r = await ask('web/link?' + new URLSearchParams({ url: '/' + f.source.url }));
    if (r.status === 401) {
      signIn();
      return;
    }
    if (r.ok) await copy(new URL((await r.json()).url, home).href);
    b.textContent = r.ok ? 'Copied!' : 'Failed';
    setTimeout(() => (b.textContent = label), 1500);
  };
  return b;
}
const store = {
  get(k) {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set(k, v) {
    try {
      localStorage.setItem(k, v);
    } catch {}
  },
};
function lasts(seconds) {
  const minutes = Math.round((seconds || 0) / 60);
  if (!seconds) return '';
  if (minutes < 60) return `${Math.max(1, minutes)} min`;
  return `${Math.floor(minutes / 60)} h` + (minutes % 60 ? ` ${minutes % 60} min` : '');
}
const episode = (f) =>
  f.season === null
    ? ''
    : `S${String(f.season).padStart(2, '0')}${f.episode === null ? '' : 'E' + String(f.episode).padStart(2, '0')}`;

const video = $('video');
let now = null,
  blobs = [];
const toVtt = (srt) =>
  'WEBVTT\n\n' +
  srt
    .replace(/\r\n?/g, '\n')
    .replace(/^(.*-->.*)$/gm, (l) =>
      l.replace(
        /(\d{1,2}):(\d\d):(\d\d)[,.](\d{1,3})/g,
        (_, h, m, s, ms) => `${h.padStart(2, '0')}:${m}:${s}.${ms.padEnd(3, '0')}`,
      ),
    );
const watch = (f, original) => go(address(f, original));
// remember that we came from inside the page, so going back can use the browser history
let cameFromHere = false;
function go(hash) {
  cameFromHere = true;
  location.hash = hash;
}
function leavePlayer() {
  if (cameFromHere) history.back();
  else location.hash = '';
  cameFromHere = false;
}
// the details window gets its own history entry, so the back button of a phone closes it
function showSheet() {
  if ($('dlg').open) return;
  $('dlg').showModal();
  if (!history.state?.sheet) history.pushState({ sheet: true }, '');
}
function closeSheet() {
  if (history.state?.sheet) history.back();
  else $('dlg').close();
}
if (history.state?.sheet) history.replaceState(null, '');
addEventListener('popstate', () => {
  if (!history.state?.sheet) $('dlg').close();
});
const address = (f, original) =>
  f.hash ||
  (f.server && 'jellyfin/' + f.url) ||
  ((original || !f.converted) && playable(f) ? 'original/' + f.url : 'watch/' + f.url);
const can = (type) => !!video.canPlayType(type);
function blocked(s) {
  if (!['.mkv', '.mp4', '.m4v', '.mov', '.webm'].includes(s.type)) return true;
  if (s.video === 'hevc')
    return !can(`video/mp4; codecs="${s.tenbit ? 'hvc1.2.4.L153.B0' : 'hvc1.1.6.L120.90'}"`);
  if (s.video === 'h264') return s.tenbit;
  return !['vp8', 'vp9', 'av1'].includes(s.video);
}
const playable = (f) =>
  f.link
    ? f.link === 'mp4' || convertersOf(f).length > 0
    : !!f.source && (convertersOf(f).length > 0 || !blocked(f.source));
function silent(s) {
  const codec = { ac3: 'ac-3', eac3: 'ec-3' }[s.audio];
  if (codec) return !can(`audio/mp4; codecs="${codec}"`);
  return !!s.audio && !['aac', 'mp3', 'opus', 'vorbis', 'flac'].includes(s.audio);
}
// other means that another audio track than the first one is wanted, players only take that one by themselves
const about = (s) =>
  s.label +
  (!blocked(s) && !silent(s) && !(s.other && convertersOf({ source: s }).length)
    ? ''
    : convertersOf({ source: s }).length
      ? ', Converted While Playing'
      : blocked(s)
        ? ', Not Supported by This Browser'
        : ', No Sound in This Browser');
function near(step) {
  const files = now.title.files.filter(
    (f) =>
      (f.season !== null || f.part) && (f === now.file || f.converted || (playable(f) && !f.download)),
  );
  // the same episode can be here twice
  const same = (a, b) => a.episode !== null && a.season === b.season && a.episode === b.episode;
  let at = files.indexOf(now.file) + step;
  while (files[at] && same(files[at], now.file)) at += step;
  const found = files[at];
  return found && (files.find((f) => f.converted && same(f, found)) || found);
}
// the original only when it was chosen, not when there was nothing else
const nearAddress = (f) => address(f, now.original && now.file.converted);
