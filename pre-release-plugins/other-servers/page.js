// the tab with other servers
// it fills in jelly from plugins.js, because the All tab and Continue Watching show these titles too

function setJellyfin({ servers, items, mark, hosting = false }, offline = false) {
  const gone = jelly.servers.find((s) => !servers.some((n) => n.id === s.id) && inUse(s));
  jelly.run++;
  // the host and the hosted website have other addresses for everything
  if (offline !== jelly.offline) opened.clear();
  smallTitles = group(items);
  for (const t of smallTitles)
    t.poster = straightPoster(servers.find((s) => s.id === t.server), t.key.split('|')[1]) || t.poster;
  Object.assign(jelly, { servers, hosting, offline, mark });
  jelly.busy = missingLists().length > 0;
  collectTitles();
  const old = $('server').value;
  $('server').replaceChildren(
    el('option', { value: '', textContent: 'All Servers' }),
    ...servers.map((s) =>
      el('option', { value: s.id, textContent: `${s.name} (${s.mine ? 'Mine' : s.owner})` }),
    ),
  );
  if (servers.some((s) => s.id === old)) $('server').value = old;
  draw();
  const done = loadBig().then(() => bringBack());
  if (!gone) return done;
  if (now) {
    history.replaceState(null, '', location.pathname);
    cameFromHere = false;
    playerStop();
    $('player').close();
  }
  if ($('dlg').open) closeSheet();
  toast(`${gone.name} is no longer shared with you`);
  return done;
}

// ---- libraries that are too big to have every file here. The page gets their titles, and the files of one
// when someone opens it
const bigLists = new Map(), // from servers to their titles
  opened = new Map(), // from titles to their files, and when they were asked for
  askedFor = new Set(); // codes of videos the server was asked about
let smallTitles = [];
const versionOf = (s) => `${jelly.offline}/${s.big}`;
const missingLists = () =>
  jelly.servers.filter((s) => s.big && bigLists.get(s.id)?.version !== versionOf(s));
// a poster that comes straight from the server it belongs to
const straightPoster = (s, id) =>
  s?.pictures && /^[\w-]+$/.test(id) && `${s.pictures}/Items/${id}/Images/Primary?maxWidth=500&quality=85`;
const askAbout = (what, value, more = '') =>
  jelly.offline
    ? fetch('api/jellyfin.php?' + new URLSearchParams({ [what]: value }) + more)
    : ask(`web/jellyfin/${what}/${value}`);

function collectTitles() {
  const big = jelly.servers.flatMap((s) => (s.big && bigLists.get(s.id)?.titles) || []);
  jelly.titles = [...smallTitles, ...big];
}
const koreanTab = () => [...plugins.values()].some((p) => p.keepsApart === 'korean');
function bigTitles(s, text) {
  const same = new Map(), // titles with the same genres share one list
    anime = plugins.has('anime'),
    korean = koreanTab();
  const rows = JSON.parse(`[${text.trimEnd().replaceAll('\n', ',')}]`);
  return rows.map(([id, title, year, tv, genres, isAnime, added, amount, seasons = 0, isKorean = 0]) => {
    const names = genres.join('|'),
      key = `${s.id}|${id}`;
    if (!same.has(names)) same.set(names, genres);
    const through = jelly.offline ? `api/file.php?id=${s.id}&art=${id}` : `web/jellyfin/art/${s.id}/${id}`;
    return {
      key,
      id,
      title,
      year,
      kind: tv ? 'tv' : 'movie',
      poster: straightPoster(s, id) || (jelly.offline ? new URL(through, location.origin).href : through),
      server: s.id,
      anime: !!isAnime && anime,
      korean: !!isKorean && korean,
      genres: same.get(names),
      added,
      count: amount,
      seasons,
      files: opened.get(key)?.files || [],
      closed: !opened.has(key),
    };
  });
}
// one at a time. A list that got newer meanwhile is still good to look at until the next one is here
let bigLoading = null;
const loadBig = () => (bigLoading ||= readLists().finally(() => (bigLoading = null)));
async function readLists() {
  try {
    for (let s; (s = missingLists()[0]); ) {
      const version = versionOf(s),
        away = jelly.offline;
      const r = away
        ? await fetch('api/jellyfin.php?' + new URLSearchParams({ all: s.id, v: s.big }))
        : await ask(`web/jellyfin/all/${s.id}?v=${s.big}`);
      if (!r.ok) throw new Error();
      const text = await r.text();
      // the addresses in it are others when the host came or went
      if (away !== jelly.offline) continue;
      bigLists.set(s.id, { version, titles: bigTitles(s, text) });
      collectTitles();
      draw();
    }
  } catch {
    jelly.mark = ''; // so the next look asks for them again
  } finally {
    jelly.busy = false;
    draw();
  }
}
function putFiles(items) {
  const found = new Map();
  for (const f of items) found.set(f.key, [...(found.get(f.key) || []), f]);
  for (const [key, files] of found) opened.set(key, { files: group(files)[0].files, when: Date.now() });
  for (const t of jelly.titles)
    if (found.has(t.key)) Object.assign(t, { files: opened.get(t.key).files, closed: false, words: '' });
}
// Continue Watching, links and watch parties only know the code of a video
async function bringBack(wanted) {
  if (!jelly.servers.some((s) => s.big)) return;
  const watched = Object.entries(places)
    .filter(([key, place]) => /^[0-9a-f]{16}$/.test(key) && !place[3])
    .sort((a, b) => b[1][2] - a[1][2])
    .slice(0, 40)
    .map(([key]) => key);
  const here = new Set(jelly.titles.flatMap((t) => t.files.map((f) => f.url)));
  const codes = [...new Set([...watched, ...(wanted ? [wanted] : [])])].filter(
    (code) => !here.has(code) && (code === wanted || !askedFor.has(code)),
  );
  if (!codes.length) return;
  for (const code of codes) askedFor.add(code);
  const r = await (jelly.offline
    ? fetch('api/jellyfin.php?opened=' + codes)
    : ask('web/jellyfin/opened?codes=' + codes)
  ).catch(() => ({}));
  if (!r.ok) return;
  putFiles((await r.json()).items);
  draw();
}
// someone is looking at one of its titles or watching it
const inUse = (s) =>
  now?.file.server === s.id ||
  ($('dlg').open && jelly.titles.some((t) => t.key === shownTitle && t.server === s.id));
