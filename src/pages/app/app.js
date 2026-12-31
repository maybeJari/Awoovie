const { token, remote, name: siteName } = document.body.dataset;
const APP_TITLE = 'Awoovie App'; // the app finds its own window by this
if (!remote) document.title = APP_TITLE;
// the admin page can come from the hosted website, the server is somewhere else then
const hosted = !!document.body.dataset.home,
  home = document.body.dataset.home || '/';
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
let sources = [],
  selected = new Set(),
  shareUrl = '',
  lastDone = -1;

function say(text) {
  const m = $('msg');
  m.textContent = text;
  if (m.matches(':popover-open')) m.hidePopover();
  m.showPopover();
  clearTimeout(say.t);
  say.t = setTimeout(() => m.hidePopover(), 5000);
}
const timers = [];
const every = (run, ms) => timers.push(setInterval(run, ms));
// the hosted website keeps changes while the host is off, and tries it again now and then
let updating = false; // the app starts again by itself then
let restarting = false; // the same, but nobody pressed Update here
let away = false,
  tryAgain = 0;
function setAway(on) {
  tryAgain = Date.now() + 15000;
  if (on === away) return;
  away = on;
  document.body.classList.toggle('away', on);
  $('away').hidden = !on;
  const tab = $('tabs').querySelector('.on');
  if (on && ['files', 'logs'].includes(tab.dataset.tab))
    $('tabs').querySelector('[data-tab=accounts]').click();
  else setTimeout(() => tab.click(), 0);
}
async function api(name, data = {}) {
  const send = (what = name, sent = data) =>
    fetch(home + (remote ? 'admin/api/' : 'api/') + what, {
      method: 'POST',
      credentials: 'include',
      headers: remote ? { 'X-Media': '1' } : { 'X-Token': token },
      body: JSON.stringify(sent),
    });
  const saveHere = () =>
    fetch('api/manage.php?do=' + name, {
      method: 'POST',
      headers: { 'X-Media': '1' },
      body: JSON.stringify(data),
    });
  let r;
  if (hosted) {
    if (!away || Date.now() > tryAgain) {
      r = await send().catch(() => null);
      if (r?.status === 401) r = (await connected().catch(() => false)) ? await send().catch(() => null) : r;
      const failed = (r) => !r || r.status >= 502;
      if (failed(r) && !away) {
        // one request that failed does not mean that the host is off
        const again = await send('status', {}).catch(() => null);
        if (name === 'status') r = again;
        else if (!failed(again)) {
          say('That did not work. Try again.');
          throw new Error('That did not work. Try again.');
        }
      }
      setAway(failed(r));
    }
    if (away) r = await saveHere();
  } else r = await send();
  if (remote && r.status === 401) location = hosted ? 'logout.php' : '/login';
  if (!remote && r.status === 403) {
    // the app was restarted and has its own new window
    if (!updating && !restarting) window.close();
    setTimeout(() => location.reload(), 500);
  }
  const out = await r.json();
  if (!r.ok) {
    say(out.error);
    throw new Error(out.error);
  }
  return out;
}

function titleCell(f, file) {
  const thumb = el('span', { className: 'thumb' });
  if (f.poster)
    thumb.append(
      el('img', { src: home + f.poster, alt: '', loading: 'lazy', onerror: (e) => e.target.remove() }),
    );
  const two = (n) => String(n).padStart(2, '0');
  const part =
    f.season === null || f.season === undefined
      ? f.year
        ? ` (${f.year})`
        : ''
      : ` S${two(f.season)}` + (f.episode === null ? '' : `E${two(f.episode)}`);
  return el(
    'div',
    { className: 'title' },
    thumb,
    el('div', {}, el('b', { textContent: f.title + part }), el('small', { textContent: file })),
  );
}
const languages = new Intl.DisplayNames(['en'], { type: 'language' });
function language(label) {
  const code = label.match(/^[A-Z]{2,3}(?= |$)/)?.[0];
  return !code || code === 'UND' || code === 'SUB' ? 'Unknown' : languages.of(code.toLowerCase());
}
function subtitleCell(f) {
  const names = [...new Set(f.subs.map((s) => language(s.label)))];
  const main = ['English', 'Finnish', 'Swedish'].filter((n) => names.includes(n));
  const short = [...new Set([...main, ...names])].slice(0, 3).join(', ');
  const more = names.length > 3 ? ` and ${names.length - 3} More` : '';
  return el('td', {
    textContent: f.burned ? 'In the Picture' : short + more || 'None',
    title: names.join(', '),
    className: 'dim',
  });
}
const downloadText = (d) =>
  (d.active ? 'Downloading' : 'Download Not Finished') + (d.percent === null ? '' : `, About ${d.percent}%`);
const below = new IntersectionObserver(
  (seen) => {
    for (const s of seen) if (s.isIntersecting) s.target.more?.();
  },
  { rootMargin: '900px' },
);
function fillRows(body, items, key, make) {
  const old = body.made || new Map(),
    made = new Map();
  let shown = 0;
  const build = (f) => {
    const k = key(f),
      row = old.get(k) || made.get(k) || make(f);
    made.set(k, row);
    return row;
  };
  const count = Math.max(80, Math.min(items.length, body.count || 0));
  if (body.end) below.unobserve(body.end);
  body.replaceChildren(...items.slice(0, count).map(build));
  shown = count;
  body.made = made;
  body.count = count;
  if (shown >= items.length) return;
  const end = (body.end = el('tr', {}, el('td', { colSpan: 9 })));
  end.more = () => {
    end.before(...items.slice(shown, shown + 80).map(build));
    shown += 80;
    body.count = shown;
    if (shown >= items.length) {
      below.unobserve(end);
      end.remove();
    } else {
      below.unobserve(end);
      below.observe(end);
    }
  };
  body.append(end);
  below.observe(end);
}
function drawFiles() {
  const t = $('filter').value.toLowerCase();
  const shown = sources.filter(
    (f) => f.rel.toLowerCase().includes(t) && !($('onlynew').checked && f.converted),
  );
  fillRows(
    $('rows'),
    shown,
    (f) => JSON.stringify([f, selected.has(f.path)]),
    (f) => {
      const box = el('input', { type: 'checkbox', checked: selected.has(f.path) });
      box.onchange = () => (box.checked ? selected.add(f.path) : selected.delete(f.path));
      const status = ['queued', 'running', 'error'].includes(f.job)
        ? { queued: 'Waiting', running: 'Converting', error: 'Failed' }[f.job]
        : f.converted
          ? 'Converted'
          : f.download
            ? downloadText(f.download)
            : 'Not Converted';
      return el(
        'tr',
        {},
        el('td', {}, box),
        el('td', {}, titleCell(f, f.rel)),
        el('td', { textContent: (f.size / 1e9).toFixed(2) + ' GB', className: 'dim fit' }),
        el('td', {
          textContent: status,
          className: (f.converted ? 'ok' : f.job === 'error' ? 'bad' : 'dim') + ' fit',
        }),
        el(
          'td',
          {},
          f.download || remote
            ? ''
            : el('button', {
                textContent: 'Play',
                title: 'Open in your normal video player',
                onclick: () => api('play', { path: f.path }),
              }),
        ),
      );
    },
  );
  if (!shown.length)
    $('rows').append(
      el(
        'tr',
        {},
        el('td', {
          colSpan: 5,
          className: 'dim',
          textContent: 'No files. Check the originals folder in Settings.',
        }),
      ),
    );
  drawFiles.shown = shown;
}
async function loadFiles() {
  const next = await api('sources'),
    text = JSON.stringify(next);
  if (text === loadFiles.last) return;
  loadFiles.last = text;
  sources = next;
  drawFiles();
}

