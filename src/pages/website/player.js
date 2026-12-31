// plays an original that is converted piece by piece, by a server or here in the browser. For the browser a
// plugin gives { duration, codecs, read, goodbye }. read(at) is a promise of what comes next, null at the end
class LiveStream {
  constructor(source, failed) {
    Object.assign(this, source, { failed });
    // the pieces can come from another server than the page
    if (this.native) video.crossOrigin = 'anonymous';
    if (NATIVE_HLS || this.native) {
      video.src = this.playlist;
      return;
    }
    this.source = new MediaSource();
    this.link = URL.createObjectURL(this.source);
    this.source.onsourceopen = () => {
      this.source.onsourceopen = null;
      URL.revokeObjectURL(this.link);
      this.run().catch(() => this.stopped || failed());
    };
    video.src = this.link;
  }
  async get(address) {
    const since = performance.now();
    for (let tries = 0; ; tries++) {
      this.request = new AbortController();
      const r = await fetch(address, { signal: this.request.signal }).catch((e) => ({ error: e }));
      if (r.ok) return r.arrayBuffer();
      if (r.status === 404) return null;
      if (this.stopped || r.error?.name === 'AbortError') throw r.error || new Error();
      if (r.status === 503) this.busy = true;
      if (r.status === 503 || r.status === 500) throw new Error();
      // the host can be starting again, that takes longer than a bad connection
      const away = this.patient && (r.error || r.status > 503);
      if (away ? performance.now() - since > 180000 : tries >= 4) throw new Error();
      await new Promise((done) => setTimeout(done, away ? 2000 : 1000 * (tries + 1)));
    }
  }
  async change(action) {
    if (this.stopped) throw new Error();
    const done = new Promise((ok) => this.buffer.addEventListener('updateend', ok, { once: true }));
    action();
    await done;
  }
  end() {
    // where the loaded part around the current position ends
    const b = this.buffer.buffered,
      at = video.currentTime;
    for (let i = 0; i < b.length; i++) if (b.start(i) <= at + 0.3 && b.end(i) > at) return b.end(i);
    return at;
  }
  async run() {
    this.source.duration = this.duration;
    this.buffer = this.source.addSourceBuffer(
      `video/mp4; codecs="${this.codecs || 'avc1.64002a' + (this.audio ? ',mp4a.40.2' : '')}"`,
    );
    if (this.read) return this.follow();
    const last = this.parts.length - 1;
    const first = await this.get(this.init);
    if (!first) throw new Error();
    await this.change(() => this.buffer.appendBuffer(first));
    video.onseeking = () => this.request.abort();
    let before = -1;
    while (!this.stopped) {
      const end = this.end();
      let next = this.parts.findIndex((p) => p.end > end + 0.3);
      if (next < 0) next = last + 1;
      if (next === before && end > video.currentTime) next++;
      if (next > last || end - video.currentTime > 30) {
        if (next > last && this.source.readyState === 'open') this.source.endOfStream();
        await new Promise((done) => setTimeout(done, 500));
        continue;
      }
      let data;
      try {
        data = await this.get(this.parts[next].address);
      } catch (e) {
        if (e.name === 'AbortError' && !this.stopped) continue;
        throw e;
      }
      before = next;
      if (!data && next < last - 2) throw new Error();
      if (!data) {
        // the video can be a little shorter than the file says
        if (this.source.readyState === 'open') this.source.endOfStream();
        await new Promise((done) => setTimeout(done, 500));
        continue;
      }
      await this.add(data);
    }
  }
  async add(data) {
    // what was seen long ago makes room
    const old = video.currentTime - 30;
    if (this.buffer.buffered.length && this.buffer.buffered.start(0) < old)
      await this.change(() => this.buffer.remove(0, old));
    await this.change(() => this.buffer.appendBuffer(data));
  }
  async follow() {
    while (!this.stopped) {
      const end = this.end();
      const data = end - video.currentTime < 30 && end < this.duration - 0.1 && (await this.read(end));
      if (this.stopped) return;
      if (data) {
        await this.add(data);
        continue;
      }
      // the video can be a little shorter than the file says
      if ((data === null || end >= this.duration - 0.1) && this.source.readyState === 'open')
        this.source.endOfStream();
      await new Promise((done) => setTimeout(done, 500));
    }
  }
  stop() {
    this.stopped = true;
    this.request?.abort();
    video.onseeking = null;
    if (this.read) this.goodbye();
    else if (this.goodbye) navigator.sendBeacon?.(this.goodbye);
  }
}
const NATIVE_HLS = 'webkitShowPlaybackTargetPicker' in video || !window.MediaSource;
// where the pieces of a video are when the server converts it
async function fromHost(file) {
  const r = await ask('web/stream?' + new URLSearchParams({ id: file.source.id }));
  if (r.status === 401) signIn();
  if (!r.ok) throw new Error();
  const { url, duration, seconds, audio } = await r.json(),
    name = Math.random().toString(36).slice(2),
    viewer = '?v=' + name,
    base = new URL(url.replace(/[^/]+$/, ''), home).href;
  return {
    duration,
    audio,
    playlist: base + 'index.m3u8' + viewer + '&only=host',
    init: base + 'init.m4s' + viewer,
    parts: Array.from({ length: Math.ceil(duration / seconds) }, (_, n) => ({
      address: `${base}${n}.m4s${viewer}`,
      end: Math.min(duration, (n + 1) * seconds),
    })),
    viewer: name,
    goodbye: base + 'stop' + viewer,
  };
}
// tries the ones who may convert it, one after the other
async function convertLive(at, tried = 0) {
  const mine = now,
    who = convertersOf(now.file)[tried];
  now.live?.stop();
  now.live = null;
  now.tried = tried;
  video.removeAttribute('crossorigin');
  if (!who) return showError(mine.busy);
  stage.classList.add('loading');
  const next = () => {
    if (now !== mine || now.tried !== tried) return;
    mine.busy ||= mine.live?.busy;
    convertLive(video.currentTime || at, tried + 1);
  };
  try {
    const source = await (who === 'host' ? fromHost(mine.file) : askPlugins('stream', mine.file, who));
    if (now !== mine) return;
    // nobody else can go on with it
    source.patient = who === 'host' && !convertersOf(mine.file)[tried + 1];
    video.onloadedmetadata = () => {
      if (at) video.currentTime = at;
    };
    now.live = new LiveStream(source, next);
    video.play().catch(() => {});
  } catch {
    next();
  }
}
async function setSource(at) {
  const mine = now,
    { file, original } = now;
  now.live?.stop();
  now.live = null;
  video.removeAttribute('crossorigin');
  video.onloadedmetadata = () => {
    if (at) video.currentTime = at;
  };
  if (file.link === 'mp4') {
    const url = await sharedLink(file).catch(() => '');
    if (now !== mine) return;
    if (!url) return showError();
    video.src = url;
  } else if (
    file.link ||
    (original && convertersOf(file).length && (now.convert || file.source.other || blocked(file.source) || silent(file.source)))
  )
    return convertLive(at);
  else video.src = original ? new URL(file.source.url, home).href : fileUrl(file);
  video.play().catch(() => {});
}
async function showError(busy) {
  const mine = now;
  stage.classList.remove('loading');
  wake();
  $('ptitle').textContent = busy
    ? 'The server is already converting for others. Try again in a moment.'
    : now.file.server
      ? 'This video could not be played. The server it is on may be offline.'
      : now.original
        ? 'The original could not be played.' + (now.file.converted ? ' Switch to Converted.' : '')
        : 'This video could not be played. It may have been deleted.';
  const known = now.file.server && (await Promise.resolve(askPlugins('problem', now.file)).catch(() => ''));
  if (known && now === mine) $('ptitle').textContent = known;
}
// tells the server's log what is on, a paused video still counts
const thisPage = Math.random().toString(36).slice(2);
function report(state) {
  if (!now || now.title.external || offline) return;
  ask('web/playing', {
    method: 'POST',
    keepalive: true,
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ id: now.file.url, viewer: thisPage, stream: now.live?.viewer, state }),
  }).catch(() => {});
}
setInterval(() => {
  report('on');
  sendPlaces();
}, 20000);
addEventListener('pagehide', () => report('stop'));

