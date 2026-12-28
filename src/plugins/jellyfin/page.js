// the Jellyfin tab
// it fills in jelly from plugins.js, because the All tab and Continue Watching show these titles too

function setJellyfin({ servers, items, mark, hosting = false }, offline = false) {
  const gone = jelly.servers.find((s) => !servers.some((n) => n.id === s.id) && inUse(s));
  jelly.run++;
  Object.assign(jelly, { servers, titles: group(items), busy: false, hosting, offline, mark });
  const old = $('server').value;
  $('server').replaceChildren(
    el('option', { value: '', textContent: 'All Jellyfins' }),
    ...servers.map((s) =>
      el('option', { value: s.id, textContent: `${s.name} (${s.mine ? 'Mine' : s.owner})` }),
    ),
  );
  if (servers.some((s) => s.id === old)) $('server').value = old;
  draw();
  if (!gone) return;
  if (now) {
    history.replaceState(null, '', location.pathname);
    cameFromHere = false;
    playerStop();
    $('player').close();
  }
  if ($('dlg').open) closeSheet();
  toast(`${gone.name} is no longer shared with you`);
}
// someone is looking at one of its titles or watching it
const inUse = (s) =>
  now?.file.server === s.id ||
  ($('dlg').open && jelly.titles.some((t) => t.key === shownTitle && t.server === s.id));