let converted = [],
  picked = new Set(),
  cshown = [];
function drawConverted() {
  const t = $('cfilter').value.toLowerCase();
  cshown = converted.filter((f) => f.file.toLowerCase().includes(t));
  fillRows(
    $('crows'),
    cshown,
    (f) => JSON.stringify([f, picked.has(f.file)]),
    (f) => {
      const box = el('input', { type: 'checkbox', checked: picked.has(f.file) });
      box.onchange = () => {
        box.checked ? picked.add(f.file) : picked.delete(f.file);
        sum();
      };
      return el(
        'tr',
        {},
        el('td', {}, box),
        el('td', {}, titleCell(f, f.file)),
        el('td', { textContent: gb(f.size), className: 'dim fit' }),
        subtitleCell(f),
        el('td', {
          textContent: f.original ? 'Found' : 'Not Found',
          className: (f.original ? 'ok' : 'bad') + ' fit',
        }),
      );
    },
  );
  if (!cshown.length)
    $('crows').append(
      el('tr', {}, el('td', { colSpan: 5, className: 'dim', textContent: 'No converted files.' })),
    );
  sum();
}
const gb = (n) => (n / 1e9).toFixed(2) + ' GB';
const chosen = () => converted.filter((f) => picked.has(f.file));
function sum() {
  const c = chosen();
  $('csum').textContent = c.length
    ? `${c.length} Selected, ${gb(c.reduce((a, f) => a + f.size, 0))}`
    : `${converted.length} Files, ${gb(converted.reduce((a, f) => a + f.size, 0))}`;
}
async function loadConverted() {
  converted = await api('library');
  picked = new Set(chosen().map((f) => f.file));
  drawConverted();
}

const jobNodes = new Map();
function drawQueue(jobs) {
  const queue = $('queue');
  for (const [id, n] of jobNodes)
    if (!jobs.some((j) => j.id === id)) {
      n.remove();
      jobNodes.delete(id);
    }
  for (const j of jobs) {
    let n = jobNodes.get(j.id);
    if (!n) {
      n = el(
        'div',
        {},
        titleCell(j, j.name),
        el('button', { textContent: 'Cancel', onclick: () => api('cancel', { id: j.id }).then(poll) }),
        el('span', { className: 'state' }),
        el('div', { className: 'track' }, el('i')),
      );
      jobNodes.set(j.id, n);
      queue.append(n);
    }
    const [, cancel, state, track] = n.children;
    if (n.poster !== j.poster) {
      n.firstChild.replaceWith(titleCell(j, j.name));
      n.poster = j.poster;
    }
    n.className = 'job ' + j.state;
    cancel.hidden = !['queued', 'running'].includes(j.state);
    state.textContent =
      (j.state === 'running'
        ? `${j.stage || 'Starting'} ${j.progress}%`
        : j.state === 'queued'
          ? 'Waiting'
          : j.state === 'error'
            ? 'Failed'
            : j.state[0].toUpperCase() + j.state.slice(1)) + (j.message ? `: ${j.message}` : '');
    state.classList.toggle('bad', j.state === 'error');
    state.classList.toggle('dim', j.state !== 'error');
    track.firstChild.style.width = (j.state === 'done' || j.state === 'error' ? 100 : j.progress) + '%';
  }
  let clear = $('clear');
  const finished = jobs.some((j) => !['queued', 'running'].includes(j.state));
  if (finished && !clear)
    clear = el('button', {
      id: 'clear',
      textContent: 'Clear Finished',
      onclick: () => api('clear').then(poll),
    });
  if (finished) queue.append(clear);
  else clear?.remove();
}

let server = {},
  pressed = ''; // Start or Stop, until it is done
function drawServer() {
  const { on, some, starting, wanted } = server,
    busy = pressed === 'start' || starting;
  $('start').textContent = busy ? 'Starting…' : on ? 'Started' : 'Start';
  $('start').classList.toggle('started', !!on && !busy);
  $('start').disabled = !!pressed || busy || on;
  $('stop').textContent = pressed === 'stop' ? 'Stopping…' : 'Stop';
  // also while it keeps trying to start by itself
  $('stop').disabled = !!pressed || busy || !(some || wanted);
  if (busy || pressed === 'stop') $('why').textContent = '';
}
async function press(name) {
  pressed = name;
  drawServer();
  try {
    await api(name);
  } finally {
    pressed = '';
    await poll().catch(() => {});
  }
}

