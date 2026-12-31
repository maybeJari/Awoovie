// the Plugins page of the app. A plugin with an app.js can add something of its own under its settings.
const panels = new Map(),
  opened = new Set();
let addons = [];
const addPanel = (id, draw) => panels.set(id, draw);
const askPlugin = (id, ask, data = {}) => api('plugin_ask', { id, do: ask, data });

async function loadPlugins() {
  const { plugins, strange, folder, check, install } = await api('plugins');
  addons = plugins;
  $('pauto').checked = check;
  $('palone').checked = install;
  $('palone').disabled = !check;
  $('pfolder').textContent = folder;
  $('pstrange').replaceChildren(
    ...strange.map((s) => el('p', { className: 'bad', textContent: `${s.folder}: ${s.error}` })),
  );
  $('plist').replaceChildren(...plugins.map(pluginCard));
  drawEarly();
}
function pluginIcon(icon) {
  const box = el('span', { className: 'picon' });
  if (!icon) box.textContent = '?';
  else if (icon.plain) box.append(el('i', { style: `--icon:url(${icon.url})` }));
  else box.append(el('img', { src: icon.url, alt: '' }));
  return box;
}
// a button that waits for what it does, with the text it has in the meantime
function working(textContent, busy, run, className = '') {
  const b = el('button', { type: 'button', textContent, className });
  b.onclick = async () => {
    b.disabled = true;
    b.textContent = busy;
    try {
      await run();
    } catch {
      // api() has shown it already
    } finally {
      b.disabled = false;
      b.textContent = textContent;
    }
  };
  return b;
}
function pluginCard(p) {
  // a pre-release that can't be turned on needs a way back to the stable version
  const adjustable = p.on
    ? p.settings.length || panels.has(p.id) || hasBoth(p)
    : (p.wants_early || p.early_version) && hasBoth(p);
  const details = el('div', { className: 'pdetails', hidden: !opened.has(p.id) || !adjustable });
  const toggle = el('input', { type: 'checkbox', className: 'switch', checked: p.on, ariaLabel: p.name });
  // the app keeps it on while another plugin needs it. A switch that is off itself shows no tooltip
  const usedBy = (p.on && p.used_by) || [],
    locked = el('span', { className: 'plock' }, toggle);
  if (usedBy.length) {
    toggle.disabled = true;
    const [use, those] = usedBy.length > 1 ? ['use', 'those'] : ['uses', 'that'];
    locked.title = `${namesOf(usedBy)} ${use} this plugin as a dependency. Turn ${those} off first.`;
  }
  toggle.onchange = async () => {
    toggle.disabled = true;
    try {
      await togglePlugin(p, toggle.checked);
    } finally {
      await loadPlugins();
    }
  };
  const more = el('button', { type: 'button', textContent: 'Settings' });
  more.hidden = !adjustable;
  more.setAttribute('aria-expanded', !details.hidden);
  more.onclick = () => {
    details.hidden = !details.hidden;
    more.setAttribute('aria-expanded', !details.hidden);
    details.hidden ? opened.delete(p.id) : opened.add(p.id);
    if (!details.hidden) fillDetails(details, p);
  };
  if (!details.hidden) fillDetails(details, p);
  const about = [`Version ${p.version}`, p.author && `by ${p.author}`].filter(Boolean).join(' ');
  const needs = p.app ? `Awoovie ${p.app} or Newer` : 'Lowest App Version Not Given';
  const line = el('small', { className: 'dim' }, `${about} · ${needs}`);
  if (p.github)
    line.append(
      ' · ',
      el('a', { href: p.github, target: '_blank', rel: 'noopener', textContent: 'GitHub' }),
    );
  if (p.local) line.append(' · From This PC');
  if (p.problem) line.append(` · ${p.problem}`);
  const kind = p.early ? 'Pre-Release' : p.bundled ? 'Stable' : 'Community';
  const update = working(
    `Update to ${p.new}`,
    'Updating…',
    async () => {
      if (!p.bundled && !(await sure(`Update ${p.name}?`, warning(p), 'Update', false))) return;
      await api('plugin_update', { id: p.id });
      say(`${p.name} was updated`);
      await pluginsChanged(p.script);
    },
    'primary',
  );
  update.hidden = remote || !p.new;
  const remove = working('Remove', 'Removing…', async () => {
    const lost = 'Its settings and the files it keeps are deleted too.';
    if (!(await sure(`Remove ${p.name}?`, lost, 'Remove'))) return;
    await api('plugin_remove', { id: p.id });
    await pluginsChanged(p.on && p.script);
  });
  remove.classList.add('danger');
  // someone's own plugin in the folder for development would be back with the next load
  remove.hidden = remote || p.bundled || (p.local && !p.early);
  return el(
    'div',
    { className: 'group plugin' + (p.on ? '' : ' off') },
    pluginIcon(p.icon),
    el(
      'div',
      { className: 'pabout' },
      el(
        'b',
        { textContent: p.name },
        el('span', { className: 'ptag ' + kind.toLowerCase(), textContent: kind }),
      ),
      ...(p.description ? [el('span', { textContent: p.description })] : []),
      line,
      ...(p.bundled && !p.early
        ? []
        : [
            el('span', {
              className: 'thirdparty',
              textContent: p.early
                ? 'Not confirmed to work with the stable version.'
                : 'Not made or checked by Awoovie. Use at your own risk.',
            }),
          ]),
      ...(p.early_version && hasBoth(p)
        ? [
            el('span', {
              className: 'thirdparty',
              textContent: `Pre-release ${p.early_version} is available. You can switch to it under Settings.`,
            }),
          ]
        : []),
      ...(p.needs?.length
        ? [
            el('small', {
              className: 'dim',
              textContent: `Needs ${namesOf(p.needs.map((n) => n.name))}`,
            }),
          ]
        : []),
      ...(usedBy.length
        ? [el('small', { className: 'dim', textContent: `Used by ${namesOf(usedBy)}`, title: locked.title })]
        : []),
      ...(p.error ? [el('span', { className: 'bad', textContent: p.error })] : []),
    ),
    el('div', { className: 'pactions' }, update, more, remove, locked),
    details,
  );
}
const TRUST =
  'This is a community plugin. It is not made or checked by Awoovie, you use it at your own risk. ' +
  'It can do everything Awoovie can on this PC, and sees what your visitors do. ' +
  'Only use plugins from people you trust.';
