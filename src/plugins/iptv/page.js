// the details for TV apps, in the account menu
async function openIptv() {
  const r = await (hosted ? fetch('api/iptv.php?details') : ask(`web/plugin/${pluginId}/details`)).catch(() => ({}));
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
}
$('iptv').onclick = openIptv;
$('password').before($('iptv'));
addPlugin(pluginId, { always: ['iptv'], menu: () => [['IPTV Details', openIptv]] });
