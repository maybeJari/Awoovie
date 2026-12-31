// the library itself: cards, details, tabs and loading
let shownTitle = null,
  status = { canConvert: false, transcode: false, jobs: {} };
const gb = (n) => (n / 1e9).toFixed(2) + ' GB';
const withLength = (f) => [lasts(f.length), gb(f.size)].filter(Boolean).join(' · ');
const jobOf = (f) => (f.converted ? null : status.jobs[f.url]);
const active = (j) => !!j && ['queued', 'running'].includes(j.state);

function poster(url, title) {
  const art = el('div', { className: 'art' }, el('div', { className: 'fallback', textContent: title }));
  if (url) {
    const img = el('img', {
      src: new URL(url, home).href,
      alt: '',
      className: 'wait',
      loading: 'lazy',
      onload: () => img.classList.remove('wait'),
      onerror: () => img.remove(),
    });
    if (img.complete && img.naturalWidth) img.classList.remove('wait');
    art.append(img);
  }
  return art;
}
function grow(card, show) {
  const from = card?.querySelector('.art');
  if (!from || !document.startViewTransition || matchMedia('(prefers-reduced-motion:reduce)').matches)
    return show();
  from.style.viewTransitionName = 'poster';
  let to;
  document
    .startViewTransition(() => {
      from.style.viewTransitionName = '';
      show();
      to = $('dlg').querySelector('.head .art');
      if (to) to.style.viewTransitionName = 'poster';
    })
    .finished.finally(() => {
      if (to) to.style.viewTransitionName = '';
    });
}
function heading(title, url, sub, ...actions) {
  const close = el('button', { className: 'icon', title: 'Close', onclick: closeSheet }, icon('close'));
  close.setAttribute('aria-label', 'Close');
  return el(
    'div',
    { className: 'head' },
    ...(url === undefined ? [] : [poster(url, '')]),
    el(
      'div',
      { className: 'text' },
      el('h2', { textContent: title }),
      ...(sub ? [el('div', { className: 'meta', style: 'margin:-6px 0 12px', textContent: sub })] : []),
      ...actions,
    ),
    close,
  );
}
// how many seasons and episodes, or the year and length of a movie
const seasonsOf = (t) => new Set(t.files.map((f) => f.season).filter(Boolean)).size || t.seasons;
function aboutTitle(t) {
  if (t.kind !== 'tv') return [t.year || 'Movie', lengthOf(t)].filter(Boolean).join(' · ');
  const seasons = seasonsOf(t),
    episodes = t.files.length || t.count;
  const parts = [seasons && count(seasons, 'Season'), episodes && count(episodes, 'Episode')];
  return parts.filter(Boolean).join(' · ') || 'Series';
}
// how long a movie or an episode is
function lengthOf(t) {
  const known = t.files.map((f) => f.length || 0).filter(Boolean);
  if (t.kind !== 'tv') return lasts(Math.max(0, ...known));
  if (!known.length) return '';
  known.sort((a, b) => a - b);
  // the middle one, so a long finale does not count for all of them
  return lasts(known[Math.floor(known.length / 2)]) + (t.files.length > 1 ? ' Each' : '');
}
const count = (n, name) => `${n} ${name}${n === 1 ? '' : 's'}`;
// ---- description, ratings and the rest above the files, asked for when someone opens a title
const abouts = new Map();
async function findAbout(t) {
  const asked = t.server
    ? askPlugins('about', t)
    : ask('web/about?' + new URLSearchParams({ key: t.key })).then((r) => (r.ok ? r.json() : null));
  const about = await Promise.resolve(asked).catch(() => null);
  abouts.set(t.key, about || {});
  // the source may answer later
  if (!about?.text) setTimeout(() => abouts.delete(t.key), 60000);
  if (shownTitle === t.key && $('dlg').open) open(everything().find((n) => n.key === t.key) || t);
}
// what a file plays in when nobody chooses anything
function languagesOf(f) {
  const nameOf = (code) => pretty(code.toUpperCase());
  const subs = f.subs?.length ? usualSub(f, f.subs.map((s) => s.label)).split(' ')[0] : f.captions;
  const shown = subs ? nameOf(subs) : '';
  return [
    f.spoken && f.spoken !== 'und' && nameOf(f.spoken) + ' Audio',
    shown && (shown === 'Subtitles' ? shown : shown + ' Subtitles'),
  ].filter(Boolean);
}
// one answer for the whole title, or null when its files are different and each one has to say it
function sharedLanguages(t) {
  const found = t.files.filter((f) => f.converted || f.source).map(languagesOf);
  return found.every((l) => l.join() === found[0].join()) ? found[0] || [] : null;
}
function aboutBox(t) {
  const known = abouts.get(t.key);
  if (!known) {
    abouts.set(t.key, {});
    findAbout(t);
  }
  const about = known || {},
    tv = t.kind === 'tv',
    from = about.from || t.year || '';
  const until = !tv || !from ? '' : about.going ? '–' : about.to && about.to !== from ? '–' + about.to : '';
  const seasons = seasonsOf(t);
  const facts = [
    from && from + until,
    about.age,
    tv && seasons && count(seasons, 'Season'),
    tv && (t.files.length || t.count) && count(t.files.length || t.count, 'Episode'),
    ...(sharedLanguages(t) || []),
  ].filter(Boolean);
  const genres = genresOf(about.genres?.length ? about.genres : t.genres);
  return el(
    'div',
    { className: 'about-title' },
    ...(about.tagline ? [el('i', { textContent: about.tagline })] : []),
    ...(facts.length
      ? [el('div', { className: 'facts' }, ...facts.map((textContent) => el('span', { textContent })))]
      : []),
    ...(about.ratings?.length
      ? [
          el(
            'div',
            { className: 'ratings' },
            ...about.ratings.map(([source, value]) =>
              el('span', {}, el('small', { textContent: source }), el('b', { textContent: value })),
            ),
          ),
        ]
      : []),
    ...(about.text ? [el('p', { textContent: about.text })] : []),
    ...(genres.length ? [el('div', { className: 'meta', textContent: genres.join(' · ') })] : []),
  );
}
// under the name: what it is, who made it and how long it is
function kindOf(t) {
  const network = abouts.get(t.key)?.network;
  return [t.kind === 'tv' ? 'Series' : 'Movie', network, lengthOf(t)].filter(Boolean).join(' · ');
}
function open(t) {
  shownTitle = t.key;
  const d = $('dlg'),
    at = d.scrollTop,
    differ = !sharedLanguages(t);
  d.replaceChildren(
    heading(t.title, t.poster, kindOf(t), ...tellPlugins('titleButtons', t).flat()),
    aboutBox(t),
    ...t.files.map((f) => row(f, differ)),
    ...(t.closed || !t.files.length ? [el('p', { className: 'meta', textContent: filesNote(t) })] : []),
  );
  showSheet();
  d.scrollTop = at;
  if (t.server && !opening.has(t.key)) findFiles(t);
}
// titles of big libraries come without their files, a plugin gets them when someone opens one
const opening = new Map(); // what went wrong, or empty while they load
const filesNote = (t) =>
  opening.get(t.key) ||
  (!t.closed ? 'Nothing here can be played.' : t.kind === 'tv' ? 'Loading Episodes…' : 'Loading…');