const EARLY =
  'This plugin is not confirmed to work with the stable version of Awoovie. ' +
  'It may become part of the stable version in the future.';
// some that come with the app have a stable and a pre-release version
const hasBoth = (p) => p.has_early && !remote;
const warning = (p) => (p.early ? EARLY : TRUST);
const namesOf = (names) => names.join(', ').replace(/, ([^,]*)$/, ' and $1');
async function togglePlugin(p, on) {
  const missing = on ? (p.needs || []).filter((n) => !n.on) : [];
  if (missing.length) {
    const names = namesOf(missing.map((n) => n.name)),
      more = missing.length > 1;
    const text =
      `${p.name} requires ${names} as ${more ? 'dependencies' : 'a dependency'}. ` +
      `${more ? 'They are' : 'It is'} turned on too, and ${more ? 'stay' : 'stays'} on while ${p.name} is on.` +
      (p.bundled ? '' : ` ${warning(p)}`);
    if (!(await sure(`Turn On ${p.name} and ${names}?`, text, 'Turn On', false))) return;
  } else if (on && !p.bundled && !(await sure(`Turn On ${p.name}?`, warning(p), 'Turn On', false))) return;
  await api('plugin_toggle', { id: p.id, on });
  if (missing.length) say(`Turned on ${namesOf([p.name, ...missing.map((n) => n.name)])}`);
  // the others can have an app.js as well
  await pluginsChanged(p.script || missing.some((n) => n.script));
}
// what its app.js adds only comes and goes when the page is opened again
async function pluginsChanged(script) {
  await loadPlugins();
  if (away || hosted || !script) return;
  sessionStorage.setItem('open-tab', 'plugins');
  location.reload();
}
function fillDetails(box, p) {
  const form = el('form', { className: 'pform' });
  for (const f of p.settings) {
    const id = `plugin-${p.id}-${f.key}`;
    const input = f.choices
      ? el(
          'select',
          { id, name: f.key },
          ...Object.entries(f.choices).map(([value, textContent]) => el('option', { value, textContent })),
        )
      : el('input', { id, name: f.key, type: { check: 'checkbox', folder: 'text' }[f.type] || f.type });
    if (f.type === 'check') input.checked = f.value;
    else input.value = f.value;
    if (f.type === 'password') {
      input.autocomplete = 'new-password';
      if (f.filled) input.placeholder = 'Empty = Keep';
    }
    form.append(
      el(
        'div',
        { className: 'field' },
        el('label', { htmlFor: id, textContent: f.label }),
        f.type === 'folder' ? browse(input) : input,
      ),
    );
  }
  if (p.settings.length)
    form.append(el('div', { className: 'bar' }, el('button', { className: 'primary', textContent: 'Save' })));
  form.onsubmit = async (e) => {
    e.preventDefault();
    const settings = {};
    for (const i of form.querySelectorAll('input, select'))
      settings[i.name] = i.type === 'checkbox' ? i.checked : i.value;
    await api('plugin_save', { id: p.id, settings });
    say('Saved');
    loadPlugins();
  };
  const own = el('div');
  box.replaceChildren(...(p.settings.length ? [form] : []), ...(hasBoth(p) ? [versionChoice(p)] : []), own);
  try {
    panels.get(p.id)?.(own);
  } catch (error) {
    own.append(el('p', { className: 'bad', textContent: String(error) }));
  }
}

