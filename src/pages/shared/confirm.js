// our own version of the browser's confirm box, answers true or false
function sure(title, text, action, danger = true) {
  const box = el('dialog', { className: 'ask' }),
    yes = el('button', { className: danger ? 'danger' : 'primary', textContent: action }),
    no = el('button', { textContent: 'Cancel' }),
    heading = el('h3', { textContent: title, id: 'asktitle' });
  box.append(
    heading,
    ...(text ? [el('p', { textContent: text })] : []),
    el('div', { className: 'answers' }, no, yes),
  );
  box.setAttribute('aria-labelledby', heading.id);
  document.body.append(box);
  return new Promise((done) => {
    let answer = false;
    yes.onclick = () => {
      answer = true;
      box.close();
    };
    no.onclick = () => box.close();
    box.onclick = (e) => {
      if (e.target === box) box.close();
    };
    box.onclose = () => {
      done(answer);
      setTimeout(() => box.remove(), 300);
    };
    box.showModal();
    (danger ? no : yes).focus();
  });
}
