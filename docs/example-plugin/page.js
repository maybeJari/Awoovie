let messages = [];

async function talk(options) {
  const r = await ask(`web/plugin/${pluginId}/messages`, options);
  if (r.status === 401) return signIn();
  const answer = await r.json();
  if (!r.ok) throw new Error(answer.error);
  messages = answer;
  if (filter === pluginId) draw();
}
function write() {
  const [label, input] = field('Message', { maxLength: 200, required: true });
  const send = async () => {
    await talk({
      method: 'POST',
      headers: { 'X-Media': '1' },
      body: JSON.stringify({ text: input.value }),
    });
    closeSheet();
  };
  $('dlg').replaceChildren(heading('Leave a Message'), stackForm('Send', [label], send, 'Sending…'));
  showSheet();
}
function drawMessages() {
  const words = $('q').value.toLowerCase();
  const shown = messages.filter((m) => `${m.user} ${m.text}`.toLowerCase().includes(words));
  fillGrid(
    shown.map((m, i) => ({
      key: `guest${i}`,
      sig: m.user + m.text,
      make: () =>
        el(
          'div',
          {},
          el('div', { className: 'name', textContent: m.text }),
          el('div', { className: 'meta', textContent: m.user }),
        ),
    })),
  );
  $('count').textContent = `${shown.length} Message${shown.length === 1 ? '' : 's'}`;
  $('empty').hidden = shown.length > 0;
  $('empty').textContent = 'No messages yet.';
  showLoading('');
}

$('guestwrite').onclick = write;
addPlugin(pluginId, {
  controls: ['guestwrite'],
  draw: drawMessages,
  entered: () => filter === pluginId && talk().catch((e) => toast(e.message)),
  refresh: () => filter === pluginId && talk(),
});