// what the computer or phone says is playing, other programs read that too. Its buttons work here as well.
// Whoever plays last has it, Music and Radio take it back by themselves
function mediaKeys() {
  showPlaying(
    'video',
    now && {
      kind: now.file.season === null ? 'movie' : 'episode',
      title: now.title.title,
      season: now.file.season,
      episode: now.file.episode,
      // the one of the title can be at the server of someone else, others should not see where that is
      image: now.file.server ? now.file.poster : now.title.poster,
    },
  );
  if (!('mediaSession' in navigator)) return;
  const session = navigator.mediaSession,
    image = now?.title.poster;
  session.metadata = !now
    ? null
    : new MediaMetadata({
        title: [now.title.title, episode(now.file)].filter(Boolean).join(' · '),
        artwork: image ? [{ src: new URL(image, home).href }] : [],
      });
  const press = (id) => (now && !$(id).hidden ? () => $(id).click() : null);
  for (const [name, run] of Object.entries({
    play: now && toggle,
    pause: now && toggle,
    previoustrack: press('prev'),
    nexttrack: press('next'),
    seekto: now && ((e) => seekTo(e.seekTime)),
  }))
    try {
      session.setActionHandler(name, run);
    } catch {} // not every browser knows them all
}
function playerStop() {
  hideUpNext();
  save();
  sendPlaces();
  report('stop');
  now.live?.stop();
  party.close();
  $('menu').classList.remove('on');
  now = null;
  video.pause();
  video.removeAttribute('src');
  video.replaceChildren();
  video.load();
  mediaKeys();
  blobs.forEach(URL.revokeObjectURL);
  blobs = [];
}
async function play(title, file, original) {
  if (now) playerStop();
  now = { title, file, original };
  report('on');
  const mine = now;
  $('dlg').close();
  $('ptitle').textContent = [title.title, episode(file)].filter(Boolean).join(' · ');
  for (const [id, step] of [
    ['prev', -1],
    ['next', 1],
  ])
    $(id).hidden = (file.season === null && !file.part) || !near(step);
  if (!$('player').open) {
    $('player').showModal();
    $('toggle').focus({ focusVisible: false });
  }
  wake();
  const last = placeOf(file),
    joined = party.joined(),
    at = joined ? party.place() : last.at > 30 && last.part < FINISHED ? last.at : 0;
  $('versionrow').hidden = !file.source || !!file.server;
  if (file.source) {
    $('version').replaceChildren(
      el('option', {
        value: '',
        textContent: file.converted ? 'Converted' : 'Not Converted Yet',
        disabled: !file.converted,
      }),
      el('option', {
        value: '1',
        textContent: `Original (${about(file.source)})`,
        disabled: !playable(file),
      }),
    );
    $('version').value = original ? '1' : '';
  }
  const started = setSource(at);
  if (party.room && !joined) party.tell({ file: placeKey(file), at, playing: true, held: true });
  party.draw();
  drawSubs('Loading Subtitles…');
  const texts = await Promise.all(
    file.subs.map((s) =>
      (file.link ? fetch(s.url) : ask(s.url)).then((r) => (r.ok ? r.text() : '')).catch(() => ''),
    ),
  );
  // tracks added before the video make the browser pick some by itself
  await started;
  if (now !== mine) return;
  file.subs.forEach((s, i) => {
    if (texts[i]) addTrack(s.label, texts[i]);
  });
  // phones that need another kind of stream get the ones of other servers in the picture
  const inPicture = NATIVE_HLS && file.server && file.drawn && convertersOf(file)[now.tried] === 'host';
  const tracks = [...video.textTracks],
    labels = tracks.map((t) => t.label),
    first = inPicture ? '' : usualSub(file, labels);
  showTrack(tracks.find((t) => t.label === first) || null);
  now.ready = performance.now();
  drawSubs();
}
// the subtitles a video starts with: what this person picked before, what the owner prefers, then what the
// browser is in
function usualSub(file, labels) {
  // null = never picked, '' = off. The older 'subs' also has ones that nobody picked, so only off counts there
  const picked = store.get('subtitles') ?? (store.get('subs') === '' ? '' : null);
  if (picked === '' || labels.includes(picked)) return picked;
  const full = labels.filter((l) => !l.includes('forced'));
  const mine = [file.captions ?? status.captions ?? store.get('captions') ?? '', ...navigator.languages.map((l) => l.split('-')[0])];
  for (const code of [...mine, 'en']) {
    const label = full.find((l) => l.split(' ')[0] === code.toUpperCase());
    if (label) return label;
  }
  return full[0] || '';
}
function addTrack(label, text) {
  const vtt = /^\uFEFF?WEBVTT/.test(text) ? text : toVtt(text);
  const url = URL.createObjectURL(new Blob([vtt], { type: 'text/vtt' }));
  blobs.push(url);
  const track = el('track', {
    kind: 'subtitles',
    label,
    srclang: label.split(' ')[0].toLowerCase().slice(0, 3),
    src: url,
  });
  video.append(track);
  track.track.mode = 'disabled';
  track.track.oncuechange = placeCues;
  return track.track;
}
let shownTrack = null;
function showTrack(track) {
  shownTrack = track;
  for (const t of video.textTracks) t.mode = t === track ? 'showing' : 'disabled';
}
function pickTrack(track) {
  showTrack(track);
  // ones from a file of their own are not there next time
  if (!track || now.file.subs.some((s) => s.label === track.label)) store.set('subtitles', track?.label || '');
}
const names = new Intl.DisplayNames(['en'], { type: 'language' });
const pretty = (l) =>
  l.replace(/^[A-Z]{2,3}(?= |$)/, (c) => {
    try {
      return c === 'UND' || c === 'SUB' ? 'Subtitles' : names.of(c.toLowerCase());
    } catch {
      return c;
    }
  });