let running = 0;
async function poll() {
  const s = await api('status');
  if (!remote && s.closing) return showClosing(); // from the icon next to the clock, or build.bat
  restarting = s.restarting;
  shareUrl = s.share_url;
  for (const n of ['caddy', 'tunnel']) {
    const on = s.services[n] === 'running';
    $('s-' + n).className = on ? 'pill running' : 'pill';
    $('s-' + n).title = on ? 'Running' : 'Stopped';
  }
  $('s-tunnel').hidden = s.tunnel_mode === 'off';
  const on = s.services.caddy === 'running' && (s.tunnel_mode === 'off' || s.services.tunnel === 'running');
  $('why').textContent = on ? '' : s.service_error || 'Stopped. The website is offline.';
  const some = Object.values(s.services).includes('running');
  server = { on, some, starting: s.starting, wanted: s.wanted };
  drawServer();
  $('onlineserver').hidden = !s.online;
  if (s.online) {
    $('s-online').className = s.online.state === 'Online' ? 'pill running' : 'pill';
    $('s-online').textContent = s.online.state;
    $('onlinewhy').textContent = s.online.text;
  }
  drawQueue(s.jobs);
  document.body.classList.toggle('no-converting', s.converting === false);
  showBadges(s.badges || {});
  $('updatecount').hidden = remote || !s.updates;
  $('updatecount').textContent = s.updates;
  $('plugincount').hidden = remote || !s.plugin_updates;
  $('plugincount').textContent = s.plugin_updates;
  running = s.jobs.filter((j) => j.state === 'queued' || j.state === 'running').length;
  $('hide').hidden = remote || !s.tray;
  if (away)
    $('away').textContent =
      'The host is offline. What you change here counts on this website now, and the host gets it when it is back.' +
      (s.waiting ? ` ${s.waiting} change${s.waiting === 1 ? '' : 's'} waiting.` : '');
  if ($('hostingstate')) {
    $('hostingstate').textContent = s.hosting.text;
    $('hostingstate').classList.toggle('bad', s.hosting.error);
    $('hostingstate').classList.toggle('ok', !!s.hosting.done);
  }
  const done = s.jobs.filter((j) => j.state !== 'queued' && j.state !== 'running').length;
  if (done !== lastDone) {
    lastDone = done;
    loadFiles();
    if (!$('converted').hidden) loadConverted();
  }
  if (!$('logs').hidden) loadLog();
}

const KINDS = {
  error: ['Error', 'Errors'],
  warning: ['Warning', 'Warnings'],
  done: ['Finished'],
  work: ['Converting'],
  watch: ['Watching'],
  listen: ['Listening'],
  read: ['Reading'],
  people: ['People'],
  server: ['Server'],
};
const saved = (key, fallback) => {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
};
const keep = (key, value) => {
  try {
    localStorage.setItem(key, value);
  } catch {}
};
const hiddenKinds = new Set(saved('log-hidden', '').split(' ').filter(Boolean));
let events = [];
$('logview').value = saved('log-view', 'simple');
$('logview').onchange = () => {
  keep('log-view', $('logview').value);
  drawLog(true);
};
$('logkinds').append(
  ...Object.entries(KINDS).map(([kind, names]) => {
    const b = el('button', { type: 'button', className: 'kind is-' + kind, textContent: names.at(-1) });
    const show = () => b.setAttribute('aria-pressed', !hiddenKinds.has(kind));
    b.onclick = () => {
      hiddenKinds.has(kind) ? hiddenKinds.delete(kind) : hiddenKinds.add(kind);
      keep('log-hidden', [...hiddenKinds].join(' '));
      show();
      drawLog(true);
    };
    show();
    return b;
  }),
);
async function loadLog() {
  const fresh = await api('logs', { after: events.at(-1)?.id || 0 });
  // two answers can arrive at once
  const last = events.at(-1)?.id || 0;
  events = [...events, ...fresh.filter((e) => e.id > last)].slice(-800);
  if (fresh.length || !$('loglist').firstChild) drawLog();
}
function shownEvents() {
  const detailed = $('logview').value === 'detailed',
    list = [];
  for (const e of events) {
    if (hiddenKinds.has(e.kind) || (!detailed && !e.simple)) continue;
    const before = list.at(-1);
    if (!detailed && before?.text === e.text)
      Object.assign(before, { time: e.time, times: before.times + 1 });
    else list.push({ ...e, times: 1 });
  }
  return list;
}
function logTime(e) {
  const at = new Date(e.time * 1000),
    today = at.toDateString() === new Date().toDateString();
  if ($('logview').value === 'detailed') return at.toLocaleString();
  const time = at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return today ? time : `${at.toLocaleDateString([], { day: 'numeric', month: 'short' })} ${time}`;
}
function drawLog(toEnd) {
  const box = $('loglist'),
    detailed = $('logview').value === 'detailed',
    bottom = toEnd || box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
  box.className = detailed ? 'detailed' : '';
  box.replaceChildren(
    ...shownEvents().map((e) =>
      el(
        'div',
        { className: 'event is-' + e.kind },
        el('time', { textContent: logTime(e) }),
        ...(detailed ? [el('b', { textContent: KINDS[e.kind][0] })] : []),
        el(
          'span',
          { textContent: e.text + (e.times > 1 ? ` (${e.times} times)` : '') },
          ...(detailed && e.detail ? [el('small', { textContent: e.detail })] : []),
        ),
      ),
    ),
  );
  if (!box.firstChild) box.append(el('p', { className: 'dim', textContent: 'Nothing to show.' }));
  if (bottom) box.scrollTop = box.scrollHeight;
}
$('logcopy').onclick = async () => {
  const detailed = $('logview').value === 'detailed';
  const lines = shownEvents().map(
    (e) => `${logTime(e)}  ${KINDS[e.kind][0]}  ${e.text}${detailed && e.detail ? '\n    ' + e.detail : ''}`,
  );
  await navigator.clipboard.writeText(lines.join('\n'));
  say('Copied');
};

$('logclear').onclick = async () => {
  if (!(await sure('Clear the Logs?', 'Everything in both views is removed.', 'Clear'))) return;
  await api('logs_clear');
  events = [];
  drawLog();
};

async function drawPosters() {
  const groups = new Map((await api('titles')).map((i) => [i.key, i]));
  const text = [...groups.values()].map((i) => i.key + i.poster + i.chosen).join();
  if (text === drawPosters.last) return;
  drawPosters.last = text;
  $('grid').replaceChildren(
    ...[...groups.values()].map((i) => {
      const art = i.poster
        ? el('img', { src: home + i.poster, alt: '', loading: 'lazy' })
        : el('div', { className: 'none', textContent: 'No Poster' });
      const b = el(
        'button',
        { className: 'poster' },
        art,
        el('span', { textContent: i.title + (i.season === null && i.year ? ` (${i.year})` : '') }),
      );
      b.onclick = () => choosePoster(i);
      return b;
    }),
  );
}

