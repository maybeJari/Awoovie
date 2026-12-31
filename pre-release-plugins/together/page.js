// Watch Together: everyone in a room sees the same moment, only whoever started it can play, pause and skip
let room = null,
  openRooms = [];

// VRChat Playback starts parties too and reads the same choice
const wantsPrivate = () => store.get('party-private') === '1';

// how long a restart of the server may take
const PATIENT = 180000;
const partyMark = () => ({ viewer: thisPage });
async function askRoom(path, data = {}) {
  const r = await ask(`web/plugin/${pluginId}/${path}`, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ ...partyMark(), ...data }),
  });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error);
  return out;
}
const inRoom = () => !!now && !!room && placeKey(now.file) === room.file;
// where the room is right now
const exactPlace = () => room.at + (room.playing && !room.held ? (performance.now() - room.got) / 1000 : 0);
// below zero the next episode has not begun yet
const roomPlace = () => Math.max(0, exactPlace());

// also works while the page is being closed
const sayGoodbye = (id) =>
  navigator.sendBeacon(new URL(`web/plugin/${pluginId}/${id}/leave`, home), JSON.stringify(partyMark()));

async function startRoom() {
  const mine = now;
  try {
    const state = await askRoom('start', {
      file: placeKey(now.file),
      at: video.currentTime,
      playing: !video.paused,
      private: wantsPrivate(),
    });
    if (now !== mine) return sayGoodbye(state.id);
    enterRoom(state);
    copyInvite();
  } catch (e) {
    toast(offline ? 'Host Server is Offline' : e.message);
  }
}
async function joinRoom(id) {
  if (room?.id === id) return;
  leaveRoom();
  try {
    const state = await askRoom(id + '/join');
    if (!everything().some((t) => t.files.some((f) => placeKey(f) === state.file)))
      await Promise.allSettled(tellPlugins('load', state.file));
    enterRoom(state);
  } catch (e) {
    toast(offline ? 'Host Server is Offline' : e.message);
    if (location.hash.startsWith('#together/')) history.replaceState(null, '', location.pathname);
    checkStatus().catch(() => {});
  }
}
function enterRoom(state) {
  room = { ...state, mark: 0, sought: 0, lead: 0, touched: performance.now() };
  setSpeed(1);
  $('speed').disabled = true;
  applyRoom(state);
  listenToRoom(room);
}
function leaveRoom(ended) {
  if (!room) return;
  if (!ended) sayGoodbye(room.id);
  room = null;
  $('speed').disabled = false;
  setSpeed(Number($('speed').value));
  stage.classList.remove('held');
  drawParty();
}
async function listenToRoom(mine) {
  let failed = 0,
    since = 0;
  while (room === mine) {
    const query = new URLSearchParams({ ...partyMark(), have: mine.mark });
    const r = await ask(`web/plugin/${pluginId}/${mine.id}?${query}`, { cache: 'no-store' }).catch(() => ({}));
    if (room !== mine) return;
    if (r.ok) {
      failed = 0;
      applyRoom(await r.json());
      continue;
    }
    if (!failed++) since = performance.now();
    const ended = r.status === 404 && failed > 1;
    if (ended || performance.now() - since > PATIENT) {
      toast(ended ? 'This watch party has ended' : 'Lost the connection to the watch party');
      return leaveRoom(true);
    }
    await new Promise((done) => setTimeout(done, 1500));
  }
}
let looked = '';
function applyRoom(state) {
  if (!room || state.id !== room.id || state.mark < room.mark) return;
  const news = state.mark > room.mark && room.mark;
  Object.assign(room, { invite: '' }, state, { got: performance.now() });
  if (news && state.note && state.by !== thisPage) toast(state.note);
  drawParty();
  if (inRoom()) return follow();
  for (const t of everything())
    for (const f of t.files)
      if (placeKey(f) === room.file && (f.converted || playable(f)))
        return now ? location.replace('#' + address(f)) : openFromRoom(address(f));
  // its title may be one that nobody has opened here yet
  if (looked !== room.file) {
    looked = room.file;
    return Promise.allSettled(tellPlugins('load', looked)).then(() => applyRoom({ ...state, note: '' }));
  }
  toast('This video can not be played here');
  leaveRoom();
}
function openFromRoom(hash) {
  // an invite link has its own address, going back should not lead to it again
  if (location.hash.startsWith('#together/')) location.replace('#' + hash);
  else go(hash);
}
// what someone did here, for everyone
async function tellRoom(change) {
  if (!room) return;
  if (!room.yours) {
    toast(`Only ${room.owner} can control this watch party`);
    if (change.file) return applyRoom({ ...room, at: exactPlace() });
    room.sought = 0;
    return follow();
  }
  const mine = room;
  Object.assign(room, { at: video.currentTime }, change, {
    got: performance.now(),
    touched: performance.now(),
  });
  try {
    const { at, playing } = room;
    const state = await askRoom(room.id + '/set', { at, playing, file: change.file || '' });
    if (room === mine) applyRoom(state);
  } catch (e) {
    if (room === mine) toast(e.message);
  }
}
function setSpeed(rate) {
  if (video.playbackRate !== rate) video.defaultPlaybackRate = video.playbackRate = rate;
}
// keeps this video where the others are
function follow() {
  if (!inRoom() || !video.duration) return;
  const place = roomPlace(),
    late = place - video.currentTime,
    waited = performance.now() - room.sought;
  stage.classList.toggle('held', room.held);
  if (place >= video.duration - 1) return; // the end comes by itself
  if (room.held || !room.playing || exactPlace() < 0) {
    if (!video.paused) {
      room.touched = performance.now();
      video.pause();
    }
    setSpeed(1);
    if (Math.abs(late) > 0.3 && !video.seeking) video.currentTime = place;
    else if (room.held && video.readyState >= 3 && !video.seeking && room.told !== room.mark) {
      room.told = room.mark;
      askRoom(room.id + '/ready', { mark: room.mark }).then(applyRoom, () => {});
    }
    return;
  }
  if (video.paused && !video.ended) {
    room.touched = performance.now();
    video.play().catch(() => {});
  }
  if (video.seeking || video.readyState < 3) return;
  if (room.count === 1 && room.yours && Math.abs(late) > 0.5) {
    // nobody to catch up with
    Object.assign(room, { at: video.currentTime, got: performance.now() });
    askRoom(room.id + '/settle', { at: room.at }).catch(() => {});
    return setSpeed(1);
  }
  if (Math.abs(late) > 4) {
    if (waited < 3000) return;
    // loading took a while the last time, so aim a bit further
    room.lead = waited < 30000 ? Math.min(12, Math.max(0, room.lead + late)) : 0;
    room.sought = performance.now();
    video.currentTime = Math.min(video.duration - 1, place + room.lead);
  } else setSpeed(Math.abs(late) < 0.12 ? 1 : 1 + Math.max(-0.08, Math.min(0.08, late * 0.15)));
}
setInterval(follow, 1000);
for (const name of ['canplay', 'seeked', 'loadedmetadata']) video.addEventListener(name, follow);
// media keys and the small window play and pause without our buttons
for (const name of ['play', 'pause'])
  video.addEventListener(name, () => {
    const playing = name === 'play';
    if (!room || room.held || room.playing === playing || !inRoom()) return;
    if (document.hidden || video.ended || video.seeking || performance.now() - room.touched < 700) return;
    tellRoom({ playing });
  });