function drawSubs(message) {
  const tracks = [...video.textTracks];
  $('subs').replaceChildren(
    el('option', {
      value: 'off',
      textContent:
        message ||
        (tracks.length
          ? 'Subtitles Off'
          : now.file.burned && !now.original
            ? 'In the Picture'
            : 'No Subtitles'),
    }),
    ...tracks.map((t, i) => el('option', { value: String(i), textContent: pretty(t.label) })),
    el('option', { value: 'file', textContent: 'Load from File…' }),
  );
  const on = tracks.findIndex((t) => t.mode === 'showing');
  $('subs').value = on < 0 ? 'off' : String(on);
  $('ccbtn').classList.toggle('lit', on >= 0);
}
$('subs').onchange = () => {
  const v = $('subs').value;
  if (v === 'file') {
    drawSubs();
    $('subfile').click();
    return;
  }
  pickTrack(v === 'off' ? null : video.textTracks[v]);
};
$('subfile').onchange = async () => {
  const f = $('subfile').files[0];
  $('subfile').value = '';
  if (!f || !now) return;
  const mine = now,
    raw = await f.arrayBuffer();
  if (now !== mine) return;
  let text;
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(raw);
  } catch {
    text = new TextDecoder('windows-1252').decode(raw);
  }
  showTrack(addTrack(f.name, text));
  drawSubs();
};
const setSize = (v) => {
  $('subsize').value = v;
  video.style.setProperty('--cue', v + '%');
};
setSize(store.get('subsize') || '100');
$('subsize').onchange = () => {
  store.set('subsize', $('subsize').value);
  setSize($('subsize').value);
};
function save() {
  if (now && video.duration) setPlace(now.file, video.currentTime, video.duration);
}
let lastSave = 0;
video.ontimeupdate = () => {
  if (Date.now() - lastSave > 5000) {
    lastSave = Date.now();
    save();
  }
  drawSkip();
};
function drawSkip() {
  const [start, end] = now?.file.intro || [0, 0],
    at = video.currentTime;
  $('skipintro').hidden = party.led || !(end && at >= start && at < end - 1);
}
function skipIntro() {
  if ($('skipintro').hidden) return;
  seekTo(now.file.intro[1]);
  $('skipintro').hidden = true;
  wake();
}
$('skipintro').onclick = skipIntro;
video.onpause = () => {
  save();
  sendPlaces();
};
addEventListener('pagehide', video.onpause);
video.textTracks.onchange = () => {
  const showing = [...video.textTracks].filter((t) => t.mode === 'showing'),
    on = showing[0];
  // chrome likes to turn on extra ones by itself
  if (showing.length > 1) return showTrack(shownTrack);
  if (!now?.ready) return;
  // the browser has a menu of its own, but it also turns some on by itself when a video starts
  if ((on || null) !== shownTrack) {
    if (performance.now() - now.ready < 1500) return showTrack(shownTrack);
    pickTrack(on || null);
  }
  drawSubs();
};
video.onended = () => {
  save();
  const n = now && $('autoplay').checked && (now.file.season !== null || now.file.part) && near(1);
  if (!n || party.led) return;
  // a watch party goes on together
  if (party.room) return location.replace('#' + nearAddress(n));
  let left = 8;
  const count = () => {
    $('upnextin').textContent = `Up Next in ${left}`;
    if (left-- <= 0) playNear(1);
  };
  $('upnexttitle').textContent = [now.title.title, episode(n)].filter(Boolean).join(' · ');
  $('upnext').hidden = false;
  $('upnextgo').focus({ focusVisible: false });
  count();
  upNextTimer = setInterval(count, 1000);
};
let upNextTimer;
function hideUpNext() {
  clearInterval(upNextTimer);
  $('upnext').hidden = true;
}
$('upnextgo').onclick = () => playNear(1);
$('upnextstop').onclick = () => {
  hideUpNext();
  $('toggle').focus({ focusVisible: false });
};
// also when someone goes back in this one
for (const name of ['play', 'seeking', 'emptied']) video.addEventListener(name, hideUpNext);
$('autoplay').checked = store.get('autoplay') !== 'no';
$('autoplay').onchange = () => {
  store.set('autoplay', $('autoplay').checked ? 'yes' : 'no');
  if (!$('autoplay').checked) hideUpNext();
};
let retries = 0,
  lostAt = 0;
