// the Books tab and the reader
const books = { list: [], own: [], shared: [], text: '', mark: '', loading: true };
let placeTimer = 0;
const reading = { book: null, parts: [], at: 0, turn: 0 };
const bookPlace = (b) => JSON.parse(store.get('book:' + b.id) || '{"at":0,"part":0,"done":0}');
const mb = (n) => (n < 1e6 ? '<1 MB' : n < 1e9 ? `${Math.round(n / 1e6)} MB` : gb(n));

async function loadBooks() {
  // our own books folder, and what people share from their Jellyfins
  const [own, shared] = await Promise.all([
    ask('books.json', { cache: 'no-cache' }).catch(() => ({})),
    ask('web/jellyfin/books?have=' + books.mark, { cache: 'no-store' }).catch(() => ({})),
  ]);
  if (own.status === 401) return signIn();
  if (!own.ok && !books.loading && own.status !== 404) return;
  const text = own.ok ? await own.text() : '[]';
  const news = shared.ok && shared.status !== 204 ? await shared.json() : null;
  // sharing is turned off
  const off = shared.status === 404 && books.mark;
  if (!books.loading && !news && !off && text === books.text) return;
  if (news || off) Object.assign(books, { mark: news?.mark || '', shared: news?.books || [] });
  Object.assign(books, { loading: false, text, own: JSON.parse(text) });
  books.list = [...books.own, ...books.shared];
  if (filter === 'books') draw();
}
setInterval(() => {
  if (!document.hidden && filter === 'books') loadBooks();
}, 30000);

