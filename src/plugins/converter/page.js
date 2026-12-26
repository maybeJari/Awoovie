// buttons to convert files from the website. While something plays, player.js asks for it itself
async function send(action, files) {
  const r = await ask('web/' + action, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ ids: files.map((f) => f.url) }),
  });
  if (r.status === 401) signIn();
  const out = await r.json();
  if (r.ok) setStatus(out);
  else toast(out.error);
}
const stopped = (f) => !f.server && !f.converted && !f.download && !active(jobOf(f));
function buttons(f) {
  const job = jobOf(f);
  if (!status.canConvert || f.server || f.converted || job?.state === 'done') return [];
  if (active(job)) return [el('button', { textContent: 'Cancel', onclick: () => send('cancel', [f]) })];
  return [
    el('button', {
      className: 'primary',
      textContent: job?.state === 'error' ? 'Try Again' : 'Convert',
      onclick: () => send('convert', [f]),
    }),
  ];
}

addPlugin(pluginId, {
  buttons,
  titleButtons(t) {
    const waiting = t.files.filter(stopped);
    if (!status.canConvert || waiting.length < 2) return [];
    const textContent = `Convert All (${waiting.length})`;
    return [el('button', { textContent, onclick: () => send('convert', waiting) })];
  },
  titleMenu(t) {
    if (!status.canConvert) return [];
    const waiting = t.files.filter(stopped),
      busy = t.files.filter((f) => active(jobOf(f)));
    return [
      [
        waiting.length > 1 ? `Convert ${waiting.length} Episodes` : 'Convert',
        () => send('convert', waiting),
        waiting.length > 0,
      ],
      ['Cancel Converting', () => send('cancel', busy), busy.length > 0],
    ];
  },
});
