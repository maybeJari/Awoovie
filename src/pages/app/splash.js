// the animation while the app starts and closes
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
function splash(kind) {
  const box = document.createElement('div');
  box.className = `splash ${kind}`;
  box.innerHTML = `
    <div class="howl">
      <i></i><i></i><i></i>
      <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M20 14v36l30-18z" /></svg>
    </div>
    <h1>Awoovie</h1>
    <div class="rail" role="progressbar" aria-label="Progress" aria-valuemin="0" aria-valuemax="100"><b></b></div>
    <p><span role="status"></span><span class="percent"></span></p>`;
  const rail = box.querySelector('.rail'),
    [stage, percent] = box.querySelectorAll('p span'),
    since = Date.now();
  document.body.append(box);
  return {
    show(p) {
      if (stage.textContent !== p.stage) stage.textContent = p.stage;
      percent.textContent = p.percent + '%';
      rail.firstChild.style.width = p.percent + '%';
      rail.setAttribute('aria-valuenow', p.percent);
    },
    async leave() {
      // long enough to see what it was, also when everything was quick
      await pause(Math.max(300, 900 - (Date.now() - since)));
      box.classList.add('leaving');
      await pause(400);
    },
    fail(text) {
      box.classList.remove('leaving');
      box.classList.add('stopped');
      stage.textContent = text;
      percent.textContent = '';
    },
  };
}
// answers how it ended: with the phase it waits for, closed, or gone when the app does not answer anymore
async function followProgress(view, wanted) {
  for (let misses = 0; misses < 8; await pause(120)) {
    try {
      const p = await (await fetch('/progress', { cache: 'no-store' })).json();
      misses = 0;
      view.show(p);
      if (p.phase === wanted || p.phase === 'closed') return p.phase;
    } catch {
      misses++;
    }
  }
  return 'gone';
}
async function sayGoodbye(view) {
  document.title = 'Awoovie is closing'; // the app closes a window with this title
  await view.leave();
  window.close();
  // a normal browser tab can't close itself
  setTimeout(() => view.fail('Awoovie has quit. You can close this window.'), 1500);
}