// the All tab has them too
const showsJellyfin = () => ['all', 'jellyfin'].includes(filter);
async function loadJellyfin() {
  const run = ++jelly.run,
    have = '?have=' + jelly.mark;
  // an answer from before a change made here is too old
  const use = async (r, offline) => {
    if (r.status === 204) return;
    const data = await r.json();
    if (run === jelly.run) setJellyfin(data, offline);
  };
  if (!jelly.mark && filter === 'jellyfin') {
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
    if (jelly.busy && run === jelly.run) {
      jelly.busy = false;
      draw();
    }
  }
}
// new ones show up and removed ones go away without a reload
let rounds = 0;
function keepJellyfin() {
  if (document.hidden || !(now ? now.file?.server : showsJellyfin())) return;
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
function jellyfinRow(f) {
  const seen = progress(f);
  const info = el(
    'div',
    {},
    el('span', { textContent: [episode(f), f.name].filter(Boolean).join(' · ') }),
    el('div', {
      className: 'meta',
      textContent: `${withLength(f)} · ${f.link ? f.source.label : aboutLine(f.source)}`,
    }),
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
  host_first: ['This Server First, Then My Jellyfin', ['host', 'jellyfin']],
  jellyfin_first: ['My Jellyfin First, Then This Server', ['jellyfin', 'host']],
  jellyfin: ['My Jellyfin', ['jellyfin']],
};
function linkFields(convert, direct) {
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
    if (who.value !== 'host')
      text.push(
        'Links to videos your Jellyfin converts contain the key of the Jellyfin account you added, so anyone with a link could watch everything that account can. Removing this Jellyfin here ends the key.',
      );
    if (links.value !== 'off') {
      text.push('Players connect straight to your Jellyfin, so people with a link can see its address.');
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
    resting.some((s) => s.mine) && 'Open My Jellyfin to turn yours on now.',
    owners.length && `${owners.join(' and ')} can turn theirs on under My Jellyfin.`,
  ];
  return `Only available while the host is online: ${names}. ${how.filter(Boolean).join(' ')}`;
}
function myJellyfin(s) {
  const access = accessFields(s.access, s.people),
    links = linkFields(s.convert || 'host', s.direct || 'off');
  const tv = el('input', { type: 'checkbox', role: 'switch', checked: s.iptv });
  const remove = el('button', { textContent: 'Remove' });
  remove.onclick = async () => {
    if (
      !(await sure(
        `Remove ${s.name}?`,
        'It leaves this website. Nothing on your Jellyfin changes.',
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
    el('div', { className: 'meta', textContent: s.address }),
    el('div', { className: 'meta', textContent: s.error || `${s.count} File${s.count === 1 ? '' : 's'}` }),
  );
  if (jelly.offline) {
    // the host has the key of this account, so changing it from here needs a new sign-in
    const [userRow, username] = field('Jellyfin Username', { required: true }),
      [passwordRow, password] = field('Jellyfin Password', { type: 'password' });
    const text = [
      s.direct === 'off' && 'Only Works While the Host Is Online',
      s.waiting && 'Saved Here, the Host Takes It Over Later',
    ];
    about.append(el('div', { className: 'meta', textContent: text.filter(Boolean).join(' · ') }));
    const later = linkFields(...(s.direct === 'off' ? ['host_first', 'mp4'] : [s.convert, s.direct]));
    const form = stackForm('Save', [userRow, passwordRow, ...access.rows, ...later.rows], async () => {
      await changeJellyfin('add', {
        address: s.address,
        username: username.value,
        password: password.value,
        ...access.value(),
        ...later.value(),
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
      [...access.rows, el('label', { className: 'tick' }, tv, 'Show in IPTV Apps'), ...links.rows],
      async () => {
        await changeJellyfin('share', {
          id: s.id,
          ...access.value(),
          ...links.value(),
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
    'Make a new Jellyfin user only for this website, because links can include its key.',
    el(
      'details',
      {},
      el('summary', { textContent: 'Recommended Permissions' }),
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
  );
}
function openJellyfins() {
  shownTitle = null;
  const [addressRow, address] = field('Address', {
      placeholder: 'https://jellyfin.example.com',
      required: true,
    }),
    [userRow, username] = field('Jellyfin Username', { required: true }),
    [passwordRow, password] = field('Jellyfin Password', { type: 'password' }),
    open = el('p', {
      className: 'wrong',
      hidden: true,
      textContent:
        'This address starts with http, so the password and videos travel unprotected. Use https if you can.',
    }),
    access = accessFields(),
    away = jelly.offline || jelly.hosting,
    links = away ? linkFields('host_first', 'mp4') : linkFields('host', 'off');
  address.oninput = () => (open.hidden = !/^\s*http:/i.test(address.value));
  const add = async () => {
    await changeJellyfin('add', {
      address: address.value,
      username: username.value,
      password: password.value,
      ...access.value(),
      ...links.value(),
    });
    toast('Added');
    openJellyfins();
  };
  $('dlg').replaceChildren(
    heading('My Jellyfin'),
    ...jelly.servers.filter((s) => s.mine).map(myJellyfin),
    el('h3', { textContent: 'Add a Jellyfin' }),
    accountHelp(),
    el('p', {
      className: 'meta',
      textContent:
        'Your password is used once to sign in and is not saved. You choose who can watch, and can change it at any time.',
    }),
    stackForm('Add', [addressRow, open, userRow, passwordRow, ...access.rows, ...links.rows], add),
  );
  showSheet();
}

// and when the jellyfin it comes from does
async function fromJellyfin(file) {
  const playlist = (await jellyfinLink(file)) + '?only=jellyfin';
  if (NATIVE_HLS) return { playlist };
  const read = async (address) => {
    const r = await fetch(address);
    if (!r.ok) throw new Error();
    return r.text();
  };
  const main = (await read(playlist + '&parts=mp4')).trim().split('\n').pop(),
    list = await read(main),
    init = list.match(/#EXT-X-MAP:URI="([^"]+)"/)?.[1],
    parts = [];
  let end = 0;
  for (const [, seconds, address] of list.matchAll(/#EXTINF:([\d.]+)[^\n]*\n(?:#[^\n]*\n)*([^#\s]\S*)/g))
    parts.push({ address: new URL(address, main).href, end: (end += Number(seconds)) });
  if (!init || !parts.length) throw new Error();
  return { playlist, init: new URL(init, main).href, parts, duration: end, audio: !!file.source.audio };
}

for (const id of ['server', 'type']) $(id).onchange = () => draw();
$('manage').onclick = openJellyfins;

addPlugin(pluginId, {
  controls: ['server', 'type', 'manage'],
  load: () => loadJellyfin().catch(() => {}),
  refresh: () => loadJellyfin().catch(() => {}),
  entered() {
    if (showsJellyfin())
      loadJellyfin().catch(() => offline || filter === 'all' || toast('Could not load. Try again.'));
  },
  connection(down) {
    if (down ? hosted && showsJellyfin() : jelly.offline) loadJellyfin().catch(() => {});
  },
  list: () => jelly.titles,
  shows(t) {
    const kind = $('type').value,
      server = $('server').value;
    return (!kind || TYPES[kind](t)) && (!server || t.server === server);
  },
  nothing: restingNote,
  sign: () => !jelly.servers.length && ['people', 'Nobody has shared a Jellyfin with you yet.', true],
  row: jellyfinRow,
  link: (f, use) => f.server && jellyfinLink(f, use),
  stream: (f, who) => who === 'jellyfin' && fromJellyfin(f),
  converters(f) {
    // in the order the owner chose
    const server = jelly.servers.find((s) => s.id === f.server);
    const order = server ? CONVERTERS[server.convert || 'host'][1] : ['host'];
    if (f.link) return order.filter((who) => who === 'jellyfin');
    return order.filter((who) => who !== 'host' || status.transcode);
  },
  menu: () => [['My Jellyfin', openJellyfins, tabShown('jellyfin')]],
});