async function findFiles(t) {
  const asked = askPlugins('files', t),
    before = t.files;
  opening.set(t.key, '');
  try {
    await asked;
  } catch (e) {
    opening.set(t.key, e.message);
  }
  const latest = everything().find((n) => n.key === t.key) || t;
  if (shownTitle === t.key && $('dlg').open && (opening.get(t.key) || latest.files !== before || !before.length))
    open(latest);
  opening.delete(t.key);
}
const downloadText = (d) =>
  (d.active ? 'Downloading' : 'Download Not Finished') + (d.percent === null ? '' : `, About ${d.percent}%`);
function subtitleLinks(f) {
  if (f.subs.length < 4) return f.subs.map((s) => copyButton('Copy Subtitles ' + s.label, s.url));
  const list = f.subs.map((s) => ({ name: pretty(s.label), url: s.url }));
  list.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const pick = el(
    'select',
    { title: 'Copy a Subtitle Link' },
    el('option', { value: '', textContent: `Copy Subtitles (${list.length})` }),
    ...list.map((s) => el('option', { value: s.url, textContent: s.name })),
  );
  pick.onchange = async () => {
    const name = pick.selectedOptions[0].textContent;
    await copy(new URL(pick.value, home).href);
    pick.value = '';
    toast(`${name} subtitle link copied`);
  };
  return [pick];
}
const bars = new Map();
const aboutLine = (s) => about(s).replace(/While Playing$/, '$&.');
function row(f, languages) {
  if (f.server) return askPlugins('row', f, languages ? languagesOf(f).join(' · ') : '') || el('div', { className: 'row', textContent: f.name });
  const ep = episode(f) && episode(f) + ' · ',
    seen = progress(f),
    resume = seen > 0.01 && seen < 0.95 ? 'Continue' : 'Watch',
    job = jobOf(f);
  const info = el('div', {}, el('span', { textContent: ep + f.file }));
  const line = (text, kind = '') =>
    info.append(el('div', { className: `meta ${kind}`.trim(), textContent: text }));
  const bar = (part) => {
    const fill = el('i', { style: `width:${bars.get(f.url) ?? part * 100}%` });
    bars.set(f.url, part * 100);
    info.append(el('div', { className: 'seen' }, fill));
    requestAnimationFrame(() => requestAnimationFrame(() => (fill.style.width = part * 100 + '%')));
  };
  const spoken = languages ? languagesOf(f).join(' · ') : '';
  const original = f.source
    ? [
        el('button', {
          textContent: 'Play Original',
          title: about(f.source),
          disabled: !playable(f),
          onclick: () => watch(f, true),
        }),
        copyOriginal(f),
      ]
    : [];
  if (f.converted) {
    line(withLength(f) + (f.burned ? ' · Subtitles in Picture' : ''));
    if (spoken) line(spoken);
    if (f.days) line(`Deleted in ${f.days} Day${f.days === 1 ? '' : 's'} If Not Opened`);
    if (f.source) line(`Original: ${gb(f.source.bytes)}, ${aboutLine(f.source)}`);
    if (seen) bar(seen);
    return el(
      'div',
      { className: 'row' },
      info,
      el('button', { className: 'primary', textContent: resume, onclick: () => watch(f) }),
      ...tellPlugins('buttons', f).flat(),
      ...original,
      ...subtitleLinks(f),
    );
  }
  if (f.download && !active(job)) {
    line(`${downloadText(f.download)} · ${gb(f.size)}`);
    if (f.download.percent !== null) bar(f.download.percent / 100);
    return el('div', { className: 'row' }, info);
  }
  const text =
    {
      queued: 'Waiting to Convert',
      running: job?.stage ? `${job.stage}, ${job.progress}%` : 'Starting',
      error: 'Converting failed. The original may be damaged or still downloading.',
    }[job?.state] || 'Not Converted';
  line(`${text} · ${withLength(f)}`);
  if (spoken) line(spoken);
  if (f.source) line(`Original: ${aboutLine(f.source)}`);
  for (const note of tellPlugins('notes', f).flat()) line(note, 'good');
  if (job?.state === 'running') bar(job.progress / 100);
  else if (seen) bar(seen);
  return el('div', { className: 'row' }, info, ...tellPlugins('buttons', f).flat(), ...original);
}
// the server says which tabs have something for this person. While it is off all of them are there, and say it
// themselves when they are empty
function showTabs() {
  for (const b of tabButtons) {
    const id = b.dataset.f;
    if (id !== 'all') b.hidden = offline ? quiet.has(id) : !status.tabs?.[id];
  }
  glide();
}
function setStatus(s) {
  const before = JSON.stringify(status);
  status = s;
  store.set('captions', s.captions ?? ''); // for videos of other servers while this one is off
  showTabs();
  // the plugin was turned off while its tab was open
  if (tabButtons.some((b) => b.hidden && b.dataset.f === filter)) tabButtons[0].click();
  $('admin').hidden = !s.admin && !isAdmin;
  $('whoami').textContent = s.user;
  $('password').hidden = s.admin; // the main account does that in the app
  syncPlaces(s.user, s.places);
  pluginStatus(s.plugins);
  if (JSON.stringify(s) === before) return;
  draw();
  const t = everything().find((t) => t.key === shownTitle);
  if ($('dlg').open && t) open(t);
}
async function checkStatus() {
  const r = await ask('web/status', { cache: 'no-store' });
  if (r.status === 401) {
    signIn();
    return;
  }
  if (!r.ok) return;
  setStatus(await r.json());
  if (titles.some((t) => t.files.some((f) => jobOf(f)?.state === 'done'))) await load();
}
let ticks = 0;
setInterval(() => {
  const busy = Object.values(status.jobs).some(active);
  if (!document.hidden && !now && (busy || $('dlg').open || ticks % 10 === 0)) checkStatus().catch(() => {});
  if (!document.hidden && !now && ++ticks % 10 === 0) load().catch(() => {});
}, 3000);

