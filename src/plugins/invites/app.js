// people who asked for a code come first, then unused codes, then who used the rest
async function loadInvites() {
  const { requests, codes } = await askPlugin(pluginId, 'list');
  const run = (label, name, data, className = '') =>
    el('button', {
      textContent: label,
      className,
      onclick: async () => {
        await askPlugin(pluginId, name, data);
        loadInvites();
      },
    });
  const copy = (code) => {
    const b = el('button', { textContent: 'Copy' });
    b.onclick = async () => {
      await navigator.clipboard.writeText(`${shareUrl}\nInvite Code: ${code}`);
      b.textContent = 'Copied!';
      setTimeout(() => (b.textContent = 'Copy'), 1500);
    };
    return b;
  };
  const line = (first, about, ...buttons) =>
    el(
      'tr',
      {},
      first,
      el('td', { className: 'dim', textContent: about }),
      el('td', {}, el('div', { className: 'bar', style: 'margin:0' }, ...buttons)),
    );
  const code = (c) => el('td', { className: 'code', textContent: c.code });
  $('invites').hidden = away;
  $('irows').replaceChildren(
    ...requests.map((r) =>
      line(
        el('td', { textContent: r.user }),
        'Asks for a Code for a Friend',
        run('Give a Code', 'make', { user: r.user }, 'primary'),
        run('Decline', 'decline', { user: r.user }),
      ),
    ),
    ...codes
      .filter((c) => !c.used)
      .map((c) =>
        line(
          code(c),
          c.for ? `Given to ${c.for}, Not Used Yet` : 'Not Used Yet',
          copy(c.code),
          run('Remove', 'remove', { code: c.code }, 'danger'),
        ),
      ),
    ...codes
      .filter((c) => c.used)
      .map((c) => line(code(c), `Used by ${c.used}` + (c.for ? `, Invited by ${c.for}` : ''))),
  );
}
$('addinvite').onclick = async () => {
  await askPlugin(pluginId, 'make');
  loadInvites();
};
$('accounts').append($('invites'));
onAccounts.push(loadInvites);
onBadge(pluginId, (n) => {
  showCount($('asking'), n);
  if (!$('accounts').hidden) loadInvites();
});
