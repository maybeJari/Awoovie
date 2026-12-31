// the Music tab and the player at the bottom, which keeps playing while you look around
const music = { songs: [], shared: [], servers: [], text: '', mark: '', loading: true };
Object.assign(music, {
  queue: [],
  at: -1,
  shuffle: store.get('music-shuffle') === 'yes',
  repeat: store.get('music-repeat') || 'off',
});
const audio = $('audio');
const songClock = (s) => `${Math.floor((s || 0) / 60)}:${String(Math.floor((s || 0) % 60)).padStart(2, '0')}`;
const playingSong = () => music.queue[music.at];

async function loadMusic() {
  // our own music folder, and what people share from their Jellyfins
  const own = await ask('music.json', { cache: 'no-cache' }).catch(() => ({}));
  if (own.status === 401) return signIn();
  // one that fails while the host is there is no reason to empty the list or stop a song
  const missed = (r) => !offline && !music.loading && !(r.status < 500);
  if (missed(own)) return;
  const text = own.ok ? await own.text() : '[]';
  const have = '&have=' + music.mark;
  let shared = await ask('web/jellyfin/music?' + have, { cache: 'no-store' }).catch(() => ({}));
  if (missed(shared)) return;
  // Jellyfin sharing is turned off
  const off = shared.status === 404;
  if (!shared.ok && !off && hosted)
    shared = await fetch('api/jellyfin.php?music' + have, { cache: 'no-store' }).catch(() => ({}));
  let news = shared.ok && shared.status !== 204 ? await shared.json() : null;
  if (off && music.mark !== 'off') news = { mark: 'off', songs: [], servers: [] };
  if (!music.loading && !news && text === music.text) return;
  if (news) Object.assign(music, { mark: news.mark, shared: news.songs, servers: news.servers });
  else if (!shared.ok && !off) Object.assign(music, { mark: '', shared: [], servers: [] });
  Object.assign(music, { loading: false, text, songs: [...JSON.parse(text), ...music.shared] });
  const old = store.get('musicfrom') || '';
  $('musicfrom').replaceChildren(
    el('option', { value: '', textContent: 'All Music' }),
    el('option', { value: 'here', textContent: 'This Server' }),
    ...music.servers.map((s) => el('option', { value: s.id, textContent: `${s.name} (${s.owner})` })),
  );
  if (['here', ...music.servers.map((s) => s.id)].includes(old)) $('musicfrom').value = old;
  const song = playingSong();
  if (song?.server && !music.songs.some((s) => s.id === song.id)) {
    stopMusic();
    toast('This music is no longer available');
  }
  if (filter === 'music') draw();
}
setInterval(() => {
  if (!document.hidden && (filter === 'music' || playingSong()?.server)) loadMusic();
}, 20000);