// the tabs of the library have them too
const showsJellyfin = () => ['all', pluginId].includes(filter) || !!openTab()?.shows;
async function loadJellyfin() {
  const run = ++jelly.run,
    have = '?have=' + jelly.mark;
  // an answer from before a change made here is too old
  const use = async (r, offline) => {
    if (r.status === 204) return;
    const data = await r.json();
    if (run === jelly.run) await setJellyfin(data, offline);
  };
  if (!jelly.mark && filter === pluginId) {
    jelly.busy = true;
    draw();
  }
  try {
    const r = await ask('web/jellyfin' + have, { cache: 'no-store' }).catch(() => ({}));
    if (r.status === 401) signIn();
    if (r.ok) return await use(r, false);
    // the plugin was turned off while this page was open
    if (r.status === 404) {
      if (jelly.mark !== 'off' && run === jelly.run) setJellyfin({ servers: [], items: [], mark: 'off' });
      return;
    }
    // what is shown stays when only this request failed
    if (!hosted || (!offline && jelly.mark)) throw new Error();
    // the hosted website knows the shared ones that work without the server
    const saved = await fetch('api/jellyfin.php' + have, { cache: 'no-store' });
    if (!saved.ok) throw new Error();
    await use(saved, true);
  } finally {
    if (jelly.busy && !bigLoading && run === jelly.run) {
      jelly.busy = false;
      draw();
    }
  }
}
// new ones show up and removed ones go away without a reload
let rounds = 0;
function keepJellyfin() {
  if (document.hidden || !(now ? now.file?.server : showsJellyfin())) return;
  bringBack().catch(() => {});
  if (++rounds % 5 === 0 || jelly.servers.some((s) => s.reading)) loadJellyfin().catch(() => {});
}
setInterval(keepJellyfin, 3000);
document.addEventListener('visibilitychange', () => {
  rounds = 4;
  keepJellyfin();
});
async function changeJellyfin(action, data) {
  if (jelly.offline) return changeHosted(data);
  const r = await ask('web/jellyfin/' + action, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify(data),
  });
  if (r.status === 401) signIn();
  const out = await r.json();
  if (!r.ok) throw new Error(out.error);
  setJellyfin(out);
}

// the host takes these over when it is back
async function changeHosted(data) {
  const r = await fetch('api/change.php', {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify(data),
  });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error);
  setJellyfin(out, true);
}

