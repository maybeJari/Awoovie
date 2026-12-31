// the servers people have connected, under the plugin on the Plugins page
const CONVERTED_BY = {
  host: 'This Server',
  host_first: 'This Server, Then Theirs',
  jellyfin_first: 'Theirs, Then This Server',
  jellyfin: 'Theirs',
};
let drawing = 0;
addPanel(pluginId, (box) => {
  const rows = el('tbody', { id: 'jrows' }),
    check = el('button', { type: 'button', className: 'needs-host', textContent: 'Check Now' }),
    empty = el('p', { className: 'dim', hidden: true, textContent: 'Nobody has connected a server yet.' });
  const names = ['Name', 'Kind', 'Status', 'Added By', 'Who Can Watch', 'Converted By', 'Files'];
  const head = el('tr', {}, ...names.map((textContent) => el('th', { textContent })));
  const table = el('table', {}, el('thead', {}, head), rows);
  async function loadJellyfins(now) {
    const { servers, checking } = await api('jellyfins', { now });
    const access = (s) =>
      ({ me: 'Only Them', all: 'Everyone', some: `${s.people} ${s.people === 1 ? 'Person' : 'People'}` })[
        s.access
      ];
    rows.replaceChildren(
      ...servers.map((s) => {
        const state = s.online === null ? 'Checking…' : s.online ? 'Online' : 'Offline',
          status = el(
            'td',
            {},
            el('span', { className: s.online ? 'pill running' : 'pill', textContent: state }),
          );
        if (s.online && s.error) status.append(el('div', { className: 'bad', textContent: s.error }));
        return el(
          'tr',
          {},
          el('td', { textContent: s.name }),
          el('td', { className: 'dim', textContent: s.kind }),
          status,
          el('td', { className: 'dim', textContent: s.owner }),
          el('td', { className: 'dim', textContent: access(s) }),
          el('td', { className: 'dim', textContent: CONVERTED_BY[s.convert] }),
          el('td', { className: 'dim', textContent: s.files }),
        );
      }),
    );
    table.hidden = !servers.length;
    empty.hidden = servers.length > 0;
    check.disabled = checking;
    check.textContent = checking ? 'Checking…' : 'Check Now';
  }
  check.onclick = () => loadJellyfins(true);
  box.replaceChildren(
    el(
      'div',
      { className: 'bar' },
      el('span', {
        className: 'dim intro',
        textContent:
          'People connect their own server on the web page, and choose there who can watch it.',
      }),
      el('span', { className: 'push' }),
      check,
    ),
    el('div', { className: 'scroll' }, table),
    empty,
  );
  loadJellyfins().catch(() => {});
  clearInterval(drawing);
  drawing = setInterval(() => {
    if (!box.isConnected) return clearInterval(drawing);
    if (box.offsetParent && !document.hidden) loadJellyfins().catch(() => {});
  }, 3000);
});