function drawMusic() {
  const view = $('musicview').value,
    words = $('q').value.toLowerCase().split(/\s+/).filter(Boolean);
  const from = hidesOthers() ? 'here' : $('musicfrom').value;
  $('musicfrom').hidden = !music.servers.length || hidesOthers();
  const here = music.songs.filter((s) => !from || (s.server || 'here') === from);
  const songs = withGenre(here).filter((s) => {
    const text = `${s.title} ${s.artist} ${s.band} ${s.album}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
  const entries =
    view === 'songs'
      ? songs.map((s, i) => ({ key: 'song' + s.id, sig: JSON.stringify(s), make: () => songRow(s, i) }))
      : collections(songs, view).map((c) => ({
          key: view + c.name + c.by,
          sig: c.songs.map((s) => s.id).join() + c.cover,
          make: () => collectionCard(c),
        }));
  music.shown = songs;
  $('playall').hidden = $('shuffleall').hidden = !songs.length;
  $('grid').classList.toggle('songs', view === 'songs');
  fillGrid(entries);
  markSong();
  const what = { songs: 'Song', albums: 'Album', artists: 'Artist' }[view];
  $('count').textContent = music.loading ? '' : `${entries.length} ${what}${entries.length === 1 ? '' : 's'}`;
  $('empty').hidden = music.loading || entries.length > 0 || !here.length;
  $('empty').textContent = 'Nothing found.';
  if (!music.loading && !here.length) showSign('note', 'No Music Yet');
  showLoading(music.loading ? 'Loading Music…' : '');
}
function collections(songs, view) {
  const found = new Map();
  for (const s of songs) {
    const name = view === 'albums' ? s.album : s.band,
      key = view === 'albums' ? `${s.band}|${s.album}` : s.band;
    if (!found.has(key))
      found.set(key, { name, by: view === 'albums' ? s.band : '', year: s.year, cover: null, songs: [] });
    const c = found.get(key);
    c.songs.push(s);
    c.cover ||= s.cover;
  }
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
}
// a play button on top of a picture, the card around it opens the list
function playIcon(run) {
  const b = el('span', {
    className: 'playnow',
    title: 'Play',
    innerHTML: '<svg class="i solid"><use href="#play" /></svg>',
  });
  b.onclick = (e) => {
    e.stopPropagation();
    run();
  };
  return b;
}
const songCount = (c) => `${c.songs.length} Song${c.songs.length === 1 ? '' : 's'}`;
function collectionCard(c) {
  const art = poster(c.cover, c.name);
  art.append(playIcon(() => playSongs(c.songs)));
  const card = el(
    'button',
    { className: 'card album', onclick: () => openCollection(c) },
    art,
    el('div', { className: 'name', textContent: c.name, title: c.name }),
    el('div', { className: 'meta', textContent: c.by || songCount(c) }),
  );
  card.menu = () => [
    ['Play', () => playSongs(c.songs)],
    ['Shuffle', () => playSongs(c.songs, null, true)],
    ['Play Next', () => addSongs(c.songs, true), !!playingSong()],
    ['Add to Queue', () => addSongs(c.songs), !!playingSong()],
    ['Show Songs', () => openCollection(c)],
    [''],
    ['Refresh', () => $('refresh').click()],
  ];
  return card;
}
function songRow(s, number, list) {
  const start = () => (playingSong()?.id === s.id ? toggleMusic() : playSongs(list || music.shown, s));
  const picture = list ? el('span', { className: 'number', textContent: number + 1 }) : poster(s.cover, '');
  picture.append(playIcon(start));
  const row = el(
    'button',
    { className: 'song', onclick: start },
    picture,
    el('b', { textContent: s.title }),
    el('span', { className: 'meta', textContent: s.artist || s.band }),
    el('span', { className: 'meta album', textContent: list ? '' : s.album }),
    el('span', { className: 'meta', textContent: s.length ? songClock(s.length) : '' }),
  );
  row.dataset.song = s.id;
  row.menu = () => [
    ['Play', () => playSongs(list || music.shown, s)],
    ['Play Next', () => addSongs([s], true), !!playingSong()],
    ['Add to Queue', () => addSongs([s]), !!playingSong()],
    ['Copy Song Link', () => copySongLink(s)],
  ];
  return row;
}
function addSongs(songs, next) {
  music.queue.splice(next ? music.at + 1 : music.queue.length, 0, ...songs);
  toast(next ? 'Plays next' : 'Added to the queue');
}
function openCollection(c) {
  shownTitle = null;
  const length = Math.round(c.songs.reduce((sum, s) => sum + (s.length || 0), 0) / 60);
  const about = [c.by, c.year || '', songCount(c), length ? `${length} min` : ''];
  $('dlg').replaceChildren(
    heading(
      c.name,
      c.cover,
      about.filter(Boolean).join(' · '),
      el('button', { className: 'primary', textContent: 'Play All', onclick: () => playSongs(c.songs) }),
      el('button', { textContent: 'Shuffle', onclick: () => playSongs(c.songs, null, true) }),
    ),
    el('div', { className: 'songs' }, ...c.songs.map((s, i) => songRow(s, i, c.songs))),
  );
  $('dlg').firstChild.classList.add('square');
  markSong();
  showSheet();
  $('dlg').scrollTop = 0;
}
function markSong() {
  const id = playingSong()?.id;
  for (const row of document.querySelectorAll('[data-song]')) {
    const on = row.dataset.song === id;
    row.classList.toggle('on', on);
    row.querySelector('.playnow use').setAttribute('href', on && !audio.paused ? '#pause' : '#play');
  }
}

const mixed = (list) => {
  const left = [...list],
    out = [];
  while (left.length) out.push(...left.splice(Math.floor(Math.random() * left.length), 1));
  return out;
};
function playSongs(songs, first, shuffle = music.shuffle && !!first) {
  if (shuffle) {
    songs = first ? [first, ...mixed(songs.filter((s) => s !== first))] : mixed(songs);
    music.shuffle = true;
  }
  music.queue = [...songs];
  music.failed = 0;
  playAt(first && !shuffle ? songs.indexOf(first) : 0);
}
function playAt(at) {
  music.at = at;
  const s = playingSong();
  if (!s) return stopMusic();
  audio.src = new URL(s.url, home).href;
  audio.play().catch(() => {});
  drawPlayer();
  markSong();
}
function nextSong(byItself) {
  if (byItself && music.repeat === 'one') return playAt(music.at);
  if (music.at + 1 < music.queue.length) return playAt(music.at + 1);
  if (music.repeat === 'all' && music.queue.length) return playAt(0);
  if (byItself) reportSong('stop');
}
function previousSong() {
  if (audio.currentTime > 4 || music.at < 1) audio.currentTime = 0;
  else playAt(music.at - 1);
}
function stopMusic() {
  if (playingSong()) reportSong('stop');
  music.queue = [];
  music.at = -1;
  audio.pause();
  audio.removeAttribute('src');
  showPlaying('audio', null);
  drawPlayer();
  markSong();
}
function reportSong(state) {
  const s = playingSong();
  if (!s || offline) return;
  const body = JSON.stringify({ id: s.id, viewer: thisPage + 'm', state });
  ask('web/playing', { method: 'POST', headers: { 'X-Media': '1' }, body, keepalive: true }).catch(() => {});
}
// a paused song is not playing, and between two songs it is never really paused
setInterval(() => !audio.paused && !audio.error && reportSong('on'), 20000);
audio.addEventListener('play', () => reportSong('on'));
audio.addEventListener('pause', () => audio.paused && !audio.ended && reportSong('stop'));
addEventListener('pagehide', () => reportSong('stop'));

function drawPlayer() {
  const s = playingSong();
  $('tunes').hidden = !s;
  document.body.classList.toggle('has-music', !!s);
  if (!s) return;
  $('tunes-art').replaceChildren(poster(s.cover, ''));
  $('tunes-title').textContent = s.title;
  $('tunes-artist').textContent = [s.artist || s.band, s.album].filter(Boolean).join(' · ');
  $('tunes-shuffle').classList.toggle('on', music.shuffle);
  $('tunes-repeat').classList.toggle('on', music.repeat !== 'off');
  $('tunes-repeat').title = { off: 'Repeat Is Off', all: 'Repeating Everything', one: 'Repeating This Song' }[
    music.repeat
  ];
  $('tunes-one').hidden = music.repeat !== 'one';
  drawSongTime();
}
function drawSongTime() {
  const length = audio.duration || playingSong()?.length || 0;
  $('tunes-bar').max = length || 1;
  if (!$('tunes-bar').matches(':active')) $('tunes-bar').value = audio.currentTime;
  $('tunes-bar').style.setProperty('--p', `${length ? (audio.currentTime / length) * 100 : 0}%`);
  $('tunes-time').textContent = `${songClock(audio.currentTime)} / ${songClock(length)}`;
  use('tunes-toggle', audio.paused ? 'play' : 'pause');
  $('tunes-toggle').title = audio.paused ? 'Play' : 'Pause';
}
for (const name of ['timeupdate', 'play', 'pause', 'durationchange'])
  audio.addEventListener(name, drawSongTime);
audio.onplaying = () => {
  music.failed = 0;
  if (now) video.pause();
};
for (const name of ['play', 'pause']) audio.addEventListener(name, markSong);
audio.onended = () => nextSong(true);
audio.onerror = () => {
  if (!playingSong()) return;
  toast(
    offline && !playingSong().server
      ? 'Host Server is Offline'
      : `Your browser cannot play ${playingSong().title}`,
  );
  // a folder full of broken files should not race through the whole queue
  if (++music.failed < 5 && !offline) setTimeout(() => nextSong(true), 1200);
};
video.addEventListener('play', () => audio.pause());

const toggleMusic = () => (audio.paused ? audio.play().catch(() => {}) : audio.pause());
$('playall').onclick = () => playSongs(music.shown);
$('shuffleall').onclick = () => playSongs(music.shown, null, true);
$('tunes-toggle').onclick = toggleMusic;
$('tunes-next').onclick = () => nextSong();
$('tunes-prev').onclick = previousSong;
$('tunes-close').onclick = stopMusic;
$('tunes-bar').oninput = () => (audio.currentTime = $('tunes-bar').value);
$('tunes-shuffle').onclick = () => {
  music.shuffle = !music.shuffle;
  store.set('music-shuffle', music.shuffle ? 'yes' : 'no');
  const rest = music.queue.slice(music.at + 1);
  if (music.shuffle) music.queue = [...music.queue.slice(0, music.at + 1), ...mixed(rest)];
  else {
    // back to the order of the library
    const order = new Map(music.songs.map((s, i) => [s.id, i]));
    rest.sort((a, b) => order.get(a.id) - order.get(b.id));
    music.queue = [...music.queue.slice(0, music.at + 1), ...rest];
  }
  drawPlayer();
};
$('tunes-repeat').onclick = () => {
  music.repeat = { off: 'all', all: 'one', one: 'off' }[music.repeat];
  store.set('music-repeat', music.repeat);
  drawPlayer();
};
$('tunes-list').onclick = () => {
  shownTitle = null;
  const left = music.queue.slice(music.at);
  $('dlg').replaceChildren(
    heading('Playing Next', null, `${left.length - 1} Left`),
    el('div', { className: 'songs' }, ...left.slice(0, 200).map((s, i) => songRow(s, i, music.queue))),
  );
  markSong();
  showSheet();
};
async function copySongLink(s) {
  try {
    if (s.server) await copy(await sharedLink({ url: s.id, server: s.server }));
    else {
      const r = await ask('web/link?' + new URLSearchParams({ url: '/' + s.url }));
      if (!r.ok) throw new Error();
      await copy(new URL((await r.json()).url, home).href);
    }
    toast('Song link copied');
  } catch {
    toast('Could not copy the link');
  }
}
$('tunes-link').onclick = () => copySongLink(playingSong());
const drawSongVolume = () => $('tunes-volume').style.setProperty('--p', audio.volume * 100 + '%');
$('tunes-volume').value = audio.volume = Number(store.get('music-volume') ?? 1);
drawSongVolume();
$('tunes-volume').oninput = () => {
  audio.volume = $('tunes-volume').value;
  drawSongVolume();
  store.set('music-volume', audio.volume);
};
// a video or the radio may have had these, so every start sets them again
function songKeys() {
  const s = playingSong();
  if (!s) return;
  showPlaying('audio', {
    kind: 'song',
    id: s.id,
    title: s.title,
    artist: s.artist || s.band,
    album: s.album,
    image: s.cover,
  });
  if (!('mediaSession' in navigator)) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: s.title,
    artist: s.artist || s.band,
    album: s.album,
    artwork: s.cover ? [{ src: new URL(s.cover, home).href, sizes: '420x420', type: 'image/jpeg' }] : [],
  });
  for (const [name, run] of Object.entries({
    play: toggleMusic,
    pause: toggleMusic,
    nexttrack: () => nextSong(),
    previoustrack: previousSong,
    seekto: (e) => (audio.currentTime = e.seekTime),
  }))
    try {
      navigator.mediaSession.setActionHandler(name, run);
    } catch {} // not every browser knows them all
}
audio.addEventListener('play', songKeys);

const musicMenu = () => [
  [audio.paused ? 'Play Music' : 'Pause Music', toggleMusic, !!playingSong()],
  ['Next Song', () => nextSong(), !!playingSong()],
  ['', null, !!playingSong()],
];

$('tunes').menu = () => [
  ...musicMenu(),
  ['Previous Song', previousSong],
  ['Copy Song Link', () => $('tunes-link').click()],
  ['Playing Next', () => $('tunes-list').click()],
  [''],
  ['Stop and Close', stopMusic],
];

keepChoice('musicview', 'musicfrom');

addPlugin(pluginId, {
  controls: ['musicview', 'musicfrom', 'playall', 'shuffleall'],
  draw: drawMusic,
  others: () => music.shared.length > 0,
  entered: () => filter === pluginId && loadMusic(),
  async refresh(online) {
    if (filter !== pluginId && !playingSong()) return;
    await new Promise((done) => setTimeout(done, online ? 1200 : 0)); // the folder is read in the background
    await loadMusic();
  },
  menu: musicMenu,
});