const cards = new Map();
// long lists are drawn piece by piece while scrolling
const PIECE = 120;
let drawnFor = '',
  fits = PIECE;
function fillGrid(entries, all = entries.length) {
  const place = [
    filter,
    $('q').value,
    ...[...document.querySelectorAll('.filters select')].map((s) => s.value),
  ].join('|');
  if (place !== drawnFor) fits = PIECE;
  drawnFor = place;
  $('further').hidden = all <= fits;
  const before = new Set($('grid').children);
  let n = 0;
  const nodes = entries.slice(0, fits).map(({ key, sig, make }) => {
    let c = cards.get(key);
    if (!c || c.sig !== sig) {
      const replaces = c && before.has(c.node);
      c = { sig, node: make() };
      cards.set(key, c);
      if (replaces) return c.node;
    }
    if (!before.has(c.node)) {
      c.node.classList.add('fresh');
      c.node.style.setProperty('--n', Math.min(n++, 18));
    }
    return c.node;
  });
  const after = new Set(nodes),
    now = [...$('grid').children];
  for (const node of before) if (!after.has(node)) node.classList.remove('fresh');
  if (nodes.length !== now.length || nodes.some((node, i) => now[i] !== node))
    $('grid').replaceChildren(...nodes);
}
const nearEnd = new IntersectionObserver(
  ([seen]) => {
    if (!seen.isIntersecting) return;
    fits += PIECE;
    draw();
    // asks again, the end may still be close
    nearEnd.unobserve($('further'));
    nearEnd.observe($('further'));
  },
  { rootMargin: '1200px' },
);
nearEnd.observe($('further'));
// a big icon in the middle instead of an empty page
function showSign(icon, label, withText) {
  $('sign').hidden = !icon;
  if (!icon) return;
  use('sign', icon);
  $('sign').title = label;
  $('sign').setAttribute('aria-label', label);
  $('signtext').textContent = withText ? label : '';
}
function showLoading(text) {
  $('loading').hidden = !text;
  $('loading').lastChild.textContent = text;
}
// what the type lists of plugins show, anime and Korean titles have their own places
const TYPES = {
  movie: (t) => t.kind === 'movie' && !t.anime && !t.korean,
  tv: (t) => t.kind === 'tv' && !t.anime && !t.korean,
  anime: (t) => t.anime,
  'anime-movie': (t) => t.kind === 'movie' && t.anime,
  'anime-tv': (t) => t.kind === 'tv' && t.anime,
  korean: (t) => t.korean && !t.anime,
  'korean-movie': (t) => t.kind === 'movie' && TYPES.korean(t),
  'korean-tv': (t) => t.kind === 'tv' && TYPES.korean(t),
};
// titles, music and books from the servers of others can be left out, on every tab that has them
const hidesOthers = () => $('nojelly').checked;
const library = () => (hidesOthers() ? titles : everything());
// a list in the order someone chose, kept until there is another list. Big ones take a moment
const byName = new Intl.Collator(undefined, { numeric: true }).compare;
const inOrder = new WeakMap();
function sorted(list, how) {
  if (!inOrder.has(list)) inOrder.set(list, {});
  const kept = inOrder.get(list);
  kept[how] ||= [...list].sort(
    how === 'new' ? (a, b) => b.added - a.added : (a, b) => byName(a.title, b.title),
  );
  return kept[how];
}
// what the search looks through
const wordsOf = (t) =>
  (t.words ||= (t.title + ' ' + t.files.map((f) => f.name || f.file).join(' ')).toLowerCase());

