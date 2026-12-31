// The browser in the Steam overlay can't show the list of a <select>, it opens where nobody sees it. There it
// gets one that is part of the page. Other browsers keep their own.
if (/\b(Valve|Steam)\b/i.test(navigator.userAgent)) {
  const list = document.createElement('div');
  list.popover = 'auto';
  list.setAttribute('role', 'listbox');
  list.style.cssText =
    'position:fixed;inset:auto;margin:0;padding:6px;overflow:auto;overscroll-behavior:contain;' +
    'border:1px solid var(--line);border-radius:12px;background:var(--raise,var(--card));color:var(--text);' +
    'box-shadow:0 12px 40px #0009';
  let owner = null, // whose list it is
    wasOpen = false;
  const isOpen = () => list.isConnected && list.matches(':popover-open');
  const close = () => isOpen() && list.hidePopover();
  const mark = (row, on) => {
    row.style.background = on ? 'var(--accent)' : 'none';
    row.style.color = on ? 'var(--ink,#120f1d)' : 'inherit';
  };

  const choose = (option) => {
    const select = owner;
    close();
    select.focus({ preventScroll: true });
    if (option.selected) return;
    option.selected = true;
    for (const name of ['input', 'change']) select.dispatchEvent(new Event(name, { bubbles: true }));
  };
  const show = (select) => {
    owner = select;
    const options = [...select.options].filter((o) => !o.hidden);
    const rows = options.map((option) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.textContent = option.label || '\u00a0';
      row.disabled = option.disabled;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', option.selected);
      row.style.cssText =
        'display:block;width:100%;min-height:0;margin:0;padding:8px 12px;border:0;border-radius:7px;font:inherit;' +
        `text-align:left;outline:none;cursor:pointer;font-weight:${option.selected ? 600 : 400}`;
      mark(row, false);
      row.onfocus = () => mark(row, true);
      row.onblur = () => mark(row, false);
      row.onmousemove = () => row.focus({ preventScroll: true });
      row.onclick = () => choose(option);
      return row;
    });
    list.replaceChildren(...rows);
    // everything outside an open window or the full screen player can't be clicked
    (
      document.fullscreenElement ||
      [...document.querySelectorAll('dialog[open]')].at(-1) ||
      document.body
    ).append(list);
    const box = select.getBoundingClientRect(),
      below = innerHeight - box.bottom - 12,
      above = box.top - 12;
    list.style.font = getComputedStyle(select).font;
    list.style.minWidth = box.width + 'px';
    list.style.maxWidth = innerWidth - 16 + 'px';
    list.style.maxHeight = 'none';
    if (!isOpen()) list.showPopover();
    const up = list.offsetHeight > below && above > below;
    list.style.maxHeight = Math.min(420, up ? above : below) + 'px';
    list.style.left = Math.max(8, Math.min(box.left, innerWidth - list.offsetWidth - 8)) + 'px';
    list.style.top = (up ? box.top - 4 - list.offsetHeight : box.bottom + 4) + 'px';
    const at = rows[options.findIndex((o) => o.selected)] || rows[0];
    if (!at) return;
    list.scrollTop = at.offsetTop - list.clientHeight / 2;
    at.focus({ preventScroll: true });
  };

  const selectOf = (e) => {
    const select = e.target.closest?.('select');
    return select && !select.disabled && !select.multiple && select.size < 2 ? select : null;
  };
  // before anything else on the page hears it, and without the list of the browser
  document.addEventListener(
    'mousedown',
    (e) => {
      const select = selectOf(e);
      if (!select || e.button) return;
      e.preventDefault();
      select.focus({ preventScroll: true });
    },
    true,
  );
  // a click next to it closes it before the click itself arrives
  document.addEventListener('pointerdown', (e) => (wasOpen = isOpen() && selectOf(e) === owner), true);
  document.addEventListener(
    'click',
    (e) => {
      const select = e.detail && selectOf(e); // a label clicks it too, that only puts the focus there
      if (select && !wasOpen) show(select);
      wasOpen = false;
    },
    true,
  );
  document.addEventListener(
    'keydown',
    (e) => {
      const select = selectOf(e);
      const opens = ['Enter', ' ', 'F4'].includes(e.key) || (e.altKey && ['ArrowDown', 'ArrowUp'].includes(e.key));
      if (!select || !opens) return;
      e.preventDefault();
      e.stopPropagation();
      show(select);
    },
    true,
  );
  list.onkeydown = (e) => {
    e.stopPropagation(); // the player listens to the same keys
    const rows = [...list.children].filter((r) => !r.disabled),
      at = rows.indexOf(document.activeElement),
      to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1 }[e.key];
    if (e.key === 'Escape' || e.key === 'Tab') {
      e.preventDefault(); // only the list, not the window it is in
      close();
      return owner.focus({ preventScroll: true });
    }
    if (to === undefined) return;
    e.preventDefault();
    rows[Math.max(0, Math.min(to, rows.length - 1))]?.focus();
  };
  // in full screen it is inside the player, where a click pauses
  for (const name of ['click', 'dblclick', 'pointerdown', 'pointerup', 'mousedown', 'contextmenu'])
    list.addEventListener(name, (e) => e.stopPropagation());
  for (const name of ['scroll', 'resize']) addEventListener(name, close, { passive: true });
}
