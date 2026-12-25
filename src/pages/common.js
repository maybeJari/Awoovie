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
let offline = false;
async function ask(path, options) {
  let down = true;
  try {
    const send = () => fetch(new URL(path, home), { credentials: 'include', ...options });
    let r = await send();
    if (r.status === 401 && hosted && (await connected())) r = await send();
    // the tunnel answers by itself when the pc is off
    down = r.status >= 502 && ['library.json', 'web/status'].includes(path);
    return r;
  } finally {
    if (down !== offline) {
      offline = down;
      draw();
      if (down ? hosted && showsJellyfin() : jelly.offline) loadJellyfin().catch(() => {});
    }
  }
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
    $('dlg').append(t);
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
const NO_CONVERTING = 'Link copied. Paste it into an AVPro player in VRChat, no need to convert first.';
function copyStream(f) {
  const label = 'Copy VRChat Link',
    b = el('button', {
      textContent: label,
      title: 'Plays in VRChat (AVPro players) and TV apps without converting first. Works for 7 days.',
    });
  b.onclick = async () => {
    const r = await ask('web/link/stream?' + new URLSearchParams({ id: f.source.id }));
    if (r.status === 401) {
      signIn();
      return;
    }
    if (r.ok) {
      await copy(new URL((await r.json()).url, home).href);
      toast(NO_CONVERTING);
    }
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
const about = (s) =>
  s.label +
  (!blocked(s) && !silent(s)
    ? ''
    : status.transcode
      ? ', Converted While Playing'
      : blocked(s)
        ? ', Not Supported by This Browser'
        : ', No Sound in This Browser');
function near(step) {
  const files = now.title.files.filter(
    (f) => (f.season !== null || f.part) && (f.converted || f === now.file || (now.original && playable(f))),
  );
  return files[files.indexOf(now.file) + step];
}