// ---- genres. Every source has its own names for them
const SAME_GENRES = {
  'sci-fi': 'Science Fiction',
  scifi: 'Science Fiction',
  'science-fiction': 'Science Fiction',
  sf: 'Science Fiction',
  'sci-fi & fantasy': 'Science Fiction/Fantasy',
  'action & adventure': 'Action/Adventure',
  'war & politics': 'War/Politics',
  'kids & family': 'Kids/Family',
  children: 'Kids',
  "children's": 'Kids',
  animated: 'Animation',
  musical: 'Music',
  documentaries: 'Documentary',
  'hip hop': 'Hip-Hop',
};
const cleanGenres = new Map(), // from what a source said to the names shown
  cleanLists = new WeakMap(); // the same for a list that many titles share
function genresOf(names) {
  if (!names) return [];
  if (!cleanLists.has(names)) cleanLists.set(names, cleanNames(names));
  return cleanLists.get(names);
}
function cleanNames(names) {
  const known = JSON.stringify(names || []);
  if (!cleanGenres.has(known)) {
    const found = (names || [])
      .flatMap((n) => String(n).split(/\s*(?:[;,|/]|--|\0)\s*/))
      .flatMap((n) => (SAME_GENRES[n.trim().toLowerCase()] || n.trim()).split('/'))
      .filter((n) => n && n.length <= 30)
      .map((n) => n[0].toUpperCase() + n.slice(1));
    cleanGenres.set(known, [...new Set(found)]);
  }
  return cleanGenres.get(known);
}
const GENRES_SHOWN = 60; // books can have hundreds
let pickedGenre = '',
  genresDrawn = '';