addEventListener('pagehide', () => leaveRoom());

// with an account, or for everyone when the owner allows that
const inviteLink = ({ id, invite }) =>
  invite ? new URL(invite, home).href : location.origin + location.pathname + '#together/' + id;
async function copyInvite(which = room) {
  await copy(inviteLink(which));
  toast('Invite link copied. Send it to your friends.');
}
function privateSwitch(checked, change) {
  const box = el('input', { type: 'checkbox', checked });
  box.setAttribute('role', 'switch');
  box.onchange = () => change(box.checked);
  const title = 'Not on the front page of others. Only people with the invite link can join.';
  return el('label', { className: 'toggle', title }, box, 'Private Watch Party');
}
async function setPrivate(on, id = room.id) {
  try {
    applyRoom(await askRoom(id + '/private', { private: on }));
    store.set('party-private', on ? '1' : ''); // the next one starts the same way
    await checkStatus();
  } catch (e) {
    toast(offline ? 'Host Server is Offline' : e.message);
    drawParty();
  }
}
function drawParty() {
  stage.classList.toggle('led', !!room && !room.yours);
  $('partybtn').hidden = !now || !!now.title.external;
  $('partybtn').classList.toggle('lit', !!room);
  $('partycount').textContent = room ? room.people.length : '';
  $('party').replaceChildren(
    el('b', { textContent: 'Watch Together' }),
    ...(room
      ? [
          el('p', { textContent: room.people.join(', ') }),
          el('p', {
            textContent: `${room.yours ? 'Only you' : `Only ${room.owner}`} can play, pause and skip.`,
          }),
          ...(room.invite
            ? [el('p', { textContent: 'Anyone with the invite link can join, also without an account.' })]
            : []),
          ...(room.yours
            ? [privateSwitch(room.private, (on) => setPrivate(on))]
            : room.private
              ? [el('p', { textContent: 'This party is private, only people with the link find it.' })]
              : []),
          el('button', {
            className: 'primary',
            textContent: 'Copy Invite Link',
            onclick: () => copyInvite(),
          }),
          el('button', { textContent: 'Leave', onclick: () => leaveRoom() }),
        ]
      : [
          el('p', {
            textContent:
              (wantsPrivate()
                ? 'Friends can only join with the invite link.'
                : 'Friends with an account here join with a link or the Join button on their front page.') +
              ' Only you can play, pause and skip.',
          }),
          privateSwitch(wantsPrivate(), (on) => {
            store.set('party-private', on ? '1' : '');
            drawParty();
          }),
          el('button', { className: 'primary', textContent: 'Start a Watch Party', onclick: startRoom }),
        ]),
  );
}
$('partybtn').onclick = () => {
  $('menu').classList.remove('on');
  $('party').classList.toggle('on');
  drawParty();
  wake();
};

