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
// how many episodes and how long they are, or the year and length of a movie
function aboutTitle(t) {
  const known = t.files.map((f) => f.length || 0).filter(Boolean);
  if (t.kind !== 'tv') return [t.year || 'Movie', lasts(Math.max(0, ...known))].filter(Boolean).join(' · ');
  const count = `${t.files.length} Episode${t.files.length === 1 ? '' : 's'}`;
  if (!known.length) return count;
  known.sort((a, b) => a - b);
  // the middle one, so a long finale does not count for all of them
  return `${count} · ${lasts(known[Math.floor(known.length / 2)])}${t.files.length > 1 ? ' Each' : ''}`;
}
function open(t) {
  shownTitle = t.key;
  const d = $('dlg'),
    at = d.scrollTop;
  const waiting = t.files.filter((f) => !f.server && !f.converted && !f.download && !active(jobOf(f)));
  d.replaceChildren(
    heading(
      t.title,
      t.poster,
      aboutTitle(t),
      ...(status.canConvert && waiting.length > 1
        ? [
            el('button', {
              textContent: `Convert All (${waiting.length})`,
              onclick: () => send('convert', waiting),
            }),
          ]
        : []),
    ),
    ...t.files.map(row),
  );
  showSheet();
  d.scrollTop = at;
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
function row(f) {
  if (f.server) return jellyfinRow(f);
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
    if (f.days) line(`Deleted in ${f.days} Day${f.days === 1 ? '' : 's'} If Not Opened`);
    if (f.source) line(`Original: ${gb(f.source.bytes)}, ${aboutLine(f.source)}`);
    if (seen) bar(seen);
    return el(
      'div',
      { className: 'row' },
      info,
      el('button', { className: 'primary', textContent: resume, onclick: () => watch(f) }),
      copyButton('Copy VRChat Link', fileUrl(f)),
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
  if (f.source) line(`Original: ${aboutLine(f.source)}`);
  const ready = f.source && status.transcode;
  if (ready) line('Plays in VRChat Without Converting First.', 'good');
  if (job?.state === 'running') bar(job.progress / 100);
  else if (seen) bar(seen);
  const action =
    !status.canConvert || job?.state === 'done'
      ? []
      : active(job)
        ? [el('button', { textContent: 'Cancel', onclick: () => send('cancel', [f]) })]
        : [
            el('button', {
              className: 'primary',
              textContent: job?.state === 'error' ? 'Try Again' : 'Convert',
              onclick: () => send('convert', [f]),
            }),
          ];
  return el('div', { className: 'row' }, info, ...action, ...(ready ? [copyStream(f)] : []), ...original);
}
async function send(action, files) {
  const r = await ask('web/' + action, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ ids: files.map((f) => f.url) }),
  });
  if (r.status === 401) signIn();
  const out = await r.json();
  if (r.ok) setStatus(out);
  else toast(out.error);
}
function setStatus(s) {
  const before = JSON.stringify(status);
  status = s;
  $('tabs').querySelector('[data-f=external]').hidden = !s.external;
  $('tabs').querySelector('[data-f=jellyfin]').hidden = !s.jellyfin;
  $('tabs').querySelector('[data-f=music]').hidden = !s.music;
  $('tabs').querySelector('[data-f=books]').hidden = !s.books;
  $('admin').hidden = !s.admin && !isAdmin;
  $('whoami').textContent = s.user;
  $('password').hidden = s.admin; // the main account does that in the app
  glide();
  syncPlaces(s.user, s.places);
  if (JSON.stringify(s) === before) return;
  drawRooms(s.rooms);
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

const cards = new Map(),
  labels = new Map();
// long lists are drawn piece by piece while scrolling
const PIECE = 120;
let drawnFor = '',
  fits = PIECE;
function fillGrid(entries, all = entries.length) {
  const place = [
    filter,
    $('q').value,
    $('server').value,
    $('type').value,
    $('animetype').value,
    $('musicview').value,
    $('musicfrom').value,
    $('bookview').value,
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
// what the tabs and type lists show, anime has its own place
const TYPES = {
  movie: (t) => t.kind === 'movie' && !t.anime,
  tv: (t) => t.kind === 'tv' && !t.anime,
  anime: (t) => t.anime,
  'anime-movie': (t) => t.kind === 'movie' && t.anime,
  'anime-tv': (t) => t.kind === 'tv' && t.anime,
};
// the original works in VRChat too, the server or the jellyfin converts it while it plays
function playsLive(f) {
  if (f.download) return false;
  const { type, video: picture, tenbit, audio: sound } = f.source || {};
  const plain = type === '.mp4' && picture === 'h264' && !tenbit && ['aac', 'mp3', ''].includes(sound);
  if (f.server) return !!f.link || plain || convertersOf(f).length > 0;
  return !!f.source && status.transcode;
}
function draw() {
  const outside = filter === 'external',
    shared = filter === 'jellyfin',
    mixed = filter === 'all',
    noJelly = mixed && $('nojelly').checked,
    onlyShared = mixed && !noJelly && offline && jelly.offline && jelly.titles.length > 0,
    blank = offline && !onlyShared && !(hosted && ownTabs.includes(filter));
  showSign(blank && 'hostoff', 'Host Server is Offline');
  drawResume();
  $('wishrow').hidden = true;
  for (const id of ['ready', 'sort']) $(id).hidden = outside || blank;
  if (mixed) $('ready').hidden = true;
  $('hidejelly').hidden = !mixed || !jelly.titles.length;
  for (const id of ['kind', 'origin', 'notice']) $(id).hidden = !outside || blank;
  for (const id of ['server', 'type', 'manage']) $(id).hidden = !shared || blank;
  $('animetype').hidden = filter !== 'anime' || blank;
  $('musicview').hidden = filter !== 'music' || blank;
  $('musicfrom').hidden = true;
  $('bookview').hidden = filter !== 'books' || blank;
  if (['music', 'books'].includes(filter)) $('ready').hidden = $('sort').hidden = true;
  $('playall').hidden = $('shuffleall').hidden = true;
  $('grid').classList.remove('songs');
  if (shared || onlyShared) $('ready').hidden = true;
  $('grid').hidden = blank;
  $('sourcefail').hidden = true;
  if (blank) {
    showLoading('');
    $('more').hidden = true;
    $('count').textContent = '';
    $('empty').hidden = true;
    return;
  }
  if (outside) return drawExternal();
  $('more').hidden = true;
  if (filter === 'music') return drawMusic();
  if (filter === 'books') return drawBooks();
  $('empty').textContent = (shared && !jelly.titles.length && restingNote()) || 'Nothing found.';
  const named = (is) => (shared ? jelly.servers.filter(is).map((s) => s.name) : []).join(', ');
  const down = named((s) => s.error),
    reading = named((s) => s.reading);
  const notes = [
    down && `Not answering right now: ${down}.`,
    jelly.titles.length && reading && `Still loading: ${reading}.`,
    jelly.titles.length && shared && restingNote(),
    onlyShared && 'Only Jellyfins that work without the host are shown.',
  ].filter(Boolean);
  $('sourcefail').hidden = !notes.length;
  $('sourcefail').textContent = notes.join(' ');
  let waiting = '';
  if (shared && jelly.busy) waiting = 'Loading Jellyfins…';
  else if (shared && reading && !jelly.titles.length) waiting = `Loading Movies and Series From ${reading}…`;
  else if (!shared && firstLoad) waiting = 'Loading Movies and Series…';
  showLoading(waiting);
  const q = $('q').value.trim().toLowerCase();
  const kind = shared ? $('type').value : filter === 'anime' ? $('animetype').value : filter,
    server = $('server').value;
  const state = shared || mixed ? '' : $('ready').value;
  const list = shared || onlyShared ? jelly.titles : mixed && !noJelly ? everything() : titles;
  const shown = list.filter(
    (t) =>
      (!TYPES[kind] || TYPES[kind](t)) &&
      (!shared || !server || t.server === server) &&
      (!state || (!t.server && t.files.some((f) => f.converted === (state === 'yes')))) &&
      (t.title + ' ' + t.files.map((f) => f.name || f.file).join(' ')).toLowerCase().includes(q),
  );
  shown.sort(
    $('sort').value === 'new'
      ? (a, b) => b.added - a.added
      : (a, b) => a.title.localeCompare(b.title, undefined, { numeric: true }),
  );
  fillGrid(
    shown
      .slice(0, fits)
      .map((t) => {
        const running =
          t.files.map(jobOf).find((j) => j?.state === 'running') || t.files.map(jobOf).find(active);
        const loading =
          t.files.map((f) => f.download).find((d) => d?.active) ||
          (t.files.every((f) => f.download) && t.files[0].download);
        const badge = running
          ? running.state === 'running'
            ? `${running.stage || 'Starting'} ${running.progress}%`
            : 'Waiting'
          : loading
            ? (loading.active ? 'Downloading' : 'Not Finished') +
              (loading.percent === null || t.files.length > 1 ? '' : ` ${loading.percent}%`)
            : t.server
              ? jelly.servers.find((s) => s.id === t.server)?.name || ''
              : t.files.some((f) => f.converted && (f.subs.length || f.burned))
                ? 'CC'
                : '';
        const ready = t.files.filter((f) => f.converted).length,
          live = t.files.filter(playsLive).length;
        const meta = aboutTitle(t);
        return {
          key: t.key,
          sig: JSON.stringify([t.title, t.poster, meta]),
          badge,
          ready,
          live,
          all: t.files.length,
          make: () => {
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
          },
        };
      })
      .map((e) => {
        labels.set(e.key, e);
        return e;
      }),
    shown.length,
  );
  for (const t of shown.slice(0, fits)) {
    const { node } = cards.get(t.key),
      e = labels.get(t.key);
    node.badge.textContent = e.badge;
    node.badge.hidden = !e.badge;
    node.check.hidden = !e.ready;
    node.check.title = e.all > 1 ? `${e.ready} of ${e.all} Converted` : 'Converted';
    node.live.hidden = !e.live;
    node.live.title =
      (e.all > 1 ? `${e.live} of ${e.all} Play` : 'Plays') + ' in VRChat Without Converting First';
  }
  $('count').textContent = waiting ? '' : `${shown.length} Title${shown.length === 1 ? '' : 's'}`;
  const noAnime = filter === 'anime' && !waiting && !titles.some((t) => t.anime);
  if (noAnime) showSign('star', 'No Anime Yet');
  const noJellyfin = shared && !waiting && !jelly.servers.length;
  if (noJellyfin) showSign('people', 'Nobody has shared a Jellyfin with you yet.', true);
  $('empty').hidden = shown.length > 0 || !!waiting || noAnime || noJellyfin;
  $('wishrow').hidden = $('empty').hidden || !q || shared || offline;
  $('wishthis').textContent = `Request “${$('q').value.trim()}”`;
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
glide();
addEventListener('resize', glide);
document.fonts?.ready.then(glide);
const tabButtons = $('tabs').querySelectorAll('[data-f]');
for (const b of tabButtons)
  b.onclick = () => {
    scrollTo({ top: 0, behavior: filter === b.dataset.f ? 'smooth' : 'instant' });
    filter = b.dataset.f;
    for (const o of tabButtons) o.classList.toggle('on', o === b);
    const extra = $('extratabs').contains(b);
    $('moretabs').classList.toggle('on', extra);
    $('morename').textContent = extra ? b.textContent.trim() : 'More';
    glide();
    const q = $('q').value;
    if (filter === 'external' && external.query !== q) findExternal(true);
    else draw();
    if (filter === 'music') loadMusic();
    if (filter === 'books') loadBooks();
    if (showsJellyfin())
      loadJellyfin().catch(() => offline || filter === 'all' || toast('Could not load. Try again.'));
  };
let typing;
$('q').oninput = () => {
  if (filter !== 'external') return draw();
  clearTimeout(typing);
  typing = setTimeout(() => findExternal(true), 500);
};
$('kind').onchange = $('origin').onchange = () => {
  fillFilters();
  findExternal(true);
};
$('more').onclick = () => findExternal(false);
for (const id of ['sort', 'ready', 'server', 'type', 'animetype']) $(id).onchange = draw;
// these stay as they were the next time
for (const id of ['musicview', 'bookview']) {
  const last = store.get(id);
  if ([...$(id).options].some((o) => o.value === last)) $(id).value = last;
}
for (const id of ['musicview', 'musicfrom', 'bookview'])
  $(id).onchange = () => {
    store.set(id, $(id).value);
    draw();
  };
$('nojelly').checked = store.get('hide-jellyfin') === 'yes';
$('nojelly').onchange = () => {
  store.set('hide-jellyfin', $('nojelly').checked ? 'yes' : 'no');
  draw();
};
$('manage').onclick = openJellyfins;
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
        added: 0,
        files: [],
      });
    const g = groups.get(f.key);
    g.files.push(f);
    g.anime ||= !!f.anime;
    g.added = Math.max(g.added, f.added);
  }
  for (const g of groups.values())
    g.files.sort((a, b) => a.season - b.season || a.episode - b.episode || a.file.localeCompare(b.file));
  return [...groups.values()];
}