// fills the list with what is in this tab, and gives back the ones that fit the choice
function withGenre(list, namesOf = (t) => t.genres) {
  const counts = new Map(),
    lists = new Map(); // how many have the same ones, there are far fewer of those than titles
  for (const t of list) {
    const names = genresOf(namesOf(t));
    lists.set(names, (lists.get(names) || 0) + 1);
  }
  for (const [names, n] of lists)
    for (const name of names) {
      const key = name.toLowerCase(),
        c = counts.get(key) || { name, n: 0 };
      c.n += n;
      counts.set(key, c);
    }
  const found = [...counts].sort((a, b) => b[1].n - a[1].n).slice(0, GENRES_SHOWN);
  // the chosen one stays in the list, also when others have more
  if (counts.has(pickedGenre) && !found.some(([key]) => key === pickedGenre))
    found.push([pickedGenre, counts.get(pickedGenre)]);
  found.sort((a, b) => a[1].name.localeCompare(b[1].name));
  const chosen = counts.has(pickedGenre) ? pickedGenre : '',
    drawn = JSON.stringify(found.map(([key, c]) => [key, c.name]));
  if (drawn !== genresDrawn) {
    genresDrawn = drawn;
    $('genre').replaceChildren(
      el('option', { value: '', textContent: 'All Genres' }),
      ...found.map(([value, c]) => el('option', { value, textContent: c.name })),
    );
  }
  $('genre').value = chosen;
  $('genre').hidden = !found.length;
  if (!chosen) return list;
  const fits = new Set([...lists.keys()].filter((names) => names.some((n) => n.toLowerCase() === chosen)));
  return list.filter((t) => fits.has(genresOf(namesOf(t))));
}
// whether a plugin has a place where the original plays without converting it first
const playsLive = (f) => !!askPlugins('live', f);
// the text in the corner of a card
function badgeOf(t) {
  const jobs = t.files.map(jobOf),
    job = jobs.find((j) => j?.state === 'running') || jobs.find(active);
  if (job) return job.state === 'running' ? `${job.stage || 'Starting'} ${job.progress}%` : 'Waiting';
  const loading =
    t.files.map((f) => f.download).find((d) => d?.active) ||
    (t.files.every((f) => f.download) && t.files[0]?.download);
  if (loading) {
    const percent = loading.percent === null || t.files.length > 1 ? '' : ` ${loading.percent}%`;
    return (loading.active ? 'Downloading' : 'Not Finished') + percent;
  }
  if (t.server) return jelly.servers.find((s) => s.id === t.server)?.name || '';
  return t.files.some((f) => f.converted && (f.subs.length || f.burned)) ? 'CC' : '';
}
function titleCard(t, meta) {
  const card = el(
    'button',
    {
      className: 'card',
      onclick: () => {
        const latest = everything().find((n) => n.key === t.key);
        if (latest) grow(card, () => open(latest));
      },
    },
    poster(t.poster, t.title),
    el('div', { className: 'name', textContent: t.title, title: t.title }),
    el('div', { className: 'meta', textContent: meta }),
  );
  card.menu = () => titleMenu(t.key);
  card.badge = el('span', { className: 'badge' });
  card.check = el('span', { textContent: '✓' });
  card.live = el('span', { className: 'live', textContent: '✓' });
  card.firstChild.append(card.badge, el('div', { className: 'checks' }, card.check, card.live));
  return card;
}
function titleEntry(t) {
  const meta = aboutTitle(t);
  return { key: t.key, sig: JSON.stringify([t.title, t.poster, meta]), make: () => titleCard(t, meta) };
}
// what changes often, so the card itself can stay
function markCard(card, t) {
  const all = t.files.length,
    ready = t.files.filter((f) => f.converted).length,
    live = t.files.filter(playsLive).length;
  card.badge.textContent = badgeOf(t);
  card.badge.hidden = !card.badge.textContent;
  card.check.hidden = !ready;
  card.check.title = all > 1 ? `${ready} of ${all} Converted` : 'Converted';
  card.live.hidden = !live;
  card.live.title = (all > 1 ? `${live} of ${all} Play` : 'Plays') + ` ${askPlugins('liveText')}`;
}
// what the plugin with the servers of others is called, a newer one has another name
const sharedName = () => $('tabs').querySelector('[data-f=other-servers]')?.textContent.trim() || 'Other Servers';
const NOTHING_NOW = 'Nothing Here While the Host Server Is Offline';
function draw() {
  // a plugin draws its tab by itself, or says which titles belong in it
  const tab = openTab(),
    own = !!tab?.draw,
    shared = !!tab?.list,
    mixed = filter === 'all',
    belongs = (t) => !tab?.shows || tab.shows(t),
    others = own ? !!tab.others?.() : !shared && jelly.titles.some(belongs),
    // also when a category has nothing in it, the others still do
    away = !own && offline && jelly.offline && jelly.titles.length > 0,
    onlyShared = away && !hidesOthers(),
    blank = offline && !onlyShared && !(hosted && ownTabs.includes(filter));
  showSign(blank && (mixed ? 'hostoff' : 'nothing'), mixed ? 'Host Server is Offline' : NOTHING_NOW, !mixed);
  drawResume();
  tellPlugins('notFound', '');
  for (const id of ['ready', 'sort']) $(id).hidden = own || blank;
  if (mixed) $('ready').hidden = true;
  $('genre').hidden = true;
  $('hidejelly').hidden = !(others || (away && !shared)) || (blank && (own || !jelly.offline));
  showControls(blank);
  $('grid').classList.remove('songs');
  if (shared || onlyShared) $('ready').hidden = true;
  $('grid').hidden = blank;
  $('sourcefail').hidden = true;
  if (blank) {
    showLoading('');
    $('count').textContent = '';
    $('empty').hidden = true;
    return;
  }
  if (own) return tab.draw();
  $('empty').textContent = tab?.nothing?.() || 'Nothing found.';
  const named = (is) => (shared ? jelly.servers.filter(is).map((s) => s.name) : []).join(', ');
  const down = named((s) => s.error),
    reading = named((s) => s.reading);
  const notes = [
    down && `Not answering right now: ${down}.`,
    jelly.titles.length && reading && `Still loading: ${reading}.`,
    jelly.titles.length && shared && tab.nothing?.(),
    onlyShared && 'Only what works without the host is shown.',
  ].filter(Boolean);
  $('sourcefail').hidden = !notes.length;
  $('sourcefail').textContent = notes.join(' ');
  let waiting = '';
  if (shared && jelly.busy) waiting = `Loading ${sharedName()}…`;
  else if (shared && reading && !jelly.titles.length) waiting = `Loading Movies and Series From ${reading}…`;
  else if (!shared && firstLoad) waiting = 'Loading Movies and Series…';
  showLoading(waiting);
  const q = $('q').value.trim().toLowerCase();
  const state = shared || mixed ? '' : $('ready').value;
  const list = shared ? tab.list() : onlyShared ? jelly.titles : library();
  const shown = withGenre(sorted(list, $('sort').value).filter(belongs)).filter(
    (t) =>
      (!state || (!t.server && t.files.some((f) => f.converted === (state === 'yes')))) &&
      (!q || wordsOf(t).includes(q)),
  );
  const visible = shown.slice(0, fits);
  fillGrid(visible.map(titleEntry), shown.length);
  for (const t of visible) markCard(cards.get(t.key).node, t);
  $('count').textContent = waiting ? '' : `${shown.length} Title${shown.length === 1 ? '' : 's'}`;
  // nothing in one category or search does not mean that the tab is empty
  const picked = !shared && (q || $('genre').value || tab?.controls.some((c) => c.selectedIndex > 0));
  const empty = !waiting && !shown.length && !picked,
    sign = empty && (onlyShared && !mixed ? ['nothing', NOTHING_NOW, true] : !onlyShared && tab?.sign?.());
  if (sign) showSign(...sign);
  $('empty').hidden = shown.length > 0 || !!waiting || !!sign;
  if (!$('empty').hidden && !shared && !offline) tellPlugins('notFound', $('q').value.trim());
}
// the small menus of the header open next to their button
for (const [menu, button] of [
  ['extratabs', 'moretabs'],
  ['mine', 'account'],
]) {
  $(menu).ontoggle = (e) => {
    if (e.newState !== 'open') return;
    const at = $(button).getBoundingClientRect(),
      { offsetWidth: width, offsetHeight: height } = $(menu);
    // the tabs of phones are at the bottom
    const top = at.bottom + height + 14 > innerHeight ? at.top - height - 8 : at.bottom + 6;
    $(menu).style.left = Math.max(8, Math.min(at.left, innerWidth - width - 8)) + 'px';
    $(menu).style.top = Math.max(8, top) + 'px';
  };
  $(menu).onclick = (e) => e.target.closest('button') && $(menu).hidePopover();
  // its button is somewhere else after that
  addEventListener('resize', () => $(menu).hidePopover());
}
function glide() {
  $('moretabs').hidden = !$('extratabs').querySelector('button:not([hidden])');
  // the name leaves the header when only a part of it would fit
  const brand = document.querySelector('.brand');
  brand.classList.remove('short');
  brand.classList.toggle('short', brand.lastChild.scrollWidth > brand.lastChild.clientWidth);
  const on = $('extratabs').querySelector('.on') ? $('moretabs') : $('tabs').querySelector('.on');
  $('glide').style.width = on.offsetWidth + 'px';
  $('glide').style.transform = `translateX(${on.offsetLeft}px)`;
}
// also when a scrollbar comes or goes
new ResizeObserver(glide).observe(document.querySelector('header'));
document.fonts?.ready.then(glide);
const tabButtons = [...$('tabs').querySelectorAll('[data-f]')];
for (const b of tabButtons)
  b.onclick = () => {
    scrollTo({ top: 0, behavior: filter === b.dataset.f ? 'smooth' : 'instant' });
    filter = b.dataset.f;
    for (const o of tabButtons) o.classList.toggle('on', o === b);
    const extra = $('extratabs').contains(b);
    $('moretabs').classList.toggle('on', extra);
    $('morename').textContent = extra ? b.textContent.trim() : 'More';
    glide();
    draw();
    tellPlugins('entered', filter);
  };