video.onplaying = () => {
  retries = 0;
};
video.onerror = () => {
  if (!now) return;
  // after a lost connection the browser can also say that it can't play it
  const lost = video.error?.code === MediaError.MEDIA_ERR_NETWORK || retries > 0;
  if (lost && retries < 8) {
    const mine = now,
      at = retries ? video.currentTime || lostAt : video.currentTime;
    lostAt = at;
    retries++;
    setTimeout(() => {
      if (now !== mine) return;
      setSource(at);
    }, 1500 * retries);
    return;
  }
  if (now.live) return convertLive(video.currentTime, now.tried + 1);
  if (now.original && !now.file.link && convertersOf(now.file).length) {
    now.convert = true;
    setSource(video.currentTime);
    return;
  }
  showError();
};
function playNear(step) {
  const file = near(step);
  hideUpNext();
  if (file && party.led) return party.tell({ file: placeKey(file) });
  if (file) location.replace('#' + nearAddress(file));
}
$('prev').onclick = () => playNear(-1);
$('next').onclick = () => playNear(1);
$('version').onchange = () => {
  save();
  location.replace('#' + address(now.file, $('version').value));
};
$('back').onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen();
  leavePlayer();
};
$('player').oncancel = (e) => {
  e.preventDefault();
  leavePlayer();
};

