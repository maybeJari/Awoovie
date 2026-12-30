// the Radio tab, and a player at the bottom that keeps playing while you look around
const radio = { items: [], mine: [], next: null, asked: null, run: 0, busy: false, message: '', dry: 0 };
Object.assign(radio, { on: null, paused: false, tries: 0, since: 0, timer: 0 });
const GENRES = {
  pop: 'Pop',
  rock: 'Rock',
  metal: 'Metal',
  'hip hop': 'Hip Hop',
  dance: 'Dance',
  electronic: 'Electronic',
  chillout: 'Chillout',
  jazz: 'Jazz',
  classical: 'Classical',
  country: 'Country',
  reggae: 'Reggae',
  oldies: 'Oldies',
  '80s': '80s',
  '90s': '90s',
  anime: 'Anime',
  christmas: 'Christmas',
  news: 'News',
  talk: 'Talk',
  sports: 'Sports',
};
const sound = $('radio-sound');
const RETRIES = 5,
  PATIENCE = 20000;
// only some browsers can play this kind
const playsHls = !!sound.canPlayType('application/vnd.apple.mpegurl');
const inEnglish = new Intl.DisplayNames(['en'], { type: 'region', fallback: 'code' });
const isMine = (s) => radio.mine.some((m) => m.id === s.id);

// the hosted website has this tab as well while the host is off
if (hosted) ownTabs.push(pluginId);

// Radio Browser, a free and open directory that everyone can add to
const DIRECTORY = ['de1.api.radio-browser.info', 'fi1.api.radio-browser.info'];
const PLAYS = ['MP3', 'AAC', 'AAC+', 'OGG', 'FLAC'];
const MANY = 100;
const answersOf = new Map();
async function directory(path, params = {}) {
  const address = path + '?' + new URLSearchParams(params);
  if (answersOf.has(address)) return answersOf.get(address);
  for (const server of Math.random() < 0.5 ? DIRECTORY : [...DIRECTORY].reverse())
    try {
      const stop = new AbortController(),
        timer = setTimeout(() => stop.abort(), 10000);
      const r = await fetch(`https://${server}/json/${address}`, {
        signal: stop.signal,
        referrerPolicy: 'no-referrer',
      });
      const found = r.ok ? await r.json() : null;
      clearTimeout(timer);
      if (!found) continue;
      answersOf.set(address, found);
      return found;
    } catch {} // the other one has the same list
  throw new Error('The list of stations is not answering right now. Try again in a moment.');
}
const tidy = (text) =>
  String(text || '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 100);
const secure = new Set(); // servers that are known to have https
function usable(found) {
  const places = found.map((s) => {
    try {
      return new URL(s.url_resolved || s.url);
    } catch {
      return null;
    }
  });
  for (const place of places) if (place?.protocol === 'https:' && !place.port) secure.add(place.host);
  const seen = new Set();
  return found.flatMap((s, i) => {
    const place = places[i],
      name = tidy(s.name),
      same = name.toLowerCase() + s.countrycode;
    // a secure website only plays from https. Some are listed without it, while their server has it
    if (place?.protocol === 'http:' && secure.has(place.host)) place.protocol = 'https:';
    if (place?.protocol !== 'https:' || !name || !PLAYS.includes(s.codec) || (s.hls && !playsHls)) return [];
    // the same one is often in there several times
    if (seen.has(same)) return [];
    seen.add(same);
    return {
      id: s.stationuuid,
      name,
      url: place.href,
      icon: /^https:/.test(s.favicon) ? s.favicon : '',
      country: /^[A-Z]{2}$/.test(s.countrycode) ? s.countrycode : '',
      tags: tidy(s.tags).split(/ ?, ?/).filter(Boolean).slice(0, 3),
    };
  });
}

async function askHost(path, body) {
  const options = body && { method: 'POST', headers: { 'X-Media': '1' }, body: JSON.stringify(body) };
  const r = offline ? null : await ask(`web/plugin/${pluginId}/${path}`, options).catch(() => null);
  if (r?.status === 401) signIn();
  if (!r || r.status >= 500) return null;
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || 'That did not work. Try again.');
  return out;
}
// The host keeps the stations of each account. This browser has a copy for when it is off, and tells it later
// what changed until then
const saved = { user: '', list: [], changes: {} };
try {
  Object.assign(saved, JSON.parse(store.get('mine')));
} catch {}
radio.mine = saved.list;
function saveMine() {
  saved.list = radio.mine;
  store.set('mine', JSON.stringify(saved));
}
async function loadMine() {
  const known = await askHost('mine').catch(() => null);
  let ids = radio.mine.map((s) => s.id);
  if (known) {
    // someone else may have used this browser before
    if (saved.user && saved.user !== known.user) saved.changes = {};
    saved.user = known.user;
    ids = known.ids;
    const change = (id, on) => (ids = [...ids.filter((i) => i !== id), ...(on ? [id] : [])]);
    for (const [id, on] of Object.entries(saved.changes)) {
      const told = await askHost('keep', { id, on }).catch(() => 'refused');
      if (!told) break;
      delete saved.changes[id];
      if (told !== 'refused') change(id, on);
    }
    // the host went off again
    for (const [id, on] of Object.entries(saved.changes)) change(id, on);
  }
  // their addresses change now and then
  const fresh = ids.length
    ? usable(await directory('stations/byuuid', { uuids: ids.join() }).catch(() => []))
    : [];
  radio.mine = ids
    .map((id) => fresh.find((s) => s.id === id) || radio.mine.find((s) => s.id === id))
    .filter(Boolean);
  saveMine();
}