$('q').oninput = () => (openTab()?.search ? openTab().search() : draw());
for (const id of ['sort', 'ready']) $(id).onchange = draw;
$('genre').onchange = () => {
  pickedGenre = $('genre').value;
  draw();
};
$('nojelly').checked = store.get('hide-jellyfin') === 'yes';
$('nojelly').onchange = () => {
  store.set('hide-jellyfin', $('nojelly').checked ? 'yes' : 'no');
  draw();
};
$('dlg').oncancel = (e) => {
  e.preventDefault();
  closeSheet();
};
$('dlg').onclick = (e) => {
  if (e.target === $('dlg')) closeSheet();
};

function group(items) {
  const groups = new Map();
  for (const f of items) {
    if (!groups.has(f.key))
      groups.set(f.key, {
        key: f.key,
        title: f.title,
        year: f.year,
        kind: f.season === null ? 'movie' : 'tv',
        poster: f.poster,
        server: f.server,
        anime: false,
        korean: false,
        genres: [],
        added: 0,
        files: [],
      });
    const g = groups.get(f.key);
    g.files.push(f);
    g.anime ||= !!f.anime && plugins.has('anime');
    g.korean ||= !!f.korean && keepsApart('korean');
    if (!g.genres.length) g.genres = f.genres || [];
    g.added = Math.max(g.added, f.added);
  }
  for (const g of groups.values())
    g.files.sort((a, b) => a.season - b.season || a.episode - b.episode || a.file.localeCompare(b.file));
  return [...groups.values()];
}