const stage = $('stage'),
  use = (button, name) =>
    $(button)
      .querySelector('use')
      .setAttribute('href', '#' + name);
const clock = (s) => {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600),
    m = Math.floor(s / 60) % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s % 60).padStart(2, '0');
};
let idleTimer,
  seeking = false,
  touched = 0;

const canLift = CSS.supports('selector(::-webkit-media-text-track-container)');
function placeCues() {
  const up = !stage.classList.contains('idle');
  // black bar below the picture
  const scale = Math.min(video.clientWidth / video.videoWidth, video.clientHeight / video.videoHeight) || 0;
  const below = scale ? (video.clientHeight - video.videoHeight * scale) / 2 : 0;
  const controls = up ? stage.querySelector('.controls').parentElement.clientHeight - 50 : 0;
  video.style.setProperty('--lift', -Math.max(below, controls, 0) + 'px');
  if (canLift) return;
  for (const t of video.textTracks)
    if (t.mode === 'showing') for (const c of t.activeCues || []) c.line = up ? -4 : -2;
}
addEventListener('resize', placeCues);
video.addEventListener('loadedmetadata', placeCues);
function wake() {
  stage.classList.remove('idle');
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (video.paused || stage.querySelector('.panel.on') || seeking) return;
    stage.classList.add('idle');
    placeCues();
  }, 2600);
  placeCues();
}
function flash(content) {
  const f = $('flash');
  f.replaceChildren(content.endsWith?.('s') ? el('b', { textContent: content }) : icon(content, true));
  f.classList.remove('on');
  void f.offsetWidth;
  f.classList.add('on');
}
function icon(name, solid) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'),
    u = document.createElementNS(s.namespaceURI, 'use');
  s.setAttribute('class', 'i' + (solid ? ' solid' : ''));
  u.setAttribute('href', '#' + name);
  s.append(u);
  return s;
}
function toggle() {
  const start = video.paused;
  if (party.led && !(start && party.room.playing)) return party.tell({ playing: start });
  flash(start ? 'play' : 'pause');
  // when the others are playing already, starting only catches up with them
  if (party.room && !(start && party.room.playing)) party.tell({ playing: start });
  start ? video.play().catch(() => {}) : video.pause();
  wake();
}
function seekTo(at) {
  if (party.led) return party.tell({ at });
  video.currentTime = at;
  if (party.room) party.tell({ at });
}
function jump(by) {
  if (!video.duration) return;
  if (party.led) return party.tell({ at: video.currentTime });
  seekTo(Math.min(video.duration - 1, Math.max(0, video.currentTime + by)));
  flash((by > 0 ? '+' : '') + by + 's');
  wake();
}
function drawTime() {
  const all = video.duration || 0,
    at = seeking ? Number($('bar').value) * all : video.currentTime;
  if (!seeking) $('bar').value = all ? at / all : 0;
  $('bar').style.setProperty('--p', all ? (at / all) * 100 + '%' : '0%');
  $('bar').setAttribute('aria-valuetext', clock(at));
  let loaded = 0;
  for (let i = 0; i < video.buffered.length; i++)
    if (video.buffered.start(i) <= video.currentTime + 1) loaded = Math.max(loaded, video.buffered.end(i));
  $('bar').style.setProperty('--b', all ? (loaded / all) * 100 + '%' : '0%');
  $('time').textContent = `${clock(at)} / ${clock(all)}`;
}
function drawVolume() {
  const v = video.muted ? 0 : video.volume;
  $('volume').value = v;
  $('volume').style.setProperty('--p', v * 100 + '%');
  use('muted', v ? 'sound' : 'mute');
}
function toggleSettings() {
  party.close();
  $('menu').classList.toggle('on');
  wake();
}
function toggleSubs() {
  const tracks = [...video.textTracks],
    on = tracks.find((t) => t.mode === 'showing');
  if (!tracks.length) return toggleSettings(); // a file can be added there
  if (on) stage.lastTrack = on.label;
  pickTrack(on ? null : tracks.find((t) => t.label === stage.lastTrack) || tracks[0]);
  placeCues();
  wake();
}
async function fullscreen() {
  if (document.fullscreenElement) return document.exitFullscreen();
  if (stage.requestFullscreen) return stage.requestFullscreen().catch(() => {});
  video.webkitEnterFullscreen?.(); // iphone
}