function choosePoster(item) {
  const d = $('dlg');
  const q = el('input', { value: item.title }),
    url = el('input', { placeholder: '…or paste an image address (https://)' });
  q.onkeydown = (e) => e.key === 'Enter' && search();
  const results = el('div', { className: 'grid' });
  const note = (text) => results.replaceChildren(el('p', { className: 'dim wide', textContent: text }));
  const set = async (u) => {
    await api('poster_set', { key: item.key, url: u });
    d.close();
    say('Poster saved');
    setTimeout(drawPosters, 1500);
  };
  const kind = el(
    'select',
    { ariaLabel: 'Anime' },
    ...['Find Out If It Is Anime', 'Anime', 'Not Anime'].map((textContent, i) =>
      el('option', { textContent, value: ['null', 'true', 'false'][i] }),
    ),
  );
  kind.value = String(item.chosen ?? null);
  kind.hidden = item.sorts === false; // the Anime plugin is off
  kind.onchange = async () => {
    await api('anime_set', { key: item.key, anime: JSON.parse(kind.value) });
    drawPosters();
    say('Saved');
  };
  let turn = 0;
  const search = async () => {
    if (away) return note('Searching needs the host. An address and the anime choice are saved for it.');
    const mine = ++turn;
    note('Searching…');
    const found = await api('poster_search', { key: item.key, query: q.value }).catch(() => null);
    if (mine !== turn) return; // searched for something else in the meantime
    if (!found) return note('The search did not work. Try again.');
    results.replaceChildren(
      ...found.map((r) =>
        el(
          'button',
          { className: 'poster', onclick: () => set(r.image) },
          el('img', { src: r.image }),
          el('span', { textContent: `${r.title} ${r.year}` }),
        ),
      ),
    );
    if (!found.length) note('No results. Try a shorter or original title, or add a TMDB key in Settings.');
  };
  d.replaceChildren(
    el(
      'div',
      { className: 'bar' },
      q,
      el('button', { textContent: 'Search', onclick: search }),
      el('button', { textContent: 'Close', onclick: () => d.close() }),
    ),
    el(
      'div',
      { className: 'bar' },
      url,
      el('button', { textContent: 'Use Address', onclick: () => set(url.value) }),
      kind,
    ),
    results,
  );
  d.showModal();
  search();
}

async function pickPath(input, endings) {
  const d = $('dlg');
  const button = (text, onclick, className = '') =>
    el('button', { type: 'button', textContent: text, onclick, className });
  const choose = (path) => {
    input.value = path;
    d.close();
  };
  const last = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const show = async (path) => {
    const f = await api('folders', { path, endings });
    const list = el('div', { className: 'list' });
    // above a drive is the list of drives
    if (f.path) list.append(button('⬆ Up', () => show(f.parent)));
    for (const p of f.folders) list.append(button('📁 ' + last(p), () => show(p)));
    for (const p of f.files) list.append(button(last(p), () => choose(p), 'file'));
    if (endings && f.path && !f.files.length)
      list.append(el('p', { className: 'dim', textContent: `No ${endings[0]} files in this folder.` }));
    const bar = el('div', { className: 'bar' }, el('b', { textContent: f.path || 'Drives' }));
    if (!endings) bar.append(button('Use This Folder', () => f.path && choose(f.path), 'primary'));
    bar.append(button('Cancel', () => d.close()));
    d.replaceChildren(bar, list);
  };
  await show(input.value);
  d.showModal();
}
const browse = (input, endings) =>
  el(
    'div',
    { className: 'row' },
    input,
    el('button', { type: 'button', textContent: 'Browse…', onclick: () => pickPath(input, endings) }),
  );

const jellyfinCells = new Map();
function showJellyfin(cell, { count, online, checking }) {
  const text = !count
    ? 'None'
    : checking
      ? 'Checking…'
      : count > 1
        ? `${online} of ${count} Online`
        : online
          ? 'Online'
          : 'Offline';
  cell.replaceChildren(
    el('span', { className: !count ? 'dim' : online ? 'pill running' : 'pill', textContent: text }),
  );
}
every(async () => {
  if ($('accounts').hidden || document.hidden) return;
  for (const a of await api('accounts').catch(() => []))
    if (jellyfinCells.has(a.name)) showJellyfin(jellyfinCells.get(a.name), a.jellyfin);
}, 5000);
async function loadAccounts() {
  for (const run of onAccounts) run();
  $('arows').replaceChildren(
    ...(await api('accounts')).map((a) => {
      const act = async (name, ...question) => {
        if (await sure(...question)) {
          await api(name, { name: a.name });
          loadAccounts();
        }
      };
      const out = el('button', {
        textContent: 'Sign Out Everywhere',
        disabled: a.devices === 0,
        onclick: () =>
          act(
            'account_signout',
            `Sign Out ${a.name}?`,
            'They have to sign in again on every device.',
            'Sign Out',
          ),
      });
      const jellyfin = el('td');
      jellyfinCells.set(a.name, jellyfin);
      showJellyfin(jellyfin, a.jellyfin);
      return el(
        'tr',
        {},
        el('td', { textContent: a.name }),
        el('td', {
          className: 'dim',
          textContent: a.owner
            ? 'Your Account'
            : a.last
              ? new Date(a.last * 1000).toLocaleString()
              : a.last === null
                ? 'Unknown'
                : 'Never',
        }),
        el('td', { className: 'dim', textContent: a.devices ?? 'Unknown' }),
        jellyfin,
        el(
          'td',
          {},
          el('input', {
            type: 'checkbox',
            checked: a.owner || a.convert,
            disabled: !!a.owner,
            className: 'switch',
            onchange: (e) => api('account_convert', { name: a.name, allowed: e.target.checked }),
          }),
        ),
        el(
          'td',
          {},
          el(
            'div',
            { className: 'bar', style: 'margin:0' },
            out,
            ...(a.owner
              ? [
                  el('span', {
                    className: 'dim',
                    textContent: remote ? 'Password: change it in the app' : 'Password: see Settings',
                  }),
                ]
              : [
                  el('button', { textContent: 'New Password', onclick: () => accountDialog(a.name) }),
                  el('button', {
                    className: 'danger',
                    textContent: 'Remove',
                    onclick: () =>
                      act('account_remove', `Remove ${a.name}?`, 'They are signed out right away.', 'Remove'),
                  }),
                ]),
          ),
        ),
      );
    }),
  );
}

