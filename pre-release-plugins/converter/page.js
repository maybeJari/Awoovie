// buttons to convert files from the website, and converting in the browser while something plays.
// What this PC converts while it plays, player.js asks for by itself

// ---- in the browser
const DECODERS = { ac3: 'ac3.js', eac3: 'ac3.js', dts: 'dts.js', truehd: 'truehd.js' },
  // the picture stays as it is, so the browser has to know it
  PICTURES = {
    h264: 'avc1.640028',
    hevc: 'hvc1.1.6.L120.90',
    hevc10: 'hvc1.2.4.L153.B0',
    vp9: 'vp09.00.40.08',
    av1: 'av01.0.08M.08',
  },
  FILES = ['.mkv', '.mp4', '.m4v', '.mov', '.webm', '.ts', '.m2ts'],
  ABLE = !NATIVE_HLS && isSecureContext && !!window.AudioEncoder && !!window.Worker;
let browser = 'off',
  version = '';
const shows = (codecs) => MediaSource.isTypeSupported(`video/mp4; codecs="${codecs}"`);
function fits(s) {
  if (!ABLE || !s || !FILES.includes(s.type)) return false;
  const picture = PICTURES[s.video + (s.video === 'hevc' && s.tenbit ? '10' : '')];
  return !!picture && !(s.video === 'h264' && s.tenbit) && shows(picture);
}
const scripts = new Map();
function script(name) {
  // a decoder is a megabyte, so only what this file needs, and once
  if (!scripts.has(name)) {
    // the hosted website may not use a copy that the browser kept for the other one
    const copy = version + (hosted ? '-hosted' : '');
    const found = ask(`web/plugin/${pluginId}/browser/${name}?${copy}`).then((r) => {
      if (!r.ok) throw new Error();
      return r.text();
    });
    found.catch(() => scripts.delete(name));
    scripts.set(name, found);
  }
  return scripts.get(name);
}
async function fromBrowser(f) {
  const names = ['mediabunny.js', DECODERS[f.source.audio], 'worker.js'].filter(Boolean);
  const [r, ...parts] = await Promise.all([
    ask(`web/plugin/${pluginId}/track/${f.source.id}`),
    ...names.map(script),
  ]);
  if (r.status === 401) signIn();
  if (!r.ok) throw new Error();
  const { audio: track, drawn } = await r.json();
  // the server can draw subtitles into the picture, this can't
  if (drawn && status.transcode && browser === 'first') throw new Error();
  const link = URL.createObjectURL(new Blob(parts.flatMap((p) => [p, '\n']), { type: 'text/javascript' })),
    worker = new Worker(link),
    waiting = new Map();
  let last = 0;
  URL.revokeObjectURL(link);
  const stop = () => {
    worker.terminate();
    for (const { failed } of waiting.values()) failed(new Error());
    waiting.clear();
  };
  worker.onerror = stop;
  worker.onmessage = ({ data: [id, answer, error] }) => {
    const { done, failed } = waiting.get(id);
    waiting.delete(id);
    error ? failed(new Error(error)) : done(answer);
  };
  const tell = (name, value) =>
    new Promise((done, failed) => {
      waiting.set(++last, { done, failed });
      worker.postMessage([last, name, value]);
    });
  try {
    const about = await tell('open', { url: new URL(f.source.url, home).href, track });
    let codecs = about.video;
    if (about.audio) {
      const keep = shows(`${about.video},${about.audio}`),
        [codec, type] = about.sounds.find(([, t]) => shows(`${about.video},${t}`)) || [];
      if (!keep && !codec) throw new Error();
      await tell('choose', { keep, codec });
      codecs += ',' + (keep ? about.audio : type);
    }
    if (!shows(codecs)) throw new Error();
    return { duration: about.duration, codecs, read: (at) => tell('read', at), goodbye: stop };
  } catch (error) {
    stop();
    throw error;
  }
}

// ---- the buttons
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
  status(found) {
    ({ browser, version } = found);
  },
  transcoders: (f) => browser !== 'off' && fits(f.source) && { [browser]: ['browser'] },
  stream: (f, who) => who === 'browser' && fromBrowser(f),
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