async function jellyfinLink(f, use = '') {
  const r = jelly.offline
    ? await fetch('api/link.php?' + new URLSearchParams({ id: f.url }))
    : await ask('web/link/stream?' + new URLSearchParams({ id: f.url, for: use }));
  if (!r.ok) throw new Error('Could not copy the link');
  return new URL((await r.json()).url, jelly.offline ? location.origin : home).href;
}
async function copyJellyfinSubtitle(f, s) {
  try {
    const url = await jellyfinLink(f);
    await copy(url.replace(/[^/]+$/, s.number + '.srt'));
    toast(`${pretty(s.label)} subtitle link copied`);
  } catch (e) {
    toast(e.message);
  }
}
function jellyfinRow(f, spoken) {
  const seen = progress(f);
  const info = el(
    'div',
    {},
    el('span', { textContent: [episode(f), f.name].filter(Boolean).join(' · ') }),
    el('div', {
      className: 'meta',
      textContent: `${withLength(f)} · ${f.link ? f.source.label : aboutLine(f.source)}`,
    }),
    ...(spoken ? [el('div', { className: 'meta', textContent: spoken })] : []),
    ...(seen ? [el('div', { className: 'seen' }, el('i', { style: `width:${seen * 100}%` }))] : []),
  );
  const pick = el(
    'select',
    { title: 'Copy a Subtitle Link' },
    el('option', { value: '', textContent: `Copy Subtitles (${f.subs.length})` }),
    ...f.subs.map((s, i) => el('option', { value: String(i), textContent: pretty(s.label) })),
  );
  pick.onchange = () => {
    copyJellyfinSubtitle(f, f.subs[pick.value]);
    pick.value = '';
  };
  return el(
    'div',
    { className: 'row' },
    info,
    el('button', {
      className: 'primary',
      textContent: seen > 0.01 && seen < 0.95 ? 'Continue' : 'Watch',
      disabled: !playable(f),
      onclick: () => watch(f),
    }),
    ...tellPlugins('buttons', f).flat(),
    ...(f.subs.length ? [pick] : []),
  );
}

