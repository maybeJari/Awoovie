// invite codes, so friends can make their own account
let inviteTimer;
function showInvites({ codes, waiting, site }) {
  const unused = codes.filter((c) => !c.used),
    used = codes.filter((c) => c.used);
  const line = (code, note, ...buttons) =>
    el(
      'div',
      { className: 'row' },
      el(
        'div',
        {},
        el('span', { className: 'code', textContent: code }),
        el('div', { className: 'meta', textContent: note }),
      ),
      ...buttons,
    );
  const askFor = el('button', {
    className: 'primary',
    textContent: waiting
      ? 'Waiting for the Admin'
      : isAdmin || status.admin
        ? 'Make an Invite Code'
        : 'Request an Invite Code',
    disabled: waiting,
    onclick: () => loadInvites(true),
  });
  $('dlg').replaceChildren(
    heading('Invite a Friend', undefined, '', askFor),
    el('p', {
      className: 'meta',
      textContent: waiting
        ? 'The admin sees your request in the app. Your code shows up here when it is ready.'
        : 'Your friend makes their own account with a code. Each code works once.',
    }),
    ...unused.map((c) => {
      const link = `${site.replace(/\/$/, '')}/${hosted ? 'signup.php' : 'signup'}?code=${c.code}`;
      return line(
        c.code,
        'Not Used Yet',
        copyButton('Copy Code', c.code, false, true),
        ...(site ? [copyButton('Copy Invite Link', link, true, true)] : []),
      );
    }),
    ...used.map((c) => line(c.code, `Used by ${c.used}`)),
  );
}
async function loadInvites(asks) {
  const options = asks ? { method: 'POST', headers: { 'X-Media': '1' }, body: '{}' } : { cache: 'no-store' };
  const r = await ask(`web/plugin/${pluginId}/`, options).catch(() => ({}));
  if (r.status === 401) return signIn();
  if (!r.ok) {
    if (asks !== undefined) toast(offline ? 'Host Server is Offline' : 'Could not open this. Try again.');
    return;
  }
  const found = await r.json(),
    text = JSON.stringify(found);
  if (asks === undefined && (text === loadInvites.last || !$('dlg').open)) return;
  loadInvites.last = text;
  shownTitle = null;
  showInvites(found);
  showSheet();
  // the code appears by itself when the admin has made it
  clearInterval(inviteTimer);
  inviteTimer = setInterval(() => {
    if (!$('dlg').open || $('dlg').querySelector('h2')?.textContent !== 'Invite a Friend')
      clearInterval(inviteTimer);
    else if (!document.hidden) loadInvites();
  }, 5000);
}
$('invite').onclick = () => loadInvites(false);
$('password').before($('invite'));
addPlugin(pluginId, {
  always: ['invite'],
  menu: () => [['Invite a Friend', () => loadInvites(false)]],
});