function versionChoice(p) {
  const id = `plugin-${p.id}-early`;
  const input = el('input', { type: 'checkbox', className: 'switch', id, checked: p.wants_early });
  input.onchange = async () => {
    const early = input.checked;
    input.disabled = true;
    try {
      const title = `Use the Pre-Release Version of ${p.name}?`;
      if (early && !(await sure(title, UNSURE, 'Use Pre-Release', false))) return;
      const now = await api('plugin_choose', { id: p.id, early });
      if (!early)
        say(
          now.early
            ? `${p.name} came with this pre-release of Awoovie. You get its stable version with an update.`
            : `${p.name} uses the stable version`,
        );
      else if (now.early) say(`${p.name} uses version ${now.version}`);
      else say(`${p.name} has no newer pre-release version yet. You are offered the next one.`);
      if (now.version !== p.version) await pluginsChanged(p.script);
    } finally {
      await loadPlugins();
    }
  };
  return el(
    'div',
    { className: 'field' },
    el('label', { htmlFor: id, textContent: 'Use Pre-Release Version' }),
    input,
  );
}
const UNSURE =
  'Pre-release versions are not confirmed to work with the stable version of Awoovie. ' +
  'What is new in them may become part of the stable version in the future.';

// the pre-release plugins, null until someone wants to see them
let early = null;
function drawEarly() {
  if (!early) return;
  $('pearlylist').replaceChildren(
    ...(early.length
      ? early.map(earlyRow)
      : [el('p', { className: 'dim', textContent: 'There are no pre-release plugins right now.' })]),
  );
}
function earlyRow(p) {
  const here = addons.some((a) => a.id === p.id);
  const install = working(
    here ? 'Installed' : 'Install',
    'Installing…',
    async () => {
      await (p.link ? api('plugin_add', { link: p.link }) : api('plugin_add_local', { id: p.id }));
      say(`${p.name} was installed. Turn it on in the list when you want to use it.`);
      await loadPlugins();
    },
    'primary',
  );
  install.disabled = here || !p.fits;
  const needs = p.app ? `Needs Awoovie ${p.app} or Newer` : 'Lowest App Version Not Given';
  return el(
    'div',
    { className: 'earlyplugin' },
    el(
      'div',
      { className: 'pabout' },
      el('b', { textContent: p.name }),
      ...(p.description ? [el('span', { textContent: p.description })] : []),
      el('small', {
        className: p.fits ? 'dim' : 'bad',
        textContent: `Version ${p.version} · ${needs}`,
      }),
    ),
    install,
  );
}
$('pearlyshow').replaceWith(
  working('Show Plugins', 'Looking…', async () => {
    early = (await api('plugin_early')).plugins;
    await loadPlugins();
  }),
);

for (const id of ['paddbar', 'pearly', 'pmaker', 'pautolabel', 'palonelabel']) $(id).hidden = remote;
async function addAddon(name, data) {
  const buttons = $('padd').querySelectorAll('button');
  for (const b of buttons) b.disabled = true;
  try {
    await api(name, data);
    $('plink').value = '';
    say('Added. Turn it on in the list when you want to use it.');
    await loadPlugins();
  } finally {
    for (const b of buttons) b.disabled = false;
  }
}
$('padd').onsubmit = (e) => {
  e.preventDefault();
  return addAddon('plugin_add', { link: $('plink').value.trim() });
};
$('pzip').onclick = () => $('pfile').click();
$('pfile').onchange = async () => {
  const [file] = $('pfile').files;
  if (!file) return;
  const zip = await new Promise((done, failed) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => failed(reader.error);
    reader.readAsDataURL(file);
  });
  // the same file can be chosen again
  $('pfile').value = '';
  await addAddon('plugin_zip', { zip });
};
const checkButton = working(
  'Check Now',
  'Checking…',
  async () => {
    try {
      await api('plugin_check');
    } finally {
      // some can be checked before GitHub stops answering
      await loadPlugins();
    }
    if (!addons.some((p) => p.new)) say('No plugin updates');
  },
  'needs-host',
);
checkButton.hidden = remote;
$('pcheck').replaceWith(checkButton);
for (const [id, name] of [
  ['pauto', 'check_plugins'],
  ['palone', 'install_plugins'],
])
  $(id).onchange = async () => {
    $(id).disabled = true;
    try {
      await api('save', { [name]: $(id).checked });
    } finally {
      $(id).disabled = false;
      loadPlugins();
    }
  };
$('popen').onclick = () => api('plugin_folder');
$('preload').onclick = async () => {
  await api('plugin_reload');
  sessionStorage.setItem('open-tab', 'plugins');
  location.reload();
};
const openAgain = sessionStorage.getItem('open-tab');
if (openAgain) {
  sessionStorage.removeItem('open-tab');
  $('tabs').querySelector(`[data-tab=${openAgain}]`).click();
}
