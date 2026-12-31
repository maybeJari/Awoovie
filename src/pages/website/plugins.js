// what plugins add to the page. Each has a page.js that calls addPlugin(), see docs/plugins.md
const plugins = new Map();
// whether one of them has a place of its own for these titles, "korean" for example
const keepsApart = (what) => [...plugins.values()].some((p) => p.keepsApart === what);
// titles that come from somewhere else than this server, a plugin fills it in
const jelly = { servers: [], titles: [], busy: false, hosting: false, offline: false, mark: '', run: 0 };

// people who watch the same moment, the player tells it what happens here. Another plugin fills it in
const party = {
  room: null,
  led: false, // someone else controls it
  joined: () => false,
  place: () => 0,
  tell() {},
  leave() {},
  draw() {},
  close() {},
};
// the ones that were turned off while this page was open
const quiet = new Set();

function addPlugin(id, parts) {
  parts = { ...parts };
  // from names to the elements of this plugin
  for (const kind of ['controls', 'extras', 'always'])
    parts[kind] = (parts[kind] || []).map((name) => ownElement(id, name));
  plugins.set(id, parts);
  // controls next to the search, only shown in the tab of the plugin
  for (const control of parts.controls) $('ready').before(control);
}
// asks all of them and gives back the answers, one that breaks does not stop the rest
function tellPlugins(name, ...data) {
  const answers = [];
  for (const [id, plugin] of plugins) {
    if (quiet.has(id)) continue;
    try {
      const answer = plugin[name]?.(...data);
      if (answer?.catch) answer.catch((e) => console.error(id, e));
      if (answer !== undefined) answers.push(answer);
    } catch (e) {
      console.error(id, e);
    }
  }
  return answers;
}
// the answer of the first one that has any
const askPlugins = (name, ...data) => tellPlugins(name, ...data).find((answer) => answer);
// what is on right now, and what each plugin says about this person
function pluginStatus(found) {
  for (const [id, plugin] of found ? plugins : []) {
    const off = !(id in found);
    if (off !== quiet.has(id)) {
      off ? quiet.add(id) : quiet.delete(id);
      for (const part of plugin.always) part.classList.toggle('gone', off);
    }
    if (!off)
      try {
        plugin.status?.(found[id]);
      } catch (e) {
        console.error(id, e);
      }
  }
}
const openTab = () => plugins.get(filter);
const tabShown = (id) => $('tabs').querySelector(`[data-f="${id}"]`)?.hidden === false;
function showControls(blank) {
  for (const [id, plugin] of plugins)
    for (const part of [...plugin.controls, ...plugin.extras]) part.hidden = id !== filter || blank;
}
// a link to a file that others can open, for files that are not our own the plugin knows it
async function sharedLink(f, use) {
  const link = await askPlugins('link', f, use);
  if (!link) throw new Error('Could not copy the link');
  return link;
}
// who can convert this file for the browser, in the order they are tried. For our own files that is this
// server, and what plugins have before or after it: { first: ['name'], after: ['name'] }, see their stream()
function convertersOf(f) {
  if (f.server) return askPlugins('converters', f) || [];
  if (f.link) return [];
  const more = tellPlugins('transcoders', f).filter(Boolean),
    those = (when) => more.flatMap((m) => m[when] || []);
  return [...those('first'), ...(status.transcode ? ['host'] : []), ...those('after')];
}

// ---- forms in the window with details
function field(label, props) {
  const input = el('input', { autocomplete: 'off', autocapitalize: 'none', ...props });
  return [el('label', { textContent: label }, input), input];
}
function stackForm(button, rows, action, busy = 'Connecting…') {
  const error = el('p', { className: 'wrong' }),
    submit = el('button', { className: 'primary', textContent: button });
  error.setAttribute('role', 'alert');
  const form = el('form', { className: 'stack' }, ...rows, error, submit);
  form.onsubmit = async (e) => {
    e.preventDefault();
    submit.disabled = true;
    submit.textContent = busy;
    error.textContent = '';
    try {
      await action();
    } catch (problem) {
      error.textContent = problem.message;
    }
    submit.disabled = false;
    submit.textContent = button;
  };
  return form;
}