function fillChoice(id, first, entries) {
  $(id).replaceChildren(
    el('option', { value: '', textContent: first }),
    ...entries.map(([value, textContent]) => el('option', { value, textContent })),
  );
  const old = store.get(id) || '';
  if ([...$(id).options].some((o) => o.value === old)) $(id).value = old;
}
fillChoice('radio-genre', 'All Genres', Object.entries(GENRES));
fillChoice('radio-country', 'All Countries', []);
if (store.get('radio-view') === 'mine') $('radio-view').value = 'mine';
async function loadCountries() {
  if ($('radio-country').options.length > 1) return;
  const found = await directory('countries', { hidebroken: 'true' });
  const codes = [...new Set(found.map((c) => c.iso_3166_1))].filter((c) => /^[A-Z]{2}$/.test(c));
  const names = codes.map((code) => [code, inEnglish.of(code)]);
  names.sort((a, b) => a[1].localeCompare(b[1]));
  fillChoice('radio-country', 'All Countries', names);
}

const wanted = () => ({
  q: $('q').value.trim(),
  country: $('radio-country').value,
  genre: $('radio-genre').value,
});
async function findStations(fresh) {
  if (fresh) Object.assign(radio, { items: [], next: null });
  const run = ++radio.run,
    before = radio.items.length;
  Object.assign(radio, { busy: true, message: '' });
  draw();
  try {
    if (fresh) {
      // the country someone chose is only known after this
      await loadCountries();
      if (run !== radio.run) return;
    }
    radio.asked = JSON.stringify(wanted());
    if ($('radio-view').value !== 'mine') {
      const { q, country, genre } = wanted(),
        start = radio.next || 0;
      const found = await directory('stations/search', {
        ...(q && { name: q }),
        ...(country && { countrycode: country }),
        ...(genre && { tag: genre }),
        ...{ hidebroken: 'true', order: 'clickcount', reverse: 'true', limit: MANY, offset: start },
      });
      if (run !== radio.run) return;
      const have = new Set(radio.items.map((s) => s.id));
      radio.items.push(...usable(found).filter((s) => !have.has(s.id)));
      radio.next = found.length === MANY ? start + MANY : null;
    } else {
      await (radio.syncing = loadMine());
      if (run !== radio.run) return;
    }
  } catch (e) {
    if (run !== radio.run) return;
    radio.message = e.message;
  }
  radio.busy = false;
  radio.dry = fresh || radio.items.length > before ? 0 : radio.dry + 1;
  draw();
  // asks again, the end may still be close
  moreSoon.unobserve($('radio-soon'));
  moreSoon.observe($('radio-soon'));
}
// loads the next stations before you reach the end, unless nothing usable comes back
const moreSoon = new IntersectionObserver(
  ([seen]) => seen.isIntersecting && filter === pluginId && !radio.busy && findStations(false),
  { rootMargin: '1500px' },
);

