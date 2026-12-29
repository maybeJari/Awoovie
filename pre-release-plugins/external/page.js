// the External tab, films that stream from other websites
const external = { items: [], next: '', run: 0, busy: false, message: '', failed: [], dry: 0 };
const SOURCES = {
  blender: {
    name: 'Blender Studio',
    url: 'https://studio.blender.org/films/',
    kinds: ['modern', 'cartoons'],
  },
  archive: {
    name: 'Internet Archive',
    url: 'https://archive.org',
    kinds: ['movies', 'tv', 'cartoons', 'silent', 'scifi', 'noir', 'comedy', 'documentary', 'news'],
  },
  commons: {
    name: 'Wikimedia Commons',
    url: 'https://commons.wikimedia.org',
    kinds: ['modern', 'movies', 'tv', 'cartoons', 'anime', 'silent', 'documentary'],
  },
  wellcome: { name: 'Wellcome Collection', url: 'https://wellcomecollection.org', kinds: ['documentary'] },
  nasa: { name: 'NASA', url: 'https://images.nasa.gov', kinds: ['space'] },
};
const KINDS = {
  modern: 'Newer Films',
  movies: 'Classic Movies',
  tv: 'Series and Serials',
  cartoons: 'Cartoons',
  anime: 'Anime',
  silent: 'Silent Films',
  scifi: 'Sci-Fi and Horror',
  noir: 'Film Noir',
  comedy: 'Comedy',
  documentary: 'Documentaries',
  news: 'Newsreels',
  space: 'Space',
};
function fillFilters() {
  const kind = $('kind').value,
    origin = $('origin').value;
  const fill = (id, first, entries, value) => {
    $(id).replaceChildren(
      el('option', { value: '', textContent: first }),
      ...entries.map(([k, t]) => el('option', { value: k, textContent: t })),
    );
    $(id).value = value;
  };
  fill(
    'kind',
    'All Categories',
    Object.entries(KINDS).filter(([k]) => !origin || SOURCES[origin].kinds.includes(k)),
    kind,
  );
  fill(
    'origin',
    'All Sources',
    Object.entries(SOURCES)
      .filter(([, s]) => !kind || s.kinds.includes(kind))
      .map(([k, s]) => [k, s.name]),
    origin,
  );
}
fillFilters();
$('sites').append(
  ...Object.values(SOURCES).flatMap((s, i, all) => [
    i ? (i === all.length - 1 ? ' and ' : ', ') : '',
    el('a', { href: s.url, target: '_blank', rel: 'noopener', textContent: s.name }),
  ]),
);
async function askExternal(params) {
  const path = 'web/plugin/external/films?' + new URLSearchParams(params);
  if (!hosted) return readExternal(await ask(path));
  const r = offline ? null : await ask(path).catch(() => null);
  if (r) return readExternal(r);
  const own = async (query) => readExternal(await fetch('api/external.php?' + new URLSearchParams(query)));
  if (params.id) return own(params);
  // the hosted website asks one source at a time
  const { kind, source, next } = params,
    cursors = next ? JSON.parse(next) : null;
  const keys = Object.keys(SOURCES).filter(
    (k) =>
      (!source || k === source) && (!kind || SOURCES[k].kinds.includes(kind)) && (!cursors || k in cursors),
  );
  const answers = await Promise.allSettled(
    keys.map((k) => own({ q: params.q, kind, source: k, next: JSON.stringify(cursors?.[k] ?? null) })),
  );
  const items = [],
    failed = [],
    following = {},
    lists = [];
  answers.forEach((a, i) => {
    if (a.status === 'rejected') {
      failed.push(SOURCES[keys[i]].name);
      following[keys[i]] = cursors?.[keys[i]] ?? null;
      return;
    }
    lists.push(a.value.items);
    if (a.value.next) following[keys[i]] = a.value.next;
  });
  if (!lists.length) throw answers[0].reason;
  for (let i = 0; i < Math.max(...lists.map((l) => l.length)); i++)
    for (const list of lists) if (list[i]) items.push(list[i]);
  return { items, failed, next: Object.keys(following).length ? JSON.stringify(following) : '' };
}
async function readExternal(r) {
  if (r.status === 401) signIn();
  const out = await r.json().catch(() => ({}));
  if (!r.ok || !out)
    throw new Error(out?.error || 'This source is not answering right now. Try again in a moment.');
  return out;
}
async function findExternal(fresh) {
  if (fresh) Object.assign(external, { items: [], next: '', failed: [] });
  const run = ++external.run,
    before = external.items.length;
  Object.assign(external, { busy: true, message: '', query: $('q').value });
  draw();
  try {
    const out = await askExternal({
      q: $('q').value.trim(),
      kind: $('kind').value,
      source: $('origin').value,
      next: external.next,
    });
    if (run !== external.run) return;
    const have = new Set(external.items.map((i) => i.source + i.id));
    external.items.push(...out.items.filter((i) => !have.has(i.source + i.id)));
    external.failed = out.failed;
    external.next = out.next;
  } catch (e) {
    if (run !== external.run) return;
    external.message = e.message;
  }
  external.busy = false;
  external.dry = fresh || external.items.length > before ? 0 : external.dry + 1;
  draw();
  moreSoon.unobserve($('more'));
  moreSoon.observe($('more'));
}
// loads the next films before you reach the end, unless a source keeps coming back empty
const moreSoon = new IntersectionObserver(
  ([seen]) => {
    if (!seen.isIntersecting || filter !== 'external' || external.busy) return;
    if (external.next && !external.message && external.dry < 3) findExternal(false);
  },
  { rootMargin: '1500px' },
);
function externalTitle(item) {
  const files = item.files.map((f) => ({
    file: `${item.site}/${item.id}/${f.name}`,
    part: !item.versions && item.files.length > 1,
    hash: `external/${item.source}/${encodeURIComponent(item.id)}/${encodeURIComponent(f.name)}`,
    name: f.name,
    url: f.url,
    size: f.size,
    length: f.length,
    season: null,
    episode: null,
    converted: true,
    subs: [],
  }));
  return { title: item.title, external: item, files };
}
function openExternal(item) {
  shownTitle = null;
  const d = $('dlg'),
    t = externalTitle(item);
  const minutes = (s) => (s ? `${Math.max(1, Math.round(s / 60))} min · ` : '');
  d.replaceChildren(
    heading(
      item.title,
      item.poster || external.items.find((i) => i.id === item.id && i.source === item.source)?.poster || null,
      item.year,
    ),
    el(
      'div',
      { className: 'notice', style: 'margin:0 0 12px' },
      `External file from ${['nasa', 'commons', 'blender'].includes(item.source) ? '' : 'the '}${item.sourceName}, not from this server. `,
      el('a', {
        href: item.page,
        target: '_blank',
        rel: 'noopener',
        textContent: `View on ${item.site}`,
      }),
    ),
    ...(item.about ? [el('p', { className: 'meta', textContent: item.about })] : []),
    ...(/^https?:/.test(item.license)
      ? [
          el('a', {
            className: 'outside',
            href: item.license,
            target: '_blank',
            rel: 'noopener',
            textContent: item.rights ? `License: ${item.rights}` : 'License',
          }),
        ]
      : item.rights
        ? [el('p', { className: 'meta', textContent: item.rights })]
        : []),
    ...t.files.map((f) => {
      const seen = progress(f);
      return el(
        'div',
        { className: 'row' },
        el(
          'div',
          {},
          el('span', { textContent: f.name }),
          el('div', {
            className: 'meta',
            textContent: [
              f.length && minutes(f.length).slice(0, -3),
              f.size && gb(f.size),
              /\.(webm|ogv)$/i.test(f.name) && 'WebM, may not play in VRChat',
            ]
              .filter(Boolean)
              .join(' · '),
          }),
          ...(seen
            ? [el('div', { className: 'seen' }, el('i', { style: `width:${Math.round(seen * 100)}%` }))]
            : []),
        ),
        el('button', {
          className: 'primary',
          textContent: seen > 0.01 && seen < 0.95 ? 'Continue' : 'Watch',
          onclick: () => go(f.hash),
        }),
        copyButton('Copy Video Link', f.url),
      );
    }),
    ...(t.files.length
      ? []
      : [el('p', { className: 'empty', textContent: 'No playable video in this item.' })]),
  );
  showSheet();
  d.scrollTop = 0;
}
async function showExternal(source, id, card) {
  card?.classList.add('busy');
  showLoading('Loading Film…');
  try {
    const item = await askExternal({ source, id });
    grow(card, () => openExternal(item));
  } catch (e) {
    toast(e.message);
  }
  showLoading('');
  card?.classList.remove('busy');
}
async function playExternal(source, id, name) {
  try {
    const t = externalTitle(await askExternal({ source, id })),
      f = t.files.find((f) => f.name === name);
    if (!f) throw new Error('That file is no longer available');
    party.leave();
    play(t, f);
    if (f.part) $('ptitle').textContent += ` · ${t.files.indexOf(f) + 1}/${t.files.length}`;
    $('ptitle').textContent += ` · from ${t.external.site}`;
  } catch (e) {
    toast(e.message);
  }
}
function drawExternal() {
  fillGrid(
    external.items.map((i) => ({
      key: 'x' + i.source + i.id,
      sig: i.title,
      make: () => {
        const art = poster(i.poster, i.title);
        art.append(el('span', { className: 'badge', textContent: SOURCES[i.source].name }));
        const card = el(
          'button',
          { className: 'card', onclick: () => showExternal(i.source, i.id, card) },
          art,
          el('div', { className: 'name', textContent: i.title, title: i.title }),
          el('div', { className: 'meta', textContent: i.year || '' }),
        );
        card.menu = () => [['Details', () => showExternal(i.source, i.id, card)], [''], ...pageMenu()];
        return card;
      },
    })),
  );
  $('count').textContent = external.items.length ? `${external.items.length} Shown` : '';
  showLoading(external.busy && !external.items.length ? 'Loading Films…' : '');
  $('empty').hidden = external.busy || (!external.message && external.items.length > 0);
  $('empty').textContent = external.message || 'Nothing found.';
  $('sourcefail').hidden = external.busy || !external.failed.length;
  $('sourcefail').textContent = `Not answering right now: ${external.failed.join(', ')}.`;
  const more = external.items.length > 0 && (external.busy || external.next);
  $('more').hidden = !more && !(external.message && external.next);
  $('more').disabled = external.busy;
  $('more').textContent = external.busy ? 'Loading More…' : external.message ? 'Try Again' : 'Load More';
}

// one goes above the titles, the other below them
$('sourcefail').before($('notice'));
$('further').after($('more').parentElement);
let typing;
$('kind').onchange = $('origin').onchange = () => {
  fillFilters();
  findExternal(true);
};
$('more').onclick = () => findExternal(false);

addPlugin(pluginId, {
  controls: ['kind', 'origin'],
  extras: ['notice', 'more'],
  draw: drawExternal,
  entered: () => {
    if (filter === pluginId && external.query !== $('q').value) findExternal(true);
  },
  search() {
    clearTimeout(typing);
    typing = setTimeout(() => findExternal(true), 500);
  },
  reload: () => findExternal(true),
  route(hash) {
    const [, source, id, name] = hash.match(/^#external\/([a-z]+)\/([^/]+)\/(.+)/) || [];
    if (!source) return false;
    playExternal(source, decodeURIComponent(id), decodeURIComponent(name));
    return true;
  },
  reopen(t) {
    if (t.external) openExternal(t.external);
    return !!t.external;
  },
});
