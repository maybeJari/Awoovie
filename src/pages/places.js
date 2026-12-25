// how far you have watched. Kept here and on the server, so other devices know it too.
let me = store.get('user') || '',
  places = {},
  placesMark = '',
  clockGap = 0;
const unsent = new Set();
const serverTime = () => Date.now() / 1000 + clockGap;

// the same episode in another file or format counts as the same
const placeKey = (f) =>
  f.server || f.season === null
    ? f.server
      ? f.url
      : f.key
    : [f.key, f.season, f.episode ?? f.file].join('|');
function placeOf(f) {
  const [at = 0, length = 0, when = 0, off = 0] = (!f.hash && places[placeKey(f)]) || oldPlace(f);
  return { at, length, when, off, part: length ? at / length : 0 };
}
// films from outside, and what older versions remembered on this device
const oldPlace = (f) => (store.get('at:' + f.file) || '0/0').split('/').map(Number);
const progress = (f) => placeOf(f).part;

const keepPlaces = () => me && store.set('places:' + me, JSON.stringify({ places, unsent: [...unsent] }));
function setPlace(f, at, length, off = 0) {
  if (f.hash) return store.set('at:' + f.file, `${Math.floor(at)}/${Math.floor(length)}`);
  const key = placeKey(f);
  places[key] = [Math.floor(at), Math.floor(length), serverTime(), ...(off ? [1] : [])];
  unsent.add(key);
  keepPlaces();
}
async function sendPlaces() {
  if (!unsent.size || !me || offline) return;
  const keys = [...unsent].slice(0, 200),
    sent = Object.fromEntries(keys.map((k) => [k, places[k]]));
  const r = await ask('web/places', {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ places: sent }),
    keepalive: keys.length < 100,
  }).catch(() => ({}));
  if (!r.ok) return;
  placesMark = (await r.json()).mark;
  for (const k of keys) if (places[k] === sent[k]) unsent.delete(k);
  keepPlaces();
}
function readPlaces(user) {
  me = user;
  store.set('user', user);
  const saved = JSON.parse(store.get('places:' + me) || '{}');
  places = saved.places || {};
  unsent.clear();
  for (const k of saved.unsent || []) if (places[k]) unsent.add(k);
}
if (me) readPlaces(me);
async function syncPlaces(user, mark) {
  if (user !== me) {
    readPlaces(user);
    placesMark = '';
  }
  if (mark === placesMark) return sendPlaces();
  const r = await ask('web/places', { cache: 'no-store' }).catch(() => ({}));
  if (!r.ok) return;
  const found = await r.json();
  placesMark = found.mark;
  clockGap = found.now - Date.now() / 1000;
  for (const [key, place] of Object.entries(found.places))
    if (!places[key] || place[2] > places[key][2]) {
      places[key] = place;
      unsent.delete(key);
    }
  takeOldPlaces();
  keepPlaces();
  draw();
  sendPlaces();
}
function takeOldPlaces() {
  if (store.get('places-moved') || !titles.length) return;
  for (const f of titles.flatMap((t) => t.files)) {
    const [at, length] = oldPlace(f),
      key = placeKey(f);
    if (!length || places[key]) continue;
    places[key] = [at, length, 1];
    unsent.add(key);
  }
  store.set('places-moved', 'yes');
}

// ---- the Continue Watching row

const FINISHED = 0.95;
// what to go on with in a title: the last thing that was watched, or the episode after it
function upNext(t) {
  let last = null;
  for (const f of t.files) {
    const place = placeOf(f);
    if (place.when && (!last || place.when > last.place.when)) last = { f, place };
  }
  if (!last || last.place.off) return null;
  const plays = (f) => f.converted || playable(f),
    key = placeKey(last.f),
    { when, part } = last.place;
  if (part < FINISHED) {
    const f = t.files.find((f) => placeKey(f) === key && plays(f));
    // a movie that was only looked into is not something to go on with
    const begun = last.place.at > 30;
    return f && (begun || t.kind === 'tv')
      ? { t, f, when, part: begun ? part : 0, left: last.place.length - last.place.at }
      : null;
  }
  if (t.kind !== 'tv') return null;
  const from = t.files.findLastIndex((f) => placeKey(f) === key);
  const f = t.files.slice(from + 1).find((f) => plays(f) && f.season !== null);
  return f ? { t, f, when, part: 0 } : null;
}
let resumeDrawn = '';
function drawResume() {
  const wanted = filter === 'all' && !$('q').value.trim();
  const list = !wanted ? [] : offline ? jelly.titles : $('nojelly').checked ? titles : everything();
  const found = list.map(upNext).filter(Boolean);
  found.sort((a, b) => b.when - a.when);
  $('resume').hidden = !found.length;
  const shown = found.slice(0, 20),
    drawn = JSON.stringify(shown.map((n) => [n.t.key, n.f.url, n.t.poster, Math.round(n.part * 100)]));
  if (drawn === resumeDrawn) return;
  resumeDrawn = drawn;
  $('strip').replaceChildren(...shown.map(resumeCard));
}
function resumeCard({ t, f, part, left }) {
  const note = [episode(f), left ? `${lasts(left)} Left` : 'Next Episode'].filter(Boolean).join(' · ');
  const card = el(
    'button',
    { className: 'card', onclick: () => watch(f) },
    poster(t.poster, t.title),
    el('div', { className: 'name', textContent: t.title, title: t.title }),
    el('div', { className: 'meta', textContent: note }),
  );
  card.firstChild.append(el('span', { className: 'playnow' }, icon('play', true)));
  if (part)
    card.firstChild.append(el('div', { className: 'seen' }, el('i', { style: `width:${part * 100}%` })));
  card.menu = () => [
    [part ? 'Continue' : 'Watch', () => watch(f)],
    ['Details', () => open(everything().find((n) => n.key === t.key) || t)],
    ['Remove From This Row', () => forget(t)],
    [''],
    ['Refresh', () => $('refresh').click()],
  ];
  return card;
}
function forget(t) {
  // only off the row, the place itself stays
  const last = t.files.reduce((a, b) => (placeOf(b).when > placeOf(a).when ? b : a)),
    { at, length } = placeOf(last);
  setPlace(last, at, length, 1);
  drawResume();
  sendPlaces();
}