$('toggle').onclick = toggle;
$('minus').onclick = () => jump(-10);
$('plus').onclick = () => jump(10);
$('ccbtn').onclick = toggleSubs;
$('fullscreen').onclick = fullscreen;
$('settings').onclick = toggleSettings;
$('pip').hidden = !document.pictureInPictureEnabled;
$('pip').onclick = () =>
  (document.pictureInPictureElement
    ? document.exitPictureInPicture()
    : video.requestPictureInPicture()
  ).catch(() => {});
$('muted').onclick = () => {
  video.muted = !video.muted;
  if (!video.muted && !video.volume) video.volume = 0.5;
};
$('volume').oninput = () => {
  video.muted = false;
  video.volume = Number($('volume').value);
};
$('speed').onchange = () => {
  video.defaultPlaybackRate = video.playbackRate = Number($('speed').value);
};
$('bar').oninput = () => {
  seeking = true;
  drawTime();
  wake();
};
$('bar').onchange = () => {
  if (video.duration) seekTo(Math.min(video.duration - 0.5, Number($('bar').value) * video.duration));
  seeking = false;
};
$('bar').onpointermove = (e) => {
  const r = $('bar').getBoundingClientRect(),
    part = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  $('tip').style.left = part * 100 + '%';
  $('tip').textContent = clock(part * (video.duration || 0));
};