// how many things wait for you in a plugin, run is called when that changes
const badges = new Map();
const onBadge = (id, run) => badges.set(id, { run, last: 0 });
function showBadges(found) {
  for (const [id, badge] of badges) {
    const n = found[id] || 0;
    if (n === badge.last) continue;
    badge.last = n;
    badge.run(n);
  }
}
function showCount(count, n) {
  count.hidden = !n;
  count.textContent = n || '';
}
// what plugins add to the Accounts tab
const onAccounts = [];

function randomPassword() {
  const letters = 'abcdefghjkmnpqrstuvwxyz23456789';
  // 248 = 8 * 31
  const bytes = [...crypto.getRandomValues(new Uint8Array(64))].filter((b) => b < 248).slice(0, 12);
  return bytes
    .map((b) => letters[b % 31])
    .join('')
    .replace(/(.{4})(?=.)/g, '$1-');
}

function accountDialog(existing) {
  const d = $('dlg');
  const name = el('input', {
    value: existing || '',
    placeholder: 'Username',
    disabled: !!existing,
    required: true,
  });
  const password = el('input', {
    value: randomPassword(),
    placeholder: 'Password',
    minLength: 8,
    required: true,
  });
  const problem = el('span', { className: 'bad' });
  const form = el(
    'form',
    {},
    el('h3', { textContent: existing ? `New password for ${existing}` : 'Add Account' }),
    el('label', { textContent: 'Username' }),
    name,
    el('label', { textContent: 'Password' }),
    password,
    el('span'),
    problem,
    el('span'),
    el(
      'div',
      { className: 'bar', style: 'margin:0' },
      el('button', { className: 'primary', textContent: 'Save' }),
      el('button', { type: 'button', textContent: 'Cancel', onclick: () => d.close() }),
    ),
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    const user = name.value.trim(),
      text = `${shareUrl}\nUsername: ${user}\nPassword: ${password.value}`;
    try {
      await api(existing ? 'account_password' : 'account_add', {
        name: user,
        password: password.value,
      });
    } catch (error) {
      problem.textContent = error.message;
      return;
    }
    loadAccounts();
    const copy = el('button', {
      className: 'primary',
      textContent: 'Copy to Send',
      onclick: async () => {
        await navigator.clipboard.writeText(text);
        copy.textContent = 'Copied!';
      },
    });
    d.replaceChildren(
      el('b', { textContent: 'Saved. Send this to your friend:' }),
      el('pre', {
        textContent: text,
        style: 'height:auto;margin:12px 0;background:var(--bg);font-size:14px',
      }),
      el('p', {
        className: 'dim',
        textContent: 'The password is not shown again. You can always set a new one.',
      }),
      el('div', { className: 'bar' }, copy, el('button', { textContent: 'Close', onclick: () => d.close() })),
    );
  };
  d.replaceChildren(form);
  d.showModal();
  (existing ? password : name).focus();
}
$('addaccount').onclick = () => accountDialog();