const everything = () => [...titles, ...jelly.titles];
async function route() {
  const party = location.hash.match(/^#together\/(\w+)$/);
  if (party) return joinRoom(party[1]);
  const outside = location.hash.match(/^#external\/([a-z]+)\/([^/]+)\/(.+)/);
  if (outside)
    return playExternal(outside[1], decodeURIComponent(outside[2]), decodeURIComponent(outside[3]));
  const [, kind, url] = location.hash.match(/^#(watch|original|jellyfin)\/(.+)/) || [];
  if (kind === 'jellyfin' && !jelly.titles.length) await loadJellyfin().catch(() => {});
  for (const t of everything())
    for (const f of t.files)
      if (f.url === url && (f.converted || playable(f)))
        return play(t, f, !f.converted || (kind === 'original' && playable(f)));
  if (now) {
    const t = now.title;
    leaveRoom();
    playerStop();
    $('player').close();
    draw();
    if (t.external) return openExternal(t.external);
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
$('iptv').onclick = async () => {
  const r = await (hosted ? fetch('iptv.php?details') : ask('web/iptv')).catch(() => ({}));
  if (r.status === 401) signIn();
  if (!r.ok) return toast(offline ? 'Host Server is Offline' : 'Could not open this. Try again.');
  const { user, key } = await r.json();
  if (!key) return toast('Your IPTV details are ready when the host is back online');
  const address = hosted ? location.origin : home.slice(0, -1),
    entry = (label, value) =>
      el(
        'div',
        { className: 'row' },
        el(
          'div',
          {},
          el('span', { textContent: label }),
          el('div', { className: 'meta code', textContent: value }),
        ),
        copyButton('Copy', value, false, true),
      );
  shownTitle = null;
  $('dlg').replaceChildren(
    heading('IPTV'),
    el('p', {
      className: 'meta',
      textContent:
        'For IPTV apps and VLC. Use the playlist link, or the three Xtream Codes fields if the app asks for them.',
    }),
    entry('Playlist Link (M3U)', `${address}/iptv/${user}/${key}/list.m3u`),
    entry('Xtream Server', address),
    entry('Xtream Username', user),
    entry('Xtream Password', key),
    el('p', {
      className: 'meta',
      textContent:
        'Keep these private. Anyone who has them can watch everything here until you change your password.',
    }),
  );
  showSheet();
};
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
  if (filter === 'external') return findExternal(true);
  const wasOffline = offline;
  const r = await ask('web/refresh', { method: 'POST', headers: { 'X-Media': '1' }, body: '{}' }).catch(
    () => ({}),
  );
  if (r.status === 401) return signIn();
  const added = await load().catch(() => null);
  if (r.ok) setStatus(await r.json());
  await loadJellyfin().catch(() => {});
  if (filter === 'music' || playingSong()) {
    await new Promise((done) => setTimeout(done, r.ok ? 1200 : 0)); // the music folder is read in the background
    await loadMusic();
  }
  if (filter === 'books') {
    await new Promise((done) => setTimeout(done, r.ok ? 1200 : 0));
    await loadBooks();
  }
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
  for (const tab of ['external', 'jellyfin', 'music'])
    $('tabs').querySelector(`[data-f=${tab}]`).hidden = !ownTabs.includes(tab);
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
  .then(loadJellyfin)
  .catch(() => {});