video.onvolumechange = () => {
  drawVolume();
  store.set('volume', video.muted ? 0 : video.volume);
};
const savedVolume = store.get('volume');
if (savedVolume !== null) video.volume = Math.min(1, Math.max(0, Number(savedVolume) || 0));
drawVolume();
for (const name of ['timeupdate', 'progress', 'durationchange', 'seeking', 'emptied'])
  video.addEventListener(name, drawTime);
for (const name of ['play', 'pause'])
  video.addEventListener(name, () => {
    use('toggle', video.paused ? 'play' : 'pause');
    wake();
  });
for (const name of ['waiting', 'loadstart', 'seeking'])
  video.addEventListener(name, () => stage.classList.add('loading'));
for (const name of ['playing', 'canplay', 'seeked', 'error', 'emptied'])
  video.addEventListener(name, () => stage.classList.remove('loading'));
video.addEventListener('error', wake);
video.addEventListener('play', () => now && mediaKeys());

stage.addEventListener('pointermove', (e) => {
  if (e.pointerType === 'mouse') wake();
});
video.onclick = (e) => {
  const panel = stage.querySelector('.panel.on');
  if (panel) {
    panel.classList.remove('on');
    return wake();
  }
  if (e.pointerType !== 'touch') return toggle();
  // touch
  const side = e.offsetX / video.clientWidth,
    twice = Date.now() - touched < 300;
  touched = Date.now();
  if (twice && (side < 0.35 || side > 0.65)) return jump(side < 0.35 ? -10 : 10);
  if (stage.classList.contains('idle')) wake();
  else if (!video.paused) stage.classList.add('idle');
};
video.ondblclick = (e) => {
  if (matchMedia('(pointer:fine)').matches) fullscreen();
};
$('player').onkeydown = (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.target.tagName === 'SELECT') return;
  // the button or switch that has the focus takes these itself
  if (e.target.matches('button, [type=checkbox]') && (e.key === ' ' || e.key === 'Enter')) return wake();
  const keys = {
    ' ': toggle,
    k: toggle,
    ArrowLeft: () => jump(-10),
    ArrowRight: () => jump(10),
    f: fullscreen,
    c: toggleSubs,
    m: () => $('muted').click(),
    s: skipIntro,
    n: () => {
      if (!$('next').hidden) $('next').click();
    },
    ArrowUp: () => {
      video.muted = false;
      video.volume = Math.min(1, video.volume + 0.1);
      wake();
    },
    ArrowDown: () => {
      video.volume = Math.max(0, video.volume - 0.1);
      wake();
    },
  };
  const action = keys[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (action) {
    e.preventDefault();
    action();
  }
};