// on the front page: what others are watching
let drawn = '';
function drawRooms(rooms) {
  const mark = JSON.stringify([rooms, room?.id]);
  if (mark === drawn) return;
  drawn = mark;
  openRooms = rooms.filter((r) => r.id !== room?.id);
  $('rooms').hidden = !openRooms.length;
  $('rooms').replaceChildren(
    ...openRooms.map((r) =>
      el(
        'div',
        {},
        el(
          'span',
          { textContent: `${r.people.join(', ')} ${r.people.length > 1 ? 'are' : 'is'} watching ` },
          el('b', { textContent: r.title }),
          r.private ? el('span', { className: 'dim', textContent: ' · Private' }) : '',
        ),
        ...(r.yours
          ? [el('button', { textContent: 'Invite', title: 'Copy Invite Link', onclick: () => copyInvite(r) })]
          : []),
        ...(r.owner
          ? [
              el('button', {
                textContent: r.private ? 'Make Public' : 'Make Private',
                title: r.private
                  ? 'Show it on the front page of others'
                  : 'Only you see it here then. Others need the invite link to join.',
                onclick: () => setPrivate(!r.private, r.id),
              }),
            ]
          : []),
        el('button', { className: 'primary', textContent: 'Join', onclick: () => joinRoom(r.id) }),
      ),
    ),
  );
}

$('resume').before($('rooms'));
$('menu').after($('party'), $('heldnote'));
$('ccbtn').before($('partybtn'));
Object.defineProperty(party, 'room', { get: () => room });
Object.defineProperty(party, 'led', { get: () => !!room && !room.yours });
Object.assign(party, {
  joined: inRoom,
  place: roomPlace,
  tell: tellRoom,
  leave: leaveRoom,
  draw: drawParty,
  close: () => $('party').classList.remove('on'),
});
addPlugin(pluginId, {
  always: ['rooms', 'partybtn', 'party'],
  status: drawRooms,
  route(hash) {
    const [, id] = hash.match(/^#together\/(\w+)$/) || [];
    if (id) joinRoom(id);
    return !!id;
  },
  playerMenu: () => [['Watch Together', () => $('partybtn').click(), !$('partybtn').hidden]],
});
