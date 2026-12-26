// the hosted website has its own sign-in, this passes it on to the server
async function connect() {
  const ticket = await fetch('api/ticket.php', { headers: { 'X-Media': '1' }, cache: 'no-store' });
  if (!ticket.ok) return false;
  const r = await fetch(home + 'login/ticket', {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-Media': '1' },
    body: await ticket.text(),
  });
  return r.ok;
}
let connecting = null;
// everyone who needs it waits for the same attempt
const connected = () => (connecting ??= connect().finally(() => (connecting = null)));
