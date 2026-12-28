// Two windows of the app would only be confusing. The newest one stays, for example when the browser opened
// an old one again after a crash. A normal browser tab does not count.
if (!document.body.dataset.remote && !matchMedia('(display-mode: browser)').matches)
  navigator.locks
    ?.request('app window', { steal: true }, () => new Promise(() => {}))
    .catch(() => window.close());
