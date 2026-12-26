// approving what people asked for
async function loadWishes() {
  const wishes = await askPlugin(pluginId, 'list');
  const act = (textContent, name, data, className = '') =>
    el('button', { textContent, className, onclick: () => askPlugin(pluginId, name, data).then(loadWishes) });
  const states = { approved: 'Approved', here: 'Here Now', declined: 'Declined' };
  $('nowishes').hidden = wishes.length > 0;
  $('nowishes').textContent = away ? 'Requests need the host.' : 'No requests yet.';
  $('wrows').replaceChildren(
    ...wishes.map((w) => {
      const { id } = w;
      const buttons =
        w.state === 'waiting'
          ? [
              act('Approve', 'decide', { id, approved: true }, 'primary'),
              act('Decline', 'decide', { id, approved: false }),
            ]
          : [act('Remove', 'remove', { id }, 'danger')];
      const image = el('td', { className: 'wishart' });
      if (w.poster) image.append(el('img', { src: w.poster, alt: '', loading: 'lazy' }));
      return el(
        'tr',
        {},
        image,
        el(
          'td',
          {},
          el('b', { textContent: w.title }),
          el('div', {
            className: 'dim',
            textContent: [w.year || '', w.kind === 'tv' ? 'Series' : 'Movie'].filter(Boolean).join(' · '),
          }),
        ),
        el('td', { className: 'dim', textContent: w.people.join(', ') }),
        el('td', { className: w.state === 'here' ? 'ok' : 'dim', textContent: states[w.state] || '' }),
        el('td', {}, el('div', { className: 'bar', style: 'margin:0' }, ...buttons)),
      );
    }),
  );
}

addPage(pluginId, 'Requests', pluginIcon, loadWishes);