// the same book in several formats is one card, numbered parts of a series are not
function bookGroups(list) {
  const name = (b) => `${b.author}|${b.title}`.toLowerCase(),
    numbers = new Map(),
    found = new Map();
  for (const b of list) if (b.number) numbers.set(name(b), (numbers.get(name(b)) || new Set()).add(b.number));
  for (const b of list) {
    const key = name(b) + (numbers.get(name(b))?.size > 1 ? `|${b.number}` : '');
    if (!found.has(key)) found.set(key, { ...b, key: 'book' + key, files: [] });
    const g = found.get(key);
    g.files.push(b);
    for (const k of ['cover', 'series', 'number', 'year']) g[k] ||= b[k];
    if (!g.genres?.length) g.genres = b.genres;
    g.added = Math.max(g.added, b.added);
  }
  return [...found.values()];
}
const isComic = (b) => ['cbz', 'cbr'].includes(b.type);
const numbered = (b) => (b.series ? b.series + (b.number ? ` ${b.number}` : '') : '');
function drawBooks() {
  const view = $('bookview').value,
    words = $('q').value.toLowerCase().split(/\s+/).filter(Boolean);
  const here = hidesOthers() ? books.own : books.list;
  const shown = withGenre(bookGroups(here)).filter((b) => {
    if (view === 'started' && !b.files.some((f) => bookPlace(f).done > 0)) return false;
    const text = `${b.title} ${b.author} ${b.series}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
  const name = (a, b) => a.title.localeCompare(b.title, undefined, { numeric: true });
  const orders = {
    title: name,
    author: (a, b) => a.author.localeCompare(b.author) || a.number - b.number || name(a, b),
    series: (a, b) =>
      !a.series - !b.series || a.series.localeCompare(b.series) || a.number - b.number || name(a, b),
    new: (a, b) => b.added - a.added,
    started: name,
  };
  shown.sort(orders[view]);
  fillGrid(
    shown.map((b) => ({
      key: b.key,
      sig: JSON.stringify([b.cover, b.files.map((f) => [f.id, bookPlace(f).done])]),
      make: () => bookCard(b),
    })),
  );
  $('count').textContent = books.loading ? '' : `${shown.length} Book${shown.length === 1 ? '' : 's'}`;
  $('empty').hidden = books.loading || shown.length > 0 || !here.length;
  $('empty').textContent = 'Nothing found.';
  if (!books.loading && !here.length) showSign('book', 'No Books Yet');
  showLoading(books.loading ? 'Loading Books…' : '');
}
function bookCard(b) {
  const first = b.files.find((f) => bookPlace(f).done > 0) || b.files.find((f) => f.reads);
  const card = el(
    'button',
    { className: 'card', onclick: () => openBook(b) },
    poster(b.cover, b.title),
    el('div', { className: 'name', textContent: b.title, title: b.title }),
    el('div', { className: 'meta', textContent: b.author || numbered(b) || 'Unknown Author' }),
  );
  const done = first ? bookPlace(first).done : 0;
  if (done) card.firstChild.append(el('div', { className: 'seen' }, el('i', { style: `width:${done}%` })));
  card.menu = () => [
    [done ? 'Continue Reading' : 'Read', () => read(first), !!first],
    ['Details', () => openBook(b)],
    [''],
    ['Refresh', () => $('refresh').click()],
  ];
  return card;
}
function openBook(b) {
  shownTitle = null;
  const about = [b.author, numbered(b), b.year || ''].filter(Boolean).join(' · ');
  $('dlg').replaceChildren(
    heading(b.title, b.cover, about),
    ...b.files.map((f) => {
      const { done } = bookPlace(f);
      const info = el(
        'div',
        {},
        el('span', { textContent: f.type.toUpperCase() }),
        el('div', { className: 'meta', textContent: mb(f.size) + (done ? ` · ${done}% Read` : '') }),
      );
      const get = el('a', {
        className: 'button',
        textContent: 'Download',
        href: new URL(f.url, home).href,
        download: f.server ? `${f.title}.${f.type}` : '',
      });
      const open = el('button', {
        className: 'primary',
        textContent: done ? 'Continue' : 'Read',
        onclick: () => read(f),
      });
      return el('div', { className: 'row' }, info, ...(f.reads ? [open] : []), get);
    }),
  );
  showSheet();
}

// ---- the reader

async function read(b) {
  Object.assign(reading, { book: b, parts: [], at: 0 });
  $('reader-title').textContent = b.title;
  $('reader').className = { cbr: 'cbz' }[b.type] || b.type;
  $('page').replaceChildren();
  $('reader-place').textContent = '';
  $('reader-chapters').hidden = true;
  $('reader-note').textContent = 'Opening…';
  if (!$('reader').open) $('reader').showModal();
  $('page').focus({ preventScroll: true });
  if (!history.state?.reader) history.pushState({ ...history.state, reader: true }, '');
  reportBook('on');
  try {
    const { at, part } = bookPlace(b);
    if (b.type === 'pdf') return await openPdf(b, part);
    const r = await ask('web/plugin/books/' + b.id);
    if (!r.ok) throw new Error();
    const { parts } = await r.json();
    if (reading.book !== b) return;
    if (!parts.length) throw new Error();
    reading.parts = parts;
    fillChapters();
    await showPart(Math.min(at, parts.length - 1), part);
  } catch {
    if (reading.book === b)
      $('reader-note').textContent = offline ? 'Host Server is Offline' : 'This book could not be opened.';
  }
}
// all pages below each other, only the ones near the screen are drawn
async function openPdf(b, part) {
  const pdf = await import(new URL('pdf.js', location.href).href);
  pdf.GlobalWorkerOptions.workerSrc = new URL('pdf-worker.js', location.href).href;
  const doc = await pdf.getDocument({
    url: new URL(b.url, home).href,
    withCredentials: true,
    isEvalSupported: false,
    wasmUrl: new URL('./', location.href).href,
  }).promise;
  if (reading.book !== b) return doc.loadingTask.destroy();
  reading.pdf = doc;
  const first = (await doc.getPage(1)).getViewport({ scale: 1 });
  const sheets = Array.from({ length: doc.numPages }, () =>
    el('canvas', { className: 'sheet', style: `aspect-ratio:${first.width}/${first.height}` }),
  );
  const drawing = new Map();
  const drawSheet = async (canvas) => {
    if (drawing.has(canvas)) return;
    drawing.set(canvas, null);
    const page = await doc.getPage(sheets.indexOf(canvas) + 1),
      size = page.getViewport({ scale: 1 });
    canvas.style.aspectRatio = `${size.width}/${size.height}`;
    const sharp = Math.min(devicePixelRatio || 1, 2);
    const viewport = page.getViewport({ scale: (canvas.clientWidth * sharp) / size.width });
    if (!drawing.has(canvas)) return; // scrolled past already
    canvas.width = viewport.width;
    canvas.height = viewport.height;
    const task = page.render({ canvas, viewport });
    drawing.set(canvas, task);
    await task.promise;
  };
  const near = new IntersectionObserver(
    (seen) => {
      for (const { target, isIntersecting } of seen) {
        if (isIntersecting) drawSheet(target).catch(() => {});
        else if (drawing.has(target)) {
          // phones run out of memory when every page stays drawn
          drawing.get(target)?.cancel();
          drawing.delete(target);
          target.width = target.height = 0;
        }
      }
    },
    { root: $('page'), rootMargin: '150% 0px' },
  );
  reading.parts = [{ title: '' }];
  $('page').replaceChildren(...sheets);
  $('reader-note').textContent = '';
  $('page').scrollTop = part * ($('page').scrollHeight - $('page').clientHeight);
  sheets.forEach((s) => near.observe(s));
  reading.near = near;
  $('page').focus({ preventScroll: true });
  savePlace();
}
function fillChapters() {
  const named = reading.parts.map((p, i) => ({ ...p, i })).filter((p) => p.title);
  $('reader-chapters').replaceChildren(
    ...named.map((p) => el('option', { value: p.i, textContent: p.title })),
  );
  $('reader-chapters').hidden = named.length < 2;
}
const partUrl = (path) =>
  new URL(`web/plugin/books/${reading.book.id}/${path.split('/').map(encodeURIComponent).join('/')}`, home).href;

async function showPart(at, part = 0, target = '') {
  const b = reading.book,
    turn = ++reading.turn;
  let node;
  if (isComic(b)) {
    node = el('img', { src: partUrl(reading.parts[at].path), alt: `Page ${at + 1}` });
    // the next page is ready when it is needed
    if (reading.parts[at + 1]) new Image().src = partUrl(reading.parts[at + 1].path);
  } else {
    const { path } = reading.parts[at],
      r = await ask(partUrl(path));
    if (!r.ok) throw new Error();
    const text = await r.text();
    node =
      b.type === 'txt' ? el('div', { className: 'plain', textContent: text }) : await chapter(text, path);
  }
  if (reading.book !== b || reading.turn !== turn) return; // turned on in the meantime
  reading.at = at;
  $('page').replaceChildren(node);
  $('reader-note').textContent = '';
  const named = [...$('reader-chapters').options].filter((o) => Number(o.value) <= at).at(-1);
  if (named) $('reader-chapters').value = named.value;
  $('page').scrollTop = part * ($('page').scrollHeight - $('page').clientHeight);
  if (target) node.shadowRoot?.getElementById(target)?.scrollIntoView();
  $('page').focus({ preventScroll: true });
  savePlace();
}

// Only these are taken over from a book, so nothing in it can run or load from elsewhere
const BOOK_TAGS = new Set(
  (
    'h1 h2 h3 h4 h5 h6 p div span a em strong i b u s small sub sup br hr ul ol li dl dt dd table thead tbody ' +
    'tfoot tr td th caption blockquote pre code figure figcaption section article aside header footer nav cite ' +
    'q abbr ruby rt rp img'
  ).split(' '),
);
const BOOK_SKIPS = new Set(
  'script style iframe object embed form input button video audio link meta title head'.split(' '),
);
const inBook = (link, from) => {
  // the place of a file inside the book, a full address would lead out of it
  const url = new URL(link, 'book://x/' + from.split('/').map(encodeURIComponent).join('/'));
  return url.protocol === 'book:' && url.host === 'x' ? decodeURIComponent(url.pathname.slice(1)) : '';
};
function copyNodes(from, to, path) {
  for (const n of from.childNodes) {
    if (n.nodeType === 3 || n.nodeType === 4) to.append(n.data);
    if (n.nodeType !== 1) continue;
    const tag = n.localName.toLowerCase();
    if (BOOK_SKIPS.has(tag)) continue;
    // covers are often a picture inside a drawing
    const picture = tag === 'img' || tag === 'image';
    const e = document.createElement(picture ? 'img' : BOOK_TAGS.has(tag) ? tag : 'span');
    for (const name of ['class', 'id', 'title', 'lang', 'dir', 'colspan', 'rowspan', 'alt', 'start'])
      if (n.hasAttribute(name)) e.setAttribute(name, n.getAttribute(name));
    if (picture) {
      const link =
        n.getAttribute('src') ||
        n.getAttribute('href') ||
        n.getAttributeNS('http://www.w3.org/1999/xlink', 'href') ||
        n.getAttribute('xlink:href');
      const place = link && inBook(link, path);
      if (!place) continue;
      e.src = partUrl(place);
    }
    const href = tag === 'a' && n.getAttribute('href');
    if (href) followLink(e, href, path);
    copyNodes(n, e, path);
    to.append(e);
  }
}
function followLink(a, href, path) {
  if (/^https?:/i.test(href)) return Object.assign(a, { href, target: '_blank', rel: 'noopener noreferrer' });
  const [file, target = ''] = href.split('#'),
    place = file ? inBook(file, path) : path,
    at = reading.parts.findIndex((p) => p.path === place);
  if (at < 0) return;
  a.href = '#';
  a.onclick = (e) => {
    e.preventDefault();
    showPart(at, 0, decodeURIComponent(target)).catch(partFailed);
  };
}
async function chapter(text, path) {
  let page = new DOMParser().parseFromString(text, 'application/xhtml+xml');
  if (page.querySelector('parsererror')) page = new DOMParser().parseFromString(text, 'text/html');
  const holder = el('div', { className: 'chapter' }),
    inner = el('div', { className: 'text' });
  copyNodes(page.querySelector('body') || page.documentElement, inner, path);
  const styles = await Promise.all(
    [...page.querySelectorAll('link[rel~=stylesheet][href]')].slice(0, 6).map(async (l) => {
      const place = inBook(l.getAttribute('href'), path);
      const r = place && (await fetch(partUrl(place), { credentials: 'include' }).catch(() => null));
      return r?.ok ? r.text() : '';
    }),
  );
  // the book decides about italics and spacing, colors and sizes are up to the reader
  const own = [...styles, ...[...page.querySelectorAll('style')].map((s) => s.textContent)]
    .join('\n')
    .replace(/@import[^;]*;?/gi, '')
    .replace(/url\([^)]*\)/gi, 'none');
  holder
    .attachShadow({ mode: 'open' })
    .append(el('style', { textContent: own }), el('style', { textContent: READER_CSS }), inner);
  return holder;
}
const READER_CSS = `
  .text, .text * { color: inherit !important; background: none !important; position: static !important;
    font-family: inherit !important; max-width: 100% !important; animation: none !important; }
  .text { overflow-wrap: break-word; }
  .text a[href] { text-decoration: underline; }
  img { display: block; max-height: 92vh; margin: 1em auto; height: auto; object-fit: contain; }
  p img, span img { display: inline-block; margin: 0; vertical-align: middle; }
  pre { white-space: pre-wrap; }
  table { display: block; overflow-x: auto; }`;

function savePlace() {
  clearTimeout(placeTimer);
  placeTimer = 0;
  const b = reading.book;
  if (!b || !reading.parts.length) return;
  const page = $('page'),
    left = page.scrollHeight - page.clientHeight,
    part = left > 0 ? Math.min(1, page.scrollTop / left) : 0,
    all = reading.parts.length;
  const last = reading.at === all - 1 && (left <= 2 || part > 0.98);
  const done = last ? 100 : Math.floor(((reading.at + part) / all) * 100);
  store.set('book:' + b.id, JSON.stringify({ at: reading.at, part, done: Math.max(1, done) }));
  $('reader-place').textContent = isComic(b)
    ? `${reading.at + 1} / ${all}`
    : b.type === 'pdf'
      ? pdfPage()
      : `${done}%`;
  $('reader-prev').disabled = reading.at === 0;
  $('reader-next').disabled = reading.at === all - 1;
}
function pdfPage() {
  const sheets = $('page').children,
    middle = $('page').scrollTop + $('page').clientHeight / 2;
  let n = [...sheets].findIndex((s) => s.offsetTop + s.offsetHeight > middle);
  if (n < 0) n = sheets.length - 1;
  return `${n + 1} / ${sheets.length}`;
}
$('page').onscroll = () => {
  placeTimer ||= setTimeout(savePlace, 250);
};
const partFailed = () => toast(offline ? 'Host Server is Offline' : 'Could not open this page. Try again.');
function turnPart(by) {
  const at = reading.at + by;
  if (reading.parts[at]) showPart(at).catch(partFailed);
}
// a screen further, and into the next chapter at the end of this one
function turnPage(by) {
  const page = $('page'),
    end = page.scrollHeight - page.clientHeight;
  if (by > 0 ? page.scrollTop >= end - 2 : page.scrollTop <= 2) return turnPart(by);
  page.scrollBy({ top: by * page.clientHeight * 0.9, behavior: 'smooth' });
}
function reportBook(state) {
  if (!reading.book || offline) return;
  const body = JSON.stringify({ id: reading.book.id, viewer: thisPage + 'b', state });
  ask('web/playing', { method: 'POST', headers: { 'X-Media': '1' }, body, keepalive: true }).catch(() => {});
}
setInterval(() => $('reader').open && !document.hidden && reportBook('on'), 20000);
addEventListener('pagehide', () => $('reader').open && reportBook('stop'));

function closeReader() {
  if (!$('reader').open) return;
  savePlace();
  reportBook('stop');
  reading.near?.disconnect();
  reading.pdf?.loadingTask.destroy();
  Object.assign(reading, { book: null, near: null, pdf: null });
  $('page').replaceChildren();
  $('reader').close();
  if (filter === 'books') draw();
  if ($('dlg').open) $('dlg').close();
}
const leaveReader = () => (history.state?.reader ? history.back() : closeReader());
addEventListener('popstate', () => !history.state?.reader && closeReader());
if (history.state?.reader) history.replaceState(null, '');
$('reader').oncancel = (e) => {
  e.preventDefault();
  leaveReader();
};
$('reader-close').onclick = leaveReader;
$('reader-prev').onclick = () => turnPart(-1);
$('reader-next').onclick = () => turnPart(1);
$('reader-chapters').onchange = (e) => showPart(Number(e.target.value)).catch(partFailed);
$('reader').onkeydown = (e) => {
  if (e.target.matches('select, input') || !reading.parts.length) return;
  const by = { ArrowRight: 1, PageDown: 1, ' ': e.shiftKey ? -1 : 1, ArrowLeft: -1, PageUp: -1 }[e.key];
  if (!by) return;
  e.preventDefault();
  turnPage(by);
};
$('page').onclick = (e) => {
  // comics turn like a real one, on the side that was clicked
  if (reading.book && isComic(reading.book)) turnPage(e.clientX > innerWidth / 3 ? 1 : -1);
};
$('reader').menu = () => [
  ['Next Chapter', () => turnPart(1), !$('reader-next').disabled && reading.parts.length > 1],
  ['Previous Chapter', () => turnPart(-1), reading.at > 0],
  [''],
  ['Close Book', leaveReader],
];

function styleReader() {
  const size = Number(store.get('reader-size')) || 19;
  $('page').style.setProperty('--size', size + 'px');
  $('reader').dataset.look = $('reader-look').value;
}
for (const [id, by] of [
  ['reader-smaller', -1],
  ['reader-bigger', 1],
])
  $(id).onclick = () => {
    const page = $('page'),
      part = page.scrollTop / Math.max(1, page.scrollHeight - page.clientHeight);
    store.set('reader-size', Math.min(34, Math.max(13, (Number(store.get('reader-size')) || 19) + by * 2)));
    styleReader();
    page.scrollTop = part * (page.scrollHeight - page.clientHeight);
  };
$('reader-look').value = store.get('reader-look') || 'dark';
$('reader-look').onchange = () => {
  store.set('reader-look', $('reader-look').value);
  styleReader();
};
styleReader();

keepChoice('bookview');

addPlugin(pluginId, {
  controls: ['bookview'],
  draw: drawBooks,
  others: () => books.shared.length > 0,
  entered: () => filter === pluginId && loadBooks(),
  async refresh(online) {
    if (filter !== pluginId) return;
    await new Promise((done) => setTimeout(done, online ? 1200 : 0));
    await loadBooks();
  },
});