const SHARING = {
  off: 'Only This PC',
  quick: 'Anyone with an Account, Temporary Address',
  named: 'Anyone with an Account, Own Domain',
};
const HOSTING = {
  local: 'This PC',
  both: 'This PC and My Own Web Hosting, Both at Once',
  hosted: 'Only My Own Web Hosting',
};
const FIELDS = [
  'Admin',
  ['username', 'Username'],
  ['new_password', 'New Password (Empty = Keep)', 'password'],
  'Folders',
  ['source_dir', 'Original Files', 'folder'],
  ['media_dir', 'Converted Media', 'folder'],
  'Converting',
  ['auto_convert', 'Convert New Files Automatically', 'check'],
  ['settle_minutes', 'Wait After Last Change (Minutes)', 'number'],
  ['extensions', 'File Types'],
  ['audio_language', 'Preferred Audio (e.g. en, ja)'],
  ['anime_audio', 'Preferred Audio for Anime (e.g. ja, en)'],
  ['korean_audio', 'Preferred Audio for Korean Movies and Series (e.g. ko, en)'],
  ['subtitle_language', 'Preferred Subtitles (e.g. en, fi, Empty = Automatic)'],
  ['crf', 'Quality (CRF, Lower = Better)', 'number', [0, 51]],
  ['preset', 'Encoder Speed'],
  ['use_gpu', 'Use the Graphics Card When Possible', 'check'],
  ['parallel', 'Conversions at the Same Time (1 to 4)', 'number', [1, 4]],
  ['max_mbps', 'Bitrate Limit in Mbps (0 = None)', 'number'],
  ['delete_days', 'Delete Converted Files Not Opened For (Days, 0 = Never)', 'number'],
  'Web Page',
  ['site_name', 'Website Title'],
  ['show_pending', 'Show Unconverted Files', 'check'],
  ['premid', 'Let PreMiD Find the Website (?awoovie in Its Address)', 'check'],
  ['tmdb_key', 'TMDB API Key (Best Posters)', 'password'],
  'Website Hosting',
  ['website_mode', 'Where the Website Runs', 'choice', HOSTING],
  ['public_url', 'Address of This Server (Own Domain)'],
  ['hosted_url', 'Address of the Hosted Website'],
  ['ftp_host', 'FTP Server (From cPanel)'],
  ['ftp_user', 'FTP Username'],
  ['ftp_password', 'FTP Password (Empty = Keep)', 'password'],
  ['ftp_folder', 'FTP Folder (Empty = Where FTP Opens)'],
  'Server',
  ['tunnel_mode', 'Who Can Open the Website', 'choice', SHARING],
  ['local_network', 'Allow Devices on Your Home Network', 'check'],
  ['start_servers', 'Start Server When App Opens', 'check'],
  ['autostart', 'Start with Windows, Hidden Next to the Clock', 'check'],
  ['caddy', 'Caddy Program', 'program'],
  ['cloudflared', 'Cloudflared Program', 'program'],
  ['tunnel_config', 'Tunnel Config (Own Domain)', 'config'],
  ['tunnel_name', 'Tunnel Name (Own Domain)'],
  ['port', 'Local Port', 'number', [1, 65535]],
  ['ffmpeg', 'FFmpeg Program', 'program'],
  ['ffprobe', 'FFprobe Program', 'program'],
];
// only for who has the folder with pre-release plugins next to the app
const ADVANCED = ['Advanced', ['development_mode', 'Development Mode', 'check']];
let developing = false;
async function loadSettings() {
  const s = await api('settings');
  const fields = remote ? FIELDS.filter((f) => typeof f !== 'string' && f[0] in s) : [...FIELDS];
  if (!remote && s.can_develop) fields.push(...ADVANCED);
  const groups = [];
  for (const f of fields) {
    if (typeof f === 'string') {
      groups.push(el('div', { className: 'group' }, el('h3', { textContent: f })));
      continue;
    }
    if (!groups.length) groups.push(el('div', { className: 'group' }));
    const [name, label, type = 'text', more] = f,
      choices = type === 'choice' && more,
      limits = more || [0, ''];
    const plain = { check: 'checkbox', folder: 'text', program: 'text', config: 'text' };
    const input = choices
      ? el(
          'select',
          { name },
          ...Object.entries(choices).map(([value, textContent]) => el('option', { value, textContent })),
        )
      : el('input', { name, type: plain[type] || type });
    if (type === 'number') Object.assign(input, { required: true, min: limits[0], max: limits[1] });
    input.id = 'set-' + name;
    if (type === 'check') input.checked = !!s[name];
    else input.value = s[name] ?? '';
    const picker = { folder: [], program: [['.exe']], config: [['.yml', '.yaml']] }[type];
    groups
      .at(-1)
      .append(
        el(
          'div',
          { className: 'field' },
          el('label', { textContent: label, htmlFor: input.id }),
          picker ? browse(input, ...picker) : input,
        ),
      );
  }
  $('form').replaceChildren(
    el('div', { className: 'groups' }, ...groups),
    el('div', { className: 'save' }, el('button', { className: 'primary', textContent: 'Save Settings' })),
  );
  if (s.local_address)
    $('set-local_network')
      .closest('.group')
      .append(el('p', { className: 'dim', textContent: `Address at home: ${s.local_address}` }));
  $('set-development_mode')
    ?.closest('.group')
    .append(
      el('p', {
        className: 'dim',
        textContent:
          'Uses the plugins in the folder pre-release-plugins on this PC instead of the ones on GitHub. Your own plugins in it are in the list as Community. Press Load Plugins Again on the Plugins tab after you change one.',
      }),
    );
  developing = !!s.development_mode;
  if (!remote) {
    showHosting();
    loadUpdates({ opened: true });
  }
  if (remote)
    $('form').append(
      el('p', {
        className: 'dim',
        textContent:
          'Folders, programs, your own password and the TMDB key can only be changed in the app on the PC.',
      }),
    );
}
function showHosting() {
  const mode = $('set-website_mode'),
    result = el('p', { className: 'dim', id: 'hostingstate' });
  const button = (label, action) => {
    const b = el('button', { type: 'button', textContent: label });
    b.onclick = async () => {
      b.disabled = true;
      try {
        await action();
      } finally {
        b.disabled = false;
      }
    };
    return b;
  };
  const extra = el(
    'div',
    {},
    el('p', {
      className: 'dim',
      textContent:
        'The pages and the sign-in go to your hosting, so people can sign in while this PC is off. Videos still come from this PC. With the FTP details filled in, changes are uploaded automatically. The zip holds the scrambled passwords, so keep it private.',
    }),
    el(
      'div',
      { className: 'bar' },
      button('Upload Now', () => api('site_upload')),
      button('Save as Zip', async () => say(`Saved as ${(await api('site_zip')).path}`)),
    ),
    result,
  );
  mode.closest('.group').append(extra);
  const names = ['hosted_url', 'ftp_host', 'ftp_user', 'ftp_password', 'ftp_folder'];
  mode.onchange = () => {
    const on = mode.value !== 'local';
    extra.hidden = !on;
    for (const name of names) $('set-' + name).closest('.field').hidden = !on;
  };
  mode.onchange();
}
// ---- updates
const NAMES = { Cloudflare: 'Cloudflare Tunnel' };
const UPDATE_OPTIONS = {
  check_updates: 'Check for Updates Automatically',
  install_updates: 'Install Updates Automatically',
  pre_releases: 'Get Pre-Release Versions of Awoovie',
};
let triesLeft = 90;
// opened looks for updates when that is automatic and the last check was a while ago, now always does
async function loadUpdates(how = {}) {
  const u = await api('updates', how);
  drawUpdates(u);
  if (u.busy) return setTimeout(followUpdate, 700);
  // the programs may be somewhere else now
  if (updating) loadSettings();
  updating = false;
}
async function followUpdate() {
  try {
    await loadUpdates();
    triesLeft = 90;
  } catch (error) {
    // gone while it restarts. The new one doesn't know this window, and api() opens the page again
    if (!(error instanceof TypeError) || !(updating || restarting)) return;
    if (--triesLeft > 0) return setTimeout(followUpdate, 1000);
    $('updates').replaceChildren(
      el('h3', { textContent: 'Updates' }),
      el('p', { className: 'bad', textContent: 'Awoovie did not start again. Open Awoovie.exe yourself.' }),
    );
  }
}
async function update(names) {
  const app = names.includes('Awoovie');
  const stops = app && running ? ` ${running} conversion${running === 1 ? '' : 's'} will be stopped.` : '';
  const text = names.every((n) => n === 'FFmpeg')
    ? 'The website stays online.'
    : `The website is offline for a moment.${stops}`;
  if (!(await sure('Install Updates?', text, 'Update', !!stops))) return;
  updating = true;
  await api('update', { names });
  loadUpdates();
}
function drawUpdates(u) {
  const waiting = u.items.filter((i) => i.update).map((i) => i.name);
  const row = (i) => {
    const text = i.error || (i.update || i.manual ? `${i.new} Is Available` : i.new && 'Up to Date');
    const button = i.manual
      ? el('button', { textContent: 'Open Download', onclick: () => api('open_link', { url: i.manual }) })
      : el('button', { textContent: 'Update', disabled: u.busy, onclick: () => update([i.name]) });
    button.hidden = !i.update && !i.manual;
    return el(
      'div',
      { className: 'field' },
      el('span', {}, NAMES[i.name] || i.name, el('small', { className: 'dim', textContent: i.now })),
      el(
        'div',
        { className: 'row' },
        el('span', { className: i.error ? 'bad' : i.update || i.manual ? '' : 'ok', textContent: text }),
        button,
      ),
    );
  };
  // these are saved right away, they are not in the form
  const option = ([name, label]) => {
    const input = el('input', {
      type: 'checkbox',
      id: 'set-' + name,
      checked: u.options[name],
      disabled: u.busy || (name === 'install_updates' && !u.options.check_updates),
    });
    input.onchange = async () => {
      input.disabled = true;
      try {
        await api('save', { [name]: input.checked });
      } finally {
        loadUpdates({ opened: true });
      }
    };
    return el('div', { className: 'field' }, el('label', { textContent: label, htmlFor: input.id }), input);
  };
  const all = el('button', {
    className: 'primary',
    textContent: 'Update All',
    disabled: u.busy,
    onclick: () => update(waiting),
  });
  all.hidden = waiting.length < 2;
  const progress = el('div', { className: 'job' }, el('span', { textContent: u.stage || 'Reading Versions' }));
  if (u.progress)
    progress.append(
      el('span', { className: 'dim', textContent: u.progress + '%' }),
      el('div', { className: 'track' }, el('i', { style: `width:${u.progress}%` })),
    );
  $('updates').hidden = false;
  $('updates').replaceChildren(
    el('h3', { textContent: 'Updates' }),
    ...u.items.map(row),
    ...(u.busy ? [progress] : []),
    ...(u.error ? [el('p', { className: 'bad', textContent: u.error })] : []),
    el(
      'div',
      { className: 'bar' },
      all,
      el('button', { textContent: 'Check Now', disabled: u.busy, onclick: () => loadUpdates({ now: true }) }),
    ),
    ...Object.entries(UPDATE_OPTIONS).map(option),
  );
}
$('form').onsubmit = async (e) => {
  e.preventDefault();
  const data = {};
  for (const i of $('form').querySelectorAll('input, select'))
    data[i.name] = i.type === 'checkbox' ? i.checked : i.value;
  await api('save', data);
  if ('development_mode' in data && data.development_mode !== developing) {
    // other plugins can have something else in this window
    sessionStorage.setItem('open-tab', 'settings');
    return location.reload();
  }
  say('Saved');
  loadSettings();
  loadFiles();
};

