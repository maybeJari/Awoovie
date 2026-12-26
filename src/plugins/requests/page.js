// asking for movies and series that are not here yet
const WISH_STATES = {
  waiting: 'Waiting for the Admin',
  approved: 'Approved, Coming Soon',
  declined: 'Declined',
  here: 'It Is Here Now',
};
const wishKinds = { movie: 'Movie', tv: 'Series' };
let wishTimer,
  wishTurn = 0;

async function askWishes(path, data) {
  const options = data
    ? { method: 'POST', headers: { 'X-Media': '1' }, body: JSON.stringify(data) }
    : { cache: 'no-store' };
  const r = await ask(`web/plugin/${pluginId}/${path}`, options).catch(() => ({}));
  if (r.status === 401) signIn();
  if (!r.json) throw new Error('Host Server is Offline');
  const out = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Error(offline ? 'Host Server is Offline' : out.error || 'That did not work. Try again.');
  return out;
}
function wishRow({ title, year, kind, poster: image }, note, ...buttons) {
  const about = [year || '', wishKinds[kind]].filter(Boolean).join(' · ');
  return el(
    'div',
    { className: 'row wish' },
    poster(image, ''),
    el(
      'div',
      {},
      el('span', { textContent: title }),
      el('div', { className: 'meta', textContent: about }),
      ...(note ? [note] : []),
    ),
    ...buttons,
  );
}
async function openWishes(text = '') {
  let mine;
  try {
    mine = await askWishes('');
  } catch (e) {
    return toast(e.message);
  }
  const query = el('input', { type: 'search', placeholder: 'Title', value: text, autocomplete: 'off' }),
    kind = el(
      'select',
      { ariaLabel: 'Type' },
      ...Object.entries(wishKinds).map(([value, textContent]) => el('option', { value, textContent })),
    ),
    results = el('div'),
    list = el('div');
  const drawMine = () =>
    list.replaceChildren(
      ...(mine.length ? [el('h3', { textContent: 'Your Requests' })] : []),
      ...mine.map((w) =>
        wishRow(
          w,
          el('div', {
            className: ['approved', 'here'].includes(w.state) ? 'meta good' : 'meta',
            textContent: WISH_STATES[w.state],
          }),
          el('button', { textContent: 'Remove', onclick: () => change('remove', { id: w.id }) }),
        ),
      ),
    );
  const change = async (path, data) => {
    try {
      mine = await askWishes(path, data);
      drawMine();
      return true;
    } catch (e) {
      toast(e.message);
    }
  };
  const request = (wish) => async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    if (await change('add', wish)) b.textContent = 'Requested';
    else b.disabled = false;
  };
  const button = (wish) =>
    el('button', { className: 'primary', textContent: 'Request', onclick: request(wish) });
  const search = async () => {
    const q = query.value.trim(),
      turn = ++wishTurn;
    if (!q) return results.replaceChildren();
    // works without a match too, for what the sources don't know
    const typed = { title: q, year: '', kind: kind.value, poster: '' };
    results.replaceChildren(wishRow(typed, null, button(typed)));
    const found = await askWishes('search?' + new URLSearchParams({ q, kind: kind.value })).catch(() => []);
    if (turn !== wishTurn || !found.length) return;
    results.replaceChildren(
      ...found.map((r) => {
        const wish = { title: r.title, year: r.year, kind: kind.value, poster: r.image };
        return wishRow(wish, null, button(wish));
      }),
      wishRow(typed, el('div', { className: 'meta', textContent: 'As You Typed It' }), button(typed)),
    );
  };
  query.oninput = () => {
    clearTimeout(wishTimer);
    wishTimer = setTimeout(search, 450);
  };
  kind.onchange = search;
  shownTitle = null;
  $('dlg').replaceChildren(
    heading('Request a Movie or Series'),
    el('div', { className: 'wishbar' }, query, kind),
    results,
    list,
  );
  drawMine();
  showSheet();
  query.focus();
  if (text) search();
}
$('wish').onclick = () => openWishes();
$('wishthis').onclick = () => openWishes($('q').value.trim());
$('refresh').after($('wish'));
$('empty').after($('wishrow'));
addPlugin(pluginId, {
  always: ['wish', 'wishrow'],
  // under the titles when a search has found nothing
  notFound(text) {
    $('wishrow').hidden = !text;
    $('wishthis').textContent = `Request “${text}”`;
  },
  menu: () => [['Request a Movie or Series', () => openWishes()]],
});
