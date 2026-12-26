// the details for TV apps, of every account
let tv = { accounts: [], addresses: [] };
async function loadIptv() {
  tv = await askPlugin(pluginId, 'list');
  const fill = (id, options) => {
    const old = $(id).value;
    $(id).replaceChildren(...options.map((o) => el('option', o)));
    if (options.some((o) => o.value === old)) $(id).value = old;
  };
  fill(
    'tvaccount',
    tv.accounts.map((a) => ({ value: a.user, textContent: `Account: ${a.name}` })),
  );
  fill(
    'tvaddress',
    tv.addresses.map((a) => ({ value: a.url, textContent: a.label })),
  );
  drawIptv();
}
function drawIptv() {
  const account = tv.accounts.find((a) => a.user === $('tvaccount').value),
    address = $('tvaddress').value;
  $('tvaddress').hidden = tv.addresses.length < 2;
  if (!account || !address) {
    $('tvdetails').replaceChildren(
      el('p', {
        className: 'dim',
        textContent: 'Start the server first. The details appear here when it has an address.',
      }),
    );
    return;
  }
  const entry = (label, value) => {
    const copy = el('button', {
      type: 'button',
      textContent: 'Copy',
      onclick: async () => {
        await navigator.clipboard.writeText(value);
        copy.textContent = 'Copied!';
        setTimeout(() => (copy.textContent = 'Copy'), 1500);
      },
    });
    const box = el('input', { value, readOnly: true, onfocus: () => box.select() });
    box.id = 'tv-' + label.replace(/\W+/g, '-').toLowerCase();
    return el(
      'div',
      { className: 'field' },
      el('label', { textContent: label, htmlFor: box.id }),
      el('div', { className: 'row' }, box, copy),
    );
  };
  $('tvdetails').replaceChildren(
    entry('Playlist Link (M3U)', `${address}/iptv/${account.user}/${account.key}/list.m3u`),
    entry('Xtream Server', address),
    entry('Xtream Username', account.user),
    entry('Xtream Password', account.key),
  );
}
$('tvaccount').onchange = $('tvaddress').onchange = drawIptv;

addPage(pluginId, 'IPTV', pluginIcon, loadIptv);
