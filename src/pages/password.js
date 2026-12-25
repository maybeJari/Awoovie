// everyone can pick their own password, so the admin does not have to know it
$('password').onclick = () => {
  const [oldRow, old] = field('Current Password', { type: 'password', autocomplete: 'current-password' }),
    [newRow, fresh] = field('New Password', { type: 'password', autocomplete: 'new-password', minLength: 8 }),
    [againRow, again] = field('New Password Again', { type: 'password', autocomplete: 'new-password' });
  for (const input of [old, fresh, again]) input.required = true;
  const save = async () => {
    if (fresh.value !== again.value) throw new Error('The new passwords are not the same');
    const r = await ask('web/password', {
      method: 'POST',
      headers: { 'X-Media': '1' },
      body: JSON.stringify({ old: old.value, new: fresh.value }),
    }).catch(() => ({}));
    if (!r.ok) throw new Error(offline || !r.json ? 'Host Server is Offline' : (await r.json()).error);
    closeSheet();
    toast('Password changed. Sign in again with the new one.');
    setTimeout(signIn, 2500);
  };
  shownTitle = null;
  $('dlg').replaceChildren(
    heading('Change Password'),
    el('p', {
      className: 'meta',
      textContent: 'This signs you out everywhere. Links and IPTV details you copied before stop working.',
    }),
    jellyfinForm('Change Password', [oldRow, newRow, againRow], save, 'Saving…'),
  );
  showSheet();
  old.focus();
};