function glide() {
  const tab = $('tabs').querySelector('.on'),
    // on phones it can be one of those behind More
    on = tab.offsetWidth ? tab : $('more'),
    g = $('glide').style;
  g.width = on.offsetWidth + 'px';
  g.height = on.offsetHeight + 'px';
  g.transform = `translate(${on.offsetLeft}px,${on.offsetTop}px)`;
}
const showWizard = (on) => {
  $('wizard').hidden = !on;
  document.querySelector('aside').hidden = document.querySelector('main').hidden = on;
};
async function startWizard() {
  const s = await api('setup_state');
  if (!s.needed) return;
  const source = el('input', { value: s.source_dir, placeholder: 'Choose a folder' });
  const converted = el('input', { value: s.media_dir });
  $('w-source').append(browse(source));
  $('w-media').append(browse(converted));
  showWizard(true);
  $('wizardform').onsubmit = async (e) => {
    e.preventDefault();
    $('w-error').textContent = '';
    try {
      await api('setup', {
        source_dir: source.value,
        media_dir: converted.value,
        username: $('w-user').value.trim(),
        new_password: $('w-pass').value,
        tunnel_mode: $('wizardform').tunnel_mode.value,
      });
      followSetup();
    } catch (error) {
      $('w-error').textContent = error.message;
    }
  };
}
async function followSetup() {
  const s = await api('setup_state');
  const done = !s.busy && !s.error && !s.needed;
  $('wizardform').hidden = s.busy || done;
  $('wizardbusy').hidden = !s.busy;
  $('wizarddone').hidden = !done;
  $('w-stage').textContent = s.stage || 'Starting';
  $('w-bar').style.width = s.progress + '%';
  $('w-error').textContent = s.error;
  if (s.busy) return setTimeout(followSetup, 700);
  if (!done) return;
  $('w-address').textContent = s.address || 'The address appears under Open Web Page in a moment.';
  $('w-note').textContent = s.address.includes('trycloudflare')
    ? 'Make an account for each friend on the Accounts tab. The address changes every time the server starts, so send them the new one then.'
    : 'Use the Convert tab to pick what to convert first.';
  loadFiles();
}
$('w-open').onclick = () => api('open_site');
$('w-app').onclick = () => showWizard(false);
if (!remote) startWizard();
// another window size, a badge, or the first time it shows
new ResizeObserver(glide).observe($('tabs'));
// what each tab does when it opens, plugins add theirs with addPage()
const pages = {
  files: loadFiles,
  converted: loadConverted,
  accounts: loadAccounts,
  plugins: () => loadPlugins(),
  posters: drawPosters,
  settings: loadSettings,
  logs: loadLog,
};
// without its icon and number
const nameOf = (tab) =>
  [...tab.childNodes]
    .filter((n) => n.nodeType === Node.TEXT_NODE)
    .map((n) => n.data.trim())
    .join('');
