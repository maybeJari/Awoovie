// what the script of a plugin gets. Two plugins can have elements and saved choices with the same names,
// each finds its own first.
const owned = new Map();
for (const start of document.querySelectorAll('template[data-plugin]')) {
  const found = new Map();
  for (let e = start.nextElementSibling; e && !e.matches('template[data-plugin]'); e = e.nextElementSibling)
    for (const one of [e, ...e.querySelectorAll('[id]')])
      if (one.id && !found.has(one.id)) found.set(one.id, one);
  owned.set(start.dataset.plugin, found);
}
function ownElement(id, name) {
  const found = owned.get(id)?.get(name);
  return found?.isConnected ? found : document.getElementById(name);
}
function scope(id, icon) {
  const key = (k) => (id.includes('--') ? `${id}:${k}` : k);
  const kept = {
    get(k) {
      try {
        return localStorage.getItem(key(k));
      } catch {
        return null;
      }
    },
    set(k, v) {
      try {
        localStorage.setItem(key(k), v);
      } catch {}
    },
  };
  // lists on the website that stay as they were the next time
  const keepChoice = (...names) => {
    for (const name of names) {
      const list = ownElement(id, name),
        last = kept.get(name);
      if ([...list.options].some((o) => o.value === last)) list.value = last;
      list.onchange = () => {
        kept.set(name, list.value);
        draw();
      };
    }
  };
  return [id, icon, (name) => ownElement(id, name), kept, keepChoice];
}