function accessFields(access = 'me', people = []) {
  const choices = { me: 'Only Me', all: 'Everyone Here', some: 'Only These People' };
  const who = el(
    'select',
    {},
    ...Object.entries(choices).map(([value, textContent]) => el('option', { value, textContent })),
  );
  const names = el('input', {
    value: people.join(', '),
    placeholder: 'Usernames, separated by commas',
    ariaLabel: 'Usernames',
    autocapitalize: 'none',
    autocomplete: 'off',
  });
  who.value = access;
  const show = () => (names.hidden = who.value !== 'some');
  who.onchange = show;
  show();
  return {
    rows: [el('label', { textContent: 'Who Can Watch' }, who), names],
    value: () => ({ access: who.value, people: names.value }),
  };
}
const CONVERTERS = {
  host: ['This Server', ['host']],
  host_first: ['This Server First, Then My Own', ['host', 'jellyfin']],
  jellyfin_first: ['My Own First, Then This Server', ['jellyfin', 'host']],
  jellyfin: ['My Own Server', ['jellyfin']],
};
const KINDS = { jellyfin: 'Jellyfin', silo: 'Silo' };
// how much the owner wants to play from their server at the same time
function limitFields({ streams = 0, transcodes = 0 } = {}) {
  const row = (label, value) =>
    field(label, { type: 'number', min: 1, max: 99, step: 1, value: value || '', placeholder: 'No Limit' });
  const [streamRow, most] = row('Most Streams at the Same Time', streams),
    [convertRow, mostConverted] = row('Most Conversions by My Own Server at the Same Time', transcodes);
  const note = el('p', {
    className: 'meta',
    textContent:
      'What this server converts counts as one stream, no matter how many watch it together in VRChat. When players connect straight to your server, everyone counts.',
  });
  return {
    rows: [streamRow, convertRow, note],
    value: () => ({ streams: most.value, transcodes: mostConverted.value }),
  };
}
function linkFields(convert, direct, kind) {
  const choice = (options) =>
    el(
      'select',
      {},
      ...Object.entries(options).map(([value, textContent]) => el('option', { value, textContent })),
    );
  const who = choice(Object.fromEntries(Object.entries(CONVERTERS).map(([k, [name]]) => [k, name]))),
    links = choice({ off: 'Off', mp4: 'On' }),
    note = el('p', { className: 'meta' });
  who.value = convert;
  links.value = direct === 'off' ? 'off' : 'mp4';
  const explain = () => {
    const text = [];
    if (who.value !== 'host' && kind !== 'silo')
      text.push(
        'Links to videos a Jellyfin converts contain the key of the account you added, so anyone with a link could watch everything that account can. Removing the server here ends the key.',
      );
    if (who.value !== 'host' && kind !== 'jellyfin')
      text.push('A Silo gives every player an address for only that video, without the key.');
    if (links.value !== 'off') {
      text.push(
        'Players and posters come straight from your server, so the people you share it with and those with a link can see its address.',
      );
      if (who.value === 'host')
        text.push('Only MP4 files that need no converting work while the host is off.');
    }
    note.textContent = text.join(' ');
  };
  who.onchange = links.onchange = explain;
  explain();
  return {
    rows: [
      el('label', { textContent: 'Who Converts Videos That Need It' }, who),
      ...(jelly.hosting || jelly.offline
        ? [el('label', { textContent: 'Works While the Host Is Offline' }, links)]
        : []),
      note,
    ],
    value: () => ({ convert: who.value, direct: links.value }),
  };
}
// why shared ones are missing while the host is off, and who can change that
function restingNote() {
  const resting = jelly.offline ? jelly.servers.filter((s) => s.direct === 'off') : [];
  if (!resting.length) return '';
  const names = resting.map((s) => s.name).join(', ');
  const owners = [...new Set(resting.filter((s) => !s.mine).map((s) => s.owner))];
  const how = [
    resting.some((s) => s.mine) && 'Open My Servers to turn yours on now.',
    owners.length && `${owners.join(' and ')} can turn theirs on under My Servers.`,
  ];
  return `Only available while the host is online: ${names}. ${how.filter(Boolean).join(' ')}`;
}
function howMany(s) {
  if (s.error) return s.error;
  const n = `${s.count.toLocaleString()} ${s.big ? 'Title' : 'File'}${s.count === 1 ? '' : 's'}`;
  if (!s.reading) return n;
  return 'Reading Its Library, You Can Close This' + (s.count ? ` · ${n} so Far` : '');
}
function myServer(s) {
  const access = accessFields(s.access, s.people),
    links = linkFields(s.convert || 'host', s.direct || 'off', s.kind),
    limits = limitFields(s);
  const tv = el('input', { type: 'checkbox', role: 'switch', checked: s.iptv });
  // apps ask for everything at once
  const inApps = s.big
    ? el('p', { className: 'meta', textContent: 'Its library is too big for IPTV apps.' })
    : el('label', { className: 'tick' }, tv, 'Show in IPTV Apps');
  const remove = el('button', { textContent: 'Remove' });
  remove.onclick = async () => {
    if (
      !(await sure(
        `Remove ${s.name}?`,
        `It leaves this website. Nothing on your ${KINDS[s.kind] || 'server'} changes.`,
        'Remove',
      ))
    )
      return;
    try {
      await changeJellyfin('remove', { id: s.id });
      openJellyfins();
    } catch (e) {
      toast(e.message);
    }
  };
  const about = el(
    'div',
    {},
    el('span', { textContent: s.name }),
    el('div', { className: 'meta', textContent: [KINDS[s.kind], s.address].filter(Boolean).join(' · ') }),
    el('div', { className: 'meta', textContent: howMany(s) }),
  );
  if (jelly.offline) {
    // the host has the key of this account, so changing it from here needs a new sign-in
    const [userRow, username] = field('Username on That Server', { required: true }),
      [passwordRow, password] = field('Password on That Server', { type: 'password' });
    const text = [
      s.direct === 'off' && 'Only Works While the Host Is Online',
      s.waiting && 'Saved Here, the Host Takes It Over Later',
    ];
    about.append(el('div', { className: 'meta', textContent: text.filter(Boolean).join(' · ') }));
    const later = linkFields(...(s.direct === 'off' ? ['host_first', 'mp4'] : [s.convert, s.direct]), s.kind);
    const form = stackForm('Save', [userRow, passwordRow, ...access.rows, ...later.rows, ...limits.rows], async () => {
      await changeJellyfin('add', {
        address: s.address,
        username: username.value,
        password: password.value,
        ...access.value(),
        ...later.value(),
        ...limits.value(),
      });
      toast('Saved');
      openJellyfins();
    });
    form.hidden = true;
    const change = el('button', { textContent: s.direct === 'off' ? 'Turn On Now' : 'Change' });
    change.onclick = () => {
      form.hidden = false;
      change.remove();
      username.focus();
    };
    return el('div', { className: 'row' }, about, change, remove, form);
  }
  return el(
    'div',
    { className: 'row' },
    about,
    remove,
    stackForm(
      'Save',
      [...access.rows, inApps, ...links.rows, ...limits.rows],
      async () => {
        await changeJellyfin('share', {
          id: s.id,
          ...access.value(),
          ...links.value(),
          ...limits.value(),
          iptv: tv.checked,
        });
        toast('Saved');
      },
    ),
  );
}
function accountHelp() {
  const list = (title, items) => [
    el('b', { textContent: title }),
    el('ul', {}, ...items.map((textContent) => el('li', { textContent }))),
  ];
  return el(
    'div',
    { className: 'notice help' },
    el('b', { textContent: 'Do not use your admin account. ' }),
    'Make a new user on your server only for this website. Links to videos your Jellyfin converts include its key.',
    el(
      'details',
      {},
      el('summary', { textContent: 'Recommended Permissions in Jellyfin' }),
      el('p', {
        textContent: 'In Jellyfin open Dashboard > Users, add a user with its own password and set:',
      }),
      ...list('Turn On', [
        'Allow remote connections to this server',
        'Allow media playback',
        'Allow audio playback that requires transcoding',
        'Allow video playback that requires transcoding',
        'Allow video playback that requires conversion without re-encoding',
      ]),
      ...list('Turn Off', [
        'Allow this user to manage the server',
        'Allow this user to manage collections and subtitles',
        'Allow media deletion',
        'Allow media downloads (not needed, not even when this server converts)',
        'Live TV access and recording management',
        'Remote control of other users and shared devices',
      ]),
      el('p', {
        textContent:
          'Under Library Access, untick Enable access to all libraries and pick only the ones you want to share.',
      }),
    ),
    el(
      'details',
      {},
      el('summary', { textContent: 'How to Add a Silo' }),
      el(
        'ul',
        {},
        ...[
          'Use the address of its website, the CDN one or the one for Jellyfin apps. All of them work.',
          'It has to be open for Jellyfin apps. Awoovie finds that address by itself, and videos come from there.',
          'If the account has several profiles, type the username as account#Profile.',
          'Silo has no music.',
        ].map((textContent) => el('li', { textContent })),
      ),
    ),
  );
}
function openJellyfins() {
  shownTitle = null;
  const [addressRow, address] = field('Address', {
      placeholder: 'https://media.example.com',
      required: true,
    }),
    [userRow, username] = field('Username on That Server', { required: true }),
    [passwordRow, password] = field('Password on That Server', { type: 'password' }),
    open = el('p', {
      className: 'wrong',
      hidden: true,
      textContent:
        'This address starts with http, so the password and videos travel unprotected. Use https if you can.',
    }),
    access = accessFields(),
    away = jelly.offline || jelly.hosting,
    links = away ? linkFields('host_first', 'mp4') : linkFields('host', 'off'),
    limits = limitFields();
  address.oninput = () => (open.hidden = !/^\s*http:/i.test(address.value));
  const add = async () => {
    await changeJellyfin('add', {
      address: address.value,
      username: username.value,
      password: password.value,
      ...access.value(),
      ...links.value(),
      ...limits.value(),
    });
    toast('Added. Its library loads in the background.');
    openJellyfins();
  };
  $('dlg').replaceChildren(
    heading('My Servers'),
    ...jelly.servers.filter((s) => s.mine).map(myServer),
    el('h3', { textContent: 'Add a Jellyfin or Silo' }),
    accountHelp(),
    el('p', {
      className: 'meta',
      textContent:
        'Your password is used once to sign in and is not saved. You choose who can watch, and can change it at any time.',
    }),
    stackForm('Add', [addressRow, open, userRow, passwordRow, ...access.rows, ...links.rows, ...limits.rows], add),
  );
  showSheet();
}