function drawRadio() {
  const own = $('radio-view').value === 'mine',
    { q, country, genre } = wanted();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = own
    ? radio.mine.filter(
        (s) =>
          words.every((w) => s.name.toLowerCase().includes(w)) &&
          (!country || s.country === country) &&
          (!genre || s.tags.some((t) => t.toLowerCase().includes(genre))),
      )
    : radio.items;
  fillGrid(list.map((s) => ({ key: 'radio' + s.id, sig: JSON.stringify(s), make: () => stationCard(s) })));
  markStation();
  const waits = radio.busy && !list.length;
  $('count').textContent = list.length
    ? `${list.length}${!own && radio.next ? '+' : ''} Station${list.length === 1 ? '' : 's'}`
    : '';
  showLoading(waits ? 'Loading Stations…' : '');
  $('empty').hidden = radio.busy || list.length > 0;
  $('empty').textContent =
    radio.message ||
    (own && !radio.mine.length ? 'Press the star on a station to keep it here.' : 'No stations found.');
  const byItself = radio.busy || (!radio.message && radio.dry < 3);
  $('radio-soon').hidden = own || !list.length || !radio.next || !byItself;
  $('radio-more').hidden = own || !radio.next || byItself;
  $('radio-more').textContent = radio.message ? 'Try Again' : 'Keep Looking';
}
function stationCard(s) {
  const art = poster(s.icon, s.name);
  const star = el('span', { className: 'kept', innerHTML: '<svg class="i"><use href="#star" /></svg>' });
  star.onclick = (e) => {
    e.stopPropagation();
    keepStation(s);
  };
  art.append(
    star,
    el('span', { className: 'playnow', innerHTML: '<svg class="i solid"><use href="#play" /></svg>' }),
  );
  const about = [s.country && inEnglish.of(s.country), s.tags[0]].filter(Boolean).join(' · ');
  const card = el(
    'button',
    { className: 'card station', onclick: () => (radio.on?.id === s.id ? toggleRadio() : tune(s)) },
    art,
    el('div', { className: 'name', textContent: s.name, title: s.name }),
    el('div', { className: 'meta', textContent: about }),
  );
  card.dataset.station = s.id;
  card.menu = () => [
    [radio.on?.id === s.id && !radio.paused ? 'Pause' : 'Play', () => card.click()],
    [isMine(s) ? 'Remove from My Stations' : 'Add to My Stations', () => keepStation(s)],
  ];
  return card;
}
function markStation() {
  for (const card of document.querySelectorAll('[data-station]')) {
    const id = card.dataset.station,
      on = radio.on?.id === id;
    card.classList.toggle('on', on);
    card.querySelector('.playnow use').setAttribute('href', on && !radio.paused ? '#pause' : '#play');
    const kept = isMine({ id });
    card.querySelector('.kept').classList.toggle('on', kept);
    card.querySelector('.kept').title = kept ? 'Remove from My Stations' : 'Add to My Stations';
  }
}
async function keepStation(s) {
  await radio.syncing;
  const on = !isMine(s);
  try {
    if (!(await askHost('keep', { id: s.id, on }))) saved.changes[s.id] = on;
    radio.mine = on ? [...radio.mine, s] : radio.mine.filter((m) => m.id !== s.id);
    saveMine();
    toast(on ? 'Added to My Stations' : 'Removed from My Stations');
  } catch (e) {
    toast(e.message);
  }
  drawRadioPlayer();
  if (filter === pluginId) draw();
}

function tune(s) {
  // the player of Music is in the same place, and nothing else should play at the same time
  for (const other of document.querySelectorAll('audio, video')) if (other !== sound) other.pause();
  if (document.getElementById('tunes')?.hidden === false) document.getElementById('tunes-close').click();
  if (radio.on && radio.on.id !== s.id) reportRadio('stop');
  Object.assign(radio, { on: s, tries: 0 });
  connectRadio();
  // the directory asks for this, it is how it knows what is popular. The host does it when it is on
  askHost('played', { id: s.id })
    .then((told) => told || directory('url/' + s.id))
    .catch(() => {});
  mediaKeys(s);
}
function connectRadio() {
  clearTimeout(radio.timer);
  Object.assign(radio, { paused: false, since: 0 });
  sound.src = radio.on.url;
  sound.play().catch((e) => e.name === 'NotAllowedError' && pauseRadio());
  radio.timer = setTimeout(lostRadio, PATIENCE);
  drawRadioPlayer('Connecting…');
}
function lostRadio() {
  if (!radio.on || radio.paused) return;
  // one that has played comes back most of the time
  const played = radio.since;
  if (played && Date.now() - played > 30000) radio.tries = 0;
  if ((played || radio.tries) && radio.tries++ < RETRIES) {
    silence();
    radio.timer = setTimeout(connectRadio, 2000);
    return drawRadioPlayer('Connecting Again…');
  }
  toast(`${radio.on.name} is not playing right now`);
  pauseRadio();
}
function silence() {
  clearTimeout(radio.timer);
  sound.pause();
  sound.removeAttribute('src'); // or it goes on loading
}
function pauseRadio() {
  radio.paused = true;
  silence();
  reportRadio('stop');
  drawRadioPlayer();
}
// after a pause it goes on with what is on the air now
const toggleRadio = () => {
  if (!radio.paused) return pauseRadio();
  radio.tries = 0;
  tune(radio.on);
};
function stopRadio() {
  if (!radio.on) return;
  if (!radio.paused) reportRadio('stop');
  silence();
  radio.on = null;
  showPlaying('radio-sound', null);
  if ('mediaSession' in navigator) {
    navigator.mediaSession.metadata = null;
    navigator.mediaSession.setPositionState?.();
  }
  drawRadioPlayer();
}
sound.onplaying = () => {
  clearTimeout(radio.timer);
  radio.since ||= Date.now();
  drawRadioPlayer('Live');
  reportRadio('on');
};
sound.onwaiting = () => {
  if (!radio.on || radio.paused) return;
  clearTimeout(radio.timer);
  radio.timer = setTimeout(lostRadio, PATIENCE);
  drawRadioPlayer('Connecting…');
};
sound.onerror = sound.onended = () => sound.hasAttribute('src') && lostRadio();
// a phone call or the headphones, the button should say so
sound.onpause = () => sound.hasAttribute('src') && !sound.ended && !sound.error && pauseRadio();
document.addEventListener('play', (e) => e.target !== sound && stopRadio(), true);