// the tabs that don't fit at the bottom of a phone
function showMore(open) {
  $('tabs').classList.toggle('open', open);
  $('more').setAttribute('aria-expanded', open);
  glide();
}
addEventListener('click', (e) => $('tabs').contains(e.target) || showMore(false));
addEventListener('keydown', (e) => e.key === 'Escape' && showMore(false));
$('tabs').onclick = (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  showMore(b.id === 'more' && !$('tabs').classList.contains('open'));
  if (b.id === 'more') return;
  $('morename').textContent = b.classList.contains('first') ? 'More' : nameOf(b);
  for (const o of $('tabs').querySelectorAll('[data-tab]')) {
    o.classList.toggle('on', o === b);
    $(o.dataset.tab).hidden = o !== b;
  }
  scrollTo(0, 0);
  glide();
  pages[b.dataset.tab]();
};
// a tab of a plugin. Its app.html has the section for it, with the id page-<plugin>
function addPage(id, name, icon, open) {
  const tab = 'page-' + id,
    // the author does not know the rest of the id, that comes from who made it
    section = ownElement(id, tab.split('--')[0]),
    b = el('button', {}, name, el('span', { className: 'count', hidden: true }));
  b.dataset.tab = tab;
  b.insertAdjacentHTML('afterbegin', icon);
  $('tabs').querySelector('[data-tab=plugins]').before(b);
  section.id = tab;
  $('plugins').before(section);
  pages[tab] = open;
  onBadge(id, (n) => {
    showCount(b.lastChild, n);
    if (!section.hidden) open();
  });
}
$('filter').oninput = $('onlynew').onchange = () => {
  $('rows').count = 0;
  untickAll('all');
  drawFiles();
};
// the narrow layout hides the table header, so it has its own checkbox
for (const box of document.querySelectorAll('[data-for]')) {
  const main = $(box.dataset.for);
  box.onchange = () => {
    main.checked = box.checked;
    main.onchange();
  };
  // the window can get wider or narrower in the meantime
  main.addEventListener('change', () => (box.checked = main.checked));
}
function untickAll(id) {
  $(id).checked = document.querySelector(`[data-for=${id}]`).checked = false;
}
$('all').onchange = () => {
  for (const f of drawFiles.shown)
    $('all').checked && !f.download ? selected.add(f.path) : selected.delete(f.path);
  drawFiles();
};
$('rescan').onclick = loadFiles;
$('convert').onclick = async () => {
  if (!selected.size) return say('Tick some files first');
  const unfinished = sources.filter((f) => selected.has(f.path) && f.download).length;
  if (
    unfinished &&
    !(await sure(
      'Convert Unfinished Downloads?',
      `${unfinished} of these look unfinished and will probably fail or have missing parts.`,
      'Convert Anyway',
      false,
    ))
  )
    return;
  await api('convert', { paths: [...selected], burn: $('burn').value });
  selected.clear();
  untickAll('all');
  loadFiles();
  poll();
};
$('pretry').onclick = async () => {
  await api('poster_retry');
  say('Searching. New posters appear here as they are found.');
};
every(() => {
  if (!$('posters').hidden && !$('dlg').open) drawPosters().catch(() => {});
}, 5000);
$('cfilter').oninput = () => {
  $('crows').count = 0;
  untickAll('call');
  drawConverted();
};
$('call').onchange = () => {
  for (const f of cshown) $('call').checked ? picked.add(f.file) : picked.delete(f.file);
  drawConverted();
};
$('addsubs').onclick = async () => {
  const r = await api('add_subs');
  say(
    r.count
      ? `Checking ${r.count} original${r.count === 1 ? '' : 's'} for subtitles. Progress is on the Convert tab.`
      : 'Nothing to do: every file with an original already has subtitles.',
  );
};
$('rename').onclick = async () => {
  const c = chosen().length ? chosen() : converted;
  if (
    !c.length ||
    !(await sure(
      `Rename ${c.length} File${c.length === 1 ? '' : 's'}?`,
      'They get names that match their real details. Links copied earlier stop working for them.',
      'Rename',
      false,
    ))
  )
    return;
  say('Checking files…');
  try {
    const r = await api('rename', { files: c.map((f) => f.file) });
    say(r.renamed ? `Renamed ${r.renamed}` : 'All names are already right');
  } finally {
    loadConverted();
  }
};
$('delete').onclick = async () => {
  const c = chosen(),
    lost = c.filter((f) => !f.original).length;
  if (!c.length) return say('Tick some files first');
  if (
    !(await sure(
      `Delete ${c.length} Converted File${c.length === 1 ? '' : 's'}?`,
      lost
        ? `${lost} of them ha${lost === 1 ? 's' : 've'} no original in your originals folder, so you could not convert ${lost === 1 ? 'it' : 'them'} again.`
        : 'You can convert them again from the originals.',
      'Delete',
    ))
  )
    return;
  try {
    await api('delete', { files: c.map((f) => f.file) });
    say('Deleted');
  } finally {
    untickAll('call');
    loadConverted();
  }
};
$('start').onclick = () => press('start');
$('stop').onclick = () => press('stop');
$('site').onclick = () => (remote ? (location = hosted ? './' : '/') : api('open_site'));
if (remote) {
  document.title = `Admin · ${siteName}`;
  $('appname').textContent = 'Admin';
  $('site').textContent = 'Back to Website';
  for (const id of ['start', 'stop', 'quit']) $(id).hidden = true;
}
// links open in the browser people chose, the window of the app would take Edge
if (!remote)
  document.addEventListener('click', (e) => {
    const link = e.target.closest?.('a[target=_blank]');
    if (!link || e.defaultPrevented) return;
    e.preventDefault();
    api('open_link', { url: link.href }).catch(() => {});
  });
$('hide').onclick = async () => {
  document.title = 'Awoovie is closing';
  await api('hide');
  // a normal browser tab stays open
  setTimeout(() => (document.title = APP_TITLE), 2000);
};
$('quit').onclick = async () => {
  if (!(await sure('Quit Awoovie?', 'This stops the website and any conversions.', 'Quit'))) return;
  await api('quit');
  showClosing();
};
let leaving = false;
async function showClosing() {
  if (leaving) return;
  leaving = true;
  timers.forEach(clearInterval);
  document.title = 'Awoovie is closing';
  $('dlg').close();
  const view = splash('closing');
  await followProgress(view, 'closed');
  sayGoodbye(view);
}
let misses = 0;
every(
  async () => {
    if (remote && document.hidden) return;
    try {
      await poll();
      misses = 0;
    } catch (error) {
      // the app was closed from outside, for example by build.bat
      if (!(error instanceof TypeError)) return;
      misses++;
      if (!remote && !updating && !restarting && misses > 2) window.close();
      if (remote && misses > 1) {
        $('s-caddy').className = 'pill';
        $('why').textContent = 'Host Server is Offline';
      }
    }
  },
  remote ? 3000 : 1500,
);
every(() => {
  if (!$('files').hidden && !document.hidden) loadFiles().catch(() => {});
}, 15000);
poll().catch(() => {});
loadFiles().catch(() => {});