// and when the jellyfin it comes from does
async function fromJellyfin(file) {
  const playlist = (await jellyfinLink(file)) + '?only=jellyfin&page=' + thisPage;
  if (NATIVE_HLS) return { playlist };
  const read = async (address) => {
    const r = await fetch(address);
    if (!r.ok) throw new Error();
    return r.text();
  };
  // a Jellyfin has another playlist behind it, a Silo sometimes too
  const first = (await read(playlist + '&parts=mp4')).trim(),
    main = first.includes('#EXT-X-STREAM-INF') ? first.split('\n').pop() : playlist,
    list = main === playlist ? first : await read(main),
    init = list.match(/#EXT-X-MAP:URI="([^"]+)"/)?.[1],
    parts = [];
  let end = 0;
  for (const [, seconds, address] of list.matchAll(/#EXTINF:([\d.]+)[^\n]*\n(?:#[^\n]*\n)*([^#\s]\S*)/g))
    parts.push({ address: new URL(address, main).href, end: (end += Number(seconds)) });
  // a Silo only makes pieces that the browser has to play by itself when it converts the picture
  if (!init && parts.length && video.canPlayType('application/vnd.apple.mpegurl'))
    return { playlist: playlist + '&parts=mp4', native: true };
  if (!init || !parts.length) throw new Error();
  return { playlist, init: new URL(init, main).href, parts, duration: end, audio: !!file.source.audio };
}

// for owners who limit how much plays at the same time, players that are gone make room for others
setInterval(() => {
  if (!now?.file.server) return;
  const done = jelly.offline
    ? fetch('api/jellyfin.php?' + new URLSearchParams({ stay: now.file.url, page: thisPage }))
    : ask(`web/jellyfin/stay/${now.file.url}?page=${thisPage}`);
  done.catch(() => {});
}, 20000);

if (koreanTab()) {
  const kinds = { korean: 'Korean', 'korean-movie': 'Korean Movies', 'korean-tv': 'Korean Series' };
  for (const [value, textContent] of Object.entries(kinds)) $('type').append(el('option', { value, textContent }));
}
for (const id of ['server', 'type']) $(id).onchange = () => draw();
$('manage').onclick = openJellyfins;

addPlugin(pluginId, {
  controls: ['server', 'type', 'manage'],
  // someone may look for one video, by its code
  load: (code) =>
    loadJellyfin()
      .then(() => code && bringBack(code))
      .catch(() => {}),
  // the files of a title that nobody has opened here yet
  async files(t) {
    if (!t.server || !t.id) return;
    if (Date.now() - (opened.get(t.key)?.when || 0) < 600000) return;
    const r = await askAbout('title', `${t.server}/${t.id}`, t.kind === 'tv' ? '&tv=1' : '');
    if (r.status === 401) signIn();
    if (!r.ok) throw new Error('Could not load. Try again.');
    const { items } = await r.json();
    if (items.length) return putFiles(items);
    Object.assign(t, { closed: false, files: [] });
  },
  refresh: () => loadJellyfin().catch(() => {}),
  entered() {
    if (showsJellyfin())
      loadJellyfin().catch(() => offline || filter !== pluginId || toast('Could not load. Try again.'));
  },
  connection(down) {
    if (down ? hosted && showsJellyfin() : jelly.offline) loadJellyfin().catch(() => {});
  },
  list: () => jelly.titles,
  // what the window with details says about a title
  async about(t) {
    if (!t.server) return null;
    const r = await askAbout('about', t.id ? `${t.server}/${t.id}` : t.files[0].url);
    return r.ok ? r.json() : {};
  },
  shows(t) {
    const kind = $('type').value,
      server = $('server').value;
    return (!kind || TYPES[kind](t)) && (!server || t.server === server);
  },
  nothing: restingNote,
  sign: () => !jelly.servers.length && ['people', 'Nobody has shared a server with you yet.', true],
  row: jellyfinRow,
  link: (f, use) =>
    f.server && jellyfinLink(f, use).then((url) => (f.link && !use ? `${url}?page=${thisPage}` : url)),
  // what it says when a video does not play
  async problem(f) {
    if (!f.server) return '';
    const about = jelly.offline
      ? await fetch('api/jellyfin.php?room=' + f.url)
      : await ask(`web/jellyfin/room/${f.url}?page=${thisPage}`);
    const { full } = about.ok ? await about.json() : {};
    return full ? 'This server already plays as much as its owner allows. Try again later.' : '';
  },
  stream: (f, who) => who === 'jellyfin' && fromJellyfin(f),
  converters(f) {
    // in the order the owner chose
    const server = jelly.servers.find((s) => s.id === f.server);
    const order = server ? CONVERTERS[server.convert || 'host'][1] : ['host'];
    if (f.link) return order.filter((who) => who === 'jellyfin');
    return order.filter((who) => who !== 'host' || status.transcode);
  },
  menu: () => [['My Servers', openJellyfins, tabShown(pluginId)]],
});