let both = [],
  madeFrom = [];
function everything() {
  if (madeFrom[0] !== titles || madeFrom[1] !== jelly.titles) {
    madeFrom = [titles, jelly.titles];
    both = [...titles, ...jelly.titles];
  }
  return both;
}
async function route() {
  if (askPlugins('route', location.hash)) return;
  const [, kind, url] = location.hash.match(/^#(watch|original|jellyfin)\/(.+)/) || [];
  const isHere = () => everything().some((t) => t.files.some((f) => f.url === url));
  if (kind === 'jellyfin' && !isHere()) await Promise.allSettled(tellPlugins('load', url));
  for (const t of everything())
    for (const f of t.files)
      if (f.url === url && (f.converted || playable(f)))
        return play(t, f, !f.converted || (kind === 'original' && playable(f)));
  if (now) {
    const t = now.title;
    party.leave();
    playerStop();
    $('player').close();
    draw();
    if (askPlugins('reopen', t)) return;
    open(everything().find((n) => n.key === t.key) || t);
  }
}
addEventListener('hashchange', route);

let loaded = '',
  firstLoad = true;
async function load() {
  const r = await ask('library.json', { cache: 'no-cache' }); // only sent again when it changed
  if (r.status === 401) {
    signIn();
    return;
  }
  if (!r.ok) throw new Error();
  const text = await r.text();
  if (text === loaded) return 0;
  const items = JSON.parse(text),
    known = new Set(titles.flatMap((t) => t.files.map((f) => f.file)));
  loaded = text;
  titles = group(items);
  draw();
  const t = everything().find((t) => t.key === shownTitle);
  if ($('dlg').open && t) open(t);
  return items.filter((f) => !known.has(f.file)).length;
}
$('admin').hidden = !isAdmin;
$('admin').onclick = () => (location = hosted ? 'admin.php' : home + 'admin');
$('signout').action = hosted ? 'logout.php' : home + 'logout';
$('signout').onsubmit = async (e) => {
  if (!hosted) return;
  e.preventDefault();
  await ask('logout', { method: 'POST' }).catch(() => {});
  $('signout').submit();
};
// looks for new files, and for the host itself while it is off
async function refreshAll() {
  if (openTab()?.reload) return openTab().reload();
  const wasOffline = offline;
  const r = await ask('web/refresh', { method: 'POST', headers: { 'X-Media': '1' }, body: '{}' }).catch(
    () => ({}),
  );
  if (r.status === 401) return signIn();
  const added = await load().catch(() => null);
  if (r.ok) setStatus(await r.json());
  await Promise.allSettled(tellPlugins('refresh', !!r.ok));
  if (added === null) return toast(offline ? 'The host is still offline' : 'Could not refresh. Try again.');
  if (wasOffline) return toast('The host is back online');
  toast(added ? `${added} new file${added === 1 ? '' : 's'}` : 'Up to date');
}
$('refresh').onclick = async () => {
  const b = $('refresh');
  b.disabled = true;
  b.classList.add('busy');
  await refreshAll().catch(() => toast('Could not refresh. Try again.'));
  b.disabled = false;
  b.classList.remove('busy');
};
if (hosted)
  for (const b of $('extratabs').querySelectorAll('[data-f]')) b.hidden = !ownTabs.includes(b.dataset.f);
glide();
draw();
load()
  .finally(() => {
    firstLoad = false;
    draw();
  })
  .then(checkStatus)
  .catch(() => {})
  .then(route)
  .then(() => tellPlugins('load'))
  .catch(() => {});