function drawRadioPlayer(state = radio.paused ? 'Paused' : $('radio-state').textContent) {
  const s = radio.on;
  $('radio').hidden = !s;
  document.body.classList.toggle('has-radio', !!s);
  markStation();
  if (!s) return;
  if ($('radio-art').dataset.of !== s.id) {
    $('radio-art').dataset.of = s.id;
    $('radio-art').replaceChildren(poster(s.icon, ''));
    $('radio-art').querySelector('.fallback').innerHTML = pluginIcon;
  }
  $('radio-name').textContent = s.name;
  $('radio-state').textContent = state;
  use('radio-toggle', radio.paused ? 'play' : 'pause');
  $('radio-toggle').title = radio.paused ? 'Play' : 'Pause';
  $('radio-keep').classList.toggle('on', isMine(s));
  $('radio-keep').title = isMine(s) ? 'Remove from My Stations' : 'Add to My Stations';
}
function reportRadio(state) {
  if (!radio.on || offline) return;
  const body = JSON.stringify({ id: 'radio:' + radio.on.id, viewer: thisPage + 'r', state });
  ask('web/playing', { method: 'POST', headers: { 'X-Media': '1' }, body, keepalive: true }).catch(() => {});
}
setInterval(() => !radio.paused && radio.since && reportRadio('on'), 20000);
addEventListener('pagehide', () => !radio.paused && reportRadio('stop'));

function mediaKeys(s) {
  showPlaying('radio-sound', { kind: 'station', title: s.name, image: s.icon });
  if (!('mediaSession' in navigator)) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: s.name,
    artist: 'Radio',
    artwork: s.icon ? [{ src: s.icon }] : [],
  });
  // Windows hears that a station is shorter than nothing, which other programs may not understand
  if (navigator.userAgent.includes('Windows')) navigator.mediaSession.setPositionState?.({ duration: 0 });
  // Music has only one chance to set these, so they still work for it after this
  const press = () => (radio.on ? toggleRadio() : document.getElementById('tunes-toggle')?.click());
  for (const name of ['play', 'pause']) navigator.mediaSession.setActionHandler(name, press);
}

$('radio-toggle').onclick = toggleRadio;
$('radio-close').onclick = stopRadio;
$('radio-keep').onclick = () => keepStation(radio.on);
const drawRadioVolume = () => $('radio-volume').style.setProperty('--p', sound.volume * 100 + '%');
$('radio-volume').value = sound.volume = Number(store.get('radio-volume') ?? 1);
drawRadioVolume();
$('radio-volume').oninput = () => {
  sound.volume = $('radio-volume').value;
  drawRadioVolume();
  store.set('radio-volume', sound.volume);
};
for (const id of ['radio-view', 'radio-country', 'radio-genre'])
  $(id).onchange = () => {
    store.set(id, $(id).value);
    findStations(true);
  };
$('radio-more').onclick = () => findStations(false);
$('further').after($('radio-more').parentElement);

// the stars on the cards, and what changed while the host was off
async function syncMine() {
  await (radio.syncing = loadMine());
  drawRadioPlayer();
  if (filter === pluginId) draw();
}

const radioMenu = () => [
  [radio.paused ? 'Play Radio' : 'Pause Radio', toggleRadio, !!radio.on],
  ['Stop Radio', stopRadio, !!radio.on],
  ['', null, !!radio.on],
];
$('radio').menu = radioMenu;

let typing;
addPlugin(pluginId, {
  controls: ['radio-view', 'radio-country', 'radio-genre'],
  extras: ['radio-more', 'radio-soon'],
  draw: drawRadio,
  entered() {
    if (filter !== pluginId) return;
    if (radio.message || radio.asked !== JSON.stringify(wanted())) findStations(true);
  },
  search() {
    if ($('radio-view').value === 'mine') return draw();
    clearTimeout(typing);
    typing = setTimeout(() => findStations(true), 500);
  },
  refresh: () => filter === pluginId && findStations(true),
  connection(down) {
    if (!down) syncMine();
  },
  load: syncMine,
  menu: radioMenu,
});
