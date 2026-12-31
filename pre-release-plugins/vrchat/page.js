// links for video players in VRChat, which can't sign in
// the original works there too, the server or the jellyfin converts it while it plays
function playsLive(f) {
  if (f.download) return false;
  if (!f.server) return !offline && !!f.source && status.transcode;
  if (jelly.servers.find((s) => s.id === f.server)?.error) return false; // it is not answering
  const { type, video, tenbit, audio } = f.source || {};
  const plain = type === '.mp4' && video === 'h264' && !tenbit && ['aac', 'mp3', ''].includes(audio);
  return !!f.link || plain || convertersOf(f).length > 0;
}
// whether a link would play right now, everything here only shows when it does
const works = (f) => (f.converted ? !offline : playsLive(f));
// a player there only knows the link it was given, so with autoplay the next episodes are in it too
const autoplay = new Set(JSON.parse(store.get('vrchat-autoplay') || '[]'));
function goesOn(f) {
  if (f.server || !status.transcode || !works(f) || f.season === null || f.episode === null) return false;
  const later = (o) => o.season > f.season || (o.season === f.season && o.episode > f.episode);
  const files = everything().find((t) => t.key === f.key)?.files || [];
  return files.some((o) => o.episode !== null && later(o) && works(o));
}
const withNext = (f) => autoplay.has(f.key) && goesOn(f);
// converted videos have their subtitles in a file, which players there can't show
const drawn = (f) => f.converted && !!(f.drawn ?? f.anime) && status.transcode;
// the languages someone picked for a movie or series, empty is what the app chooses
const looks = JSON.parse(store.get('vrchat-languages') || '{}');
const lookOf = (key) => ({ audio: '', subtitles: '', ...looks[key] });
const picked = (f) => status.transcode && !f.server && !!(lookOf(f.key).audio || lookOf(f.key).subtitles);
async function link(f) {
  const next = withNext(f);
  if (startsParty(f)) return partyLink(f, next);
  if (f.converted && !next && !drawn(f) && !picked(f)) return fileUrl(f);
  if (f.server) return sharedLink(f, pluginId);
  const own = next ? 'episodes' : (drawn(f) || picked(f)) && 'one';
  const r = own
    ? await ask(`web/plugin/${pluginId}/${own}?` + new URLSearchParams({ id: f.url, ...lookOf(f.key) }))
    : await ask('web/link/stream?' + new URLSearchParams({ id: f.source.id, for: pluginId }));
  if (r.status === 401) signIn();
  if (!r.ok) throw new Error('Could not copy the link');
  return new URL((await r.json()).url, home).href;
}
const copied = (f) =>
  startsParty(f)
    ? 'Link copied. The watch party starts when VRChat plays it, and is on the front page here to join.'
    : withNext(f)
      ? 'Link copied. Paste it into an AVPro player in VRChat, the next episodes play after this one.'
      : f.converted && !drawn(f) && !picked(f)
        ? 'VRChat link copied'
        : 'Link copied. Paste it into an AVPro player in VRChat, no need to convert first.';
async function copyLink(f) {
  await copy(await link(f));
  toast(copied(f));
}
function button(f) {
  const label = 'Copy VRChat Link',
    title = f.converted ? '' : 'Plays in VRChat (AVPro players) and TV apps without converting first.',
    b = el('button', { textContent: label, title });
  b.onclick = async () => {
    try {
      await copyLink(f);
      b.textContent = 'Copied!';
    } catch (e) {
      b.textContent = 'Failed';
      toast(e.message);
    }
    setTimeout(() => (b.textContent = label), 1500);
  };
  return b;
}
// a switch in the window of Watch Together. It sends the party to VRChat with one link, also when someone
// pauses, skips or picks another video
let shared = { parties: false, private: false, open: [], listed: [], fits: [], mine: [] };
const partyBox = el('div', { className: 'vrparty' });
const partyOn = () => !!party.room && shared.open.includes(party.room.id);
// not for a video from another server, or in a party of someone who did not send it to VRChat
const partyFits = () => shared.parties && !offline && !!party.room && shared.fits.includes(party.room.id);
// the titles that start a party for VRChat when someone plays them, and the video that did it already
const planned = new Set();
let begun = null,
  waiting = false,
  joining = '';
// with the switch on, a link starts the party too. It goes on as long as someone watches in VRChat
const startsParty = (f) => !now && shared.parties && !f.server && planned.has(f.key);
async function askParty(data) {
  const r = await ask(`web/plugin/${pluginId}/party`, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify(data),
  });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || 'That did not work. Try again.');
  return out;
}
// the same choice as in the window of Watch Together
const wantsHidden = () => shared.private && store.get('party-private') === '1';
async function partyLink(f, next) {
  const { id, url } = await askParty({
    file: placeKey(f),
    next,
    private: wantsHidden(),
    ...lookOf(f.key),
  });
  if (!shared.mine.some((m) => m.id === id)) shared.mine.push({ id, file: placeKey(f) });
  checkStatus().catch(() => {}); // so it is on the front page right away
  return new URL(url, home).href;
}
// says whether it worked, some browsers only allow this right after a click
const copies = (text) =>
  Promise.resolve(navigator.clipboard?.writeText(text).then(() => true)).then(Boolean, () => false);
async function shareParty(on, byItself, id = party.room.id) {
  // from the front page it stays as the people in it chose
  const look = on && now && party.room?.id === id ? lookOf(now.title.key) : {};
  const out = await askParty({ id, on, ...look });
  shared.open = shared.open.filter((other) => other !== id).concat(on ? [id] : []);
  drawShare();
  markRooms();
  if (!on) {
    if (now) planned.delete(now.title.key);
    return toast('The watch party is not shown in VRChat anymore');
  }
  const url = new URL(out.url, home).href;
  if (!byItself) await copy(url);
  else if (!(await copies(url)))
    return toast('The watch party has started. Press Copy VRChat Link in the Watch Together window.');
  toast('Link copied. Paste it into an AVPro player in VRChat as a stream. It is up to 15 seconds behind.');
}
const tryShare = (...how) =>
  shareParty(...how).catch((e) => {
    drawShare();
    toast(e.message);
  });
function drawShare() {
  drawPlan();
  // one that is on can always be turned off
  if (!partyFits() && !(shared.parties && partyOn())) return partyBox.replaceChildren();
  const box = el('input', { type: 'checkbox', checked: partyOn() });
  box.setAttribute('role', 'switch');
  box.onchange = () => {
    box.disabled = true;
    tryShare(box.checked);
  };
  partyBox.replaceChildren(
    // only whoever started the party can change it
    ...(party.led ? [] : [el('label', { className: 'toggle' }, box, 'VRChat Watch Party')]),
    ...(partyOn() && partyFits()
      ? [el('button', { textContent: 'Copy VRChat Link', onclick: () => tryShare(true) })]
      : []),
  );
}
// the same switch on the page of a movie or series, where there is no party yet
const panel = $('party');
const planBox = el('div', { className: 'vrparty' });
let planFor = null;
function drawPlan() {
  const t = planFor;
  const possible = t && !t.external && t.files.some((f) => !f.server && works(f));
  if (!shared.parties || !possible || !panel || panel.classList.contains('gone'))
    return planBox.replaceChildren();
  const box = el('input', { type: 'checkbox', checked: planned.has(t.key) });
  box.setAttribute('role', 'switch');
  box.onchange = () => {
    if (!box.checked) {
      planned.delete(t.key);
      drawPlan();
      const over = shared.mine.filter((m) => m.file === t.key || m.file.startsWith(t.key + '|'));
      for (const { id } of over) tryShare(false, false, id);
      return;
    }
    planned.add(t.key);
    drawPlan();
    toast('Now press Copy VRChat Link, or play it here. Both start a watch party.');
  };
  const title = 'Copy VRChat Link and playing it here both start a watch party. Needs an AVPro player.';
  planBox.replaceChildren(
    el('label', { className: 'toggle', title }, box, 'VRChat Watch Party'),
    ...(shared.private && planned.has(t.key) ? [hideSwitch(t)] : []),
  );
}
function hideSwitch(t) {
  const box = el('input', { type: 'checkbox', checked: wantsHidden() });
  box.setAttribute('role', 'switch');
  box.onchange = () => {
    store.set('party-private', box.checked ? '1' : '');
    party.draw();
    // the ones that a link started already
    for (const { id } of shared.mine.filter((m) => m.file === t.key || m.file.startsWith(t.key + '|')))
      askParty({ id, private: box.checked })
        .then(() => checkStatus())
        .catch((e) => toast(e.message));
  };
  const title = 'Not on the front page of others. Only people with the invite link can join.';
  return el('label', { className: 'toggle', title }, box, 'Private Watch Party');
}
function planSwitch(t) {
  planFor = t;
  drawPlan();
  return planBox;
}
// not before it plays, the party starts where the video is
video.addEventListener('playing', () => {
  if (!now || begun === now || party.room || !shared.parties || !planned.has(now.title.key)) return;
  begun = now;
  // the one that a link started already
  const mine = shared.mine.find((m) => m.file === placeKey(now.file));
  if (mine) {
    joining = mine.id;
    return location.replace('#together/' + mine.id);
  }
  waiting = true;
  party.draw();
  panel?.querySelector('button.primary')?.click();
});
// Watch Together draws its window again after every change
if (panel)
  new MutationObserver(() => {
    if (panel.contains(partyBox)) return;
    drawShare();
    panel.append(partyBox);
    if (party.room && joining === party.room.id) {
      joining = '';
      // VRChat has not opened it yet
      if (!party.room.playing) party.tell({ playing: true });
    }
    if (party.room && waiting && begun === now) {
      waiting = false;
      return tryShare(true, true);
    }
    // someone else can have changed it, and the page does not ask by itself while a video is open
    if (party.room) checkStatus().catch(() => {});
  }).observe(panel, { childList: true });
// on the front page: which parties are in VRChat too, and a link to watch them there without joining here
const rooms = $('rooms');
function markRooms() {
  const listed = shared.listed.filter((id) => id !== party.room?.id);
  const rows = [...(rooms?.children || [])];
  rows.forEach((entry, i) => {
    const id = rows.length === listed.length ? listed[i] : '';
    const on = shared.open.includes(id);
    const mark = entry.querySelector('.vrmark');
    if (on && !mark)
      entry.firstElementChild.append(
        el('span', { className: 'vrmark dim', textContent: ' · Also in VRChat' }),
      );
    else if (!on) mark?.remove();
    let send = entry.querySelector('.vrlink');
    if (!shared.parties || !shared.fits.includes(id)) return send?.remove();
    if (!send) {
      send = el('button', { className: 'vrlink', textContent: 'Copy VRChat Link' });
      send.onclick = () => tryShare(true, false, send.dataset.room);
      entry.lastElementChild.before(send);
    }
    send.dataset.room = id;
  });
}
if (rooms) new MutationObserver(markRooms).observe(rooms, { childList: true });
function showShare(found) {
  if (JSON.stringify(found) === JSON.stringify(shared)) return;
  shared = found;
  drawShare();
  markRooms();
}

// which audio and subtitles VRChat gets, only shown when there is something to choose
const languages = new Map();
const spoken = new Intl.DisplayNames(['en'], { type: 'language' });
function nameOf(code) {
  if (code === 'und') return 'Unknown';
  try {
    return spoken.of(code);
  } catch {
    return code.toUpperCase();
  }
}
function pickLanguages(t) {
  const box = el('div', { className: 'vrlanguages' });
  const files = t.files.filter((f) => !f.server && works(f)).slice(0, 3);
  if (!status.transcode || t.external || !files.length) return box;
  const fill = ({ audio, subtitles, usual }) => {
    const usually = (kind) => {
      const name = usual?.[kind] === 'off' ? 'None' : usual?.[kind] && nameOf(usual[kind]);
      return ['', name ? `Default (${name})` : 'Default'];
    };
    const look = lookOf(t.key);
    const pick = (kind, label, choices) => {
      const input = el(
        'select',
        {},
        ...choices.map(([value, textContent]) => el('option', { value, textContent })),
      );
      input.value = look[kind];
      if (input.selectedIndex < 0) input.value = '';
      input.onchange = () => {
        looks[t.key] = { ...lookOf(t.key), [kind]: input.value };
        store.set('vrchat-languages', JSON.stringify(looks));
        toast('Copy a new VRChat link to use it');
      };
      return el('label', {}, label, input);
    };
    const named = (codes) =>
      codes.map((code) => [code, nameOf(code)]).sort((a, b) => a[1].localeCompare(b[1]));
    box.replaceChildren(
      ...(audio.length > 1 ? [pick('audio', 'VRChat Audio', [usually('audio'), ...named(audio)])] : []),
      ...(subtitles.length
        ? [pick('subtitles', 'VRChat Subtitles', [usually('subtitles'), ['off', 'None'], ...named(subtitles)])]
        : []),
    );
  };
  const ids = files.map((f) => f.url).join(',');
  if (languages.has(ids)) fill(languages.get(ids));
  else
    ask(`web/plugin/${pluginId}/languages?` + new URLSearchParams({ ids }))
      .then((r) => (r.ok ? r.json() : null))
      .then((found) => {
        if (!found) return;
        languages.set(ids, found);
        fill(found);
      })
      .catch(() => {});
  return box;
}

function autoplaySwitch(t) {
  const box = el('input', { type: 'checkbox', checked: autoplay.has(t.key) });
  box.setAttribute('role', 'switch');
  box.onchange = () => {
    if (box.checked) autoplay.add(t.key);
    else autoplay.delete(t.key);
    store.set('vrchat-autoplay', JSON.stringify([...autoplay]));
  };
  const title = 'VRChat links from this series also play the episodes after it. Needs an AVPro player.';
  const text = 'Autoplay Next Episode in VRChat';
  return el('label', { className: 'toggle', style: 'width:fit-content;margin-top:8px', title }, box, text);
}

addPlugin(pluginId, {
  status: showShare,
  live: playsLive,
  liveText: () => 'in VRChat Without Converting First',
  buttons: (f) => (works(f) ? [button(f)] : []),
  notes: (f) => (f.converted || f.server || !works(f) ? [] : ['Plays in VRChat Without Converting First.']),
  titleButtons: (t) => [
    ...(t.files.some(goesOn) ? [autoplaySwitch(t)] : []),
    planSwitch(t),
    pickLanguages(t),
  ],
  titleMenu: (t, f, which) => [
    ['Copy VRChat Link' + (which && ` for${which}`), () => copyLink(f), !!works(f)],
  ],
  playerMenu: () => [
    ['Copy VRChat Link', () => copyLink(now.file), !!now && !now.title.external && works(now.file)],
    ['Copy VRChat Link for This Party', () => tryShare(true), partyOn() && partyFits()],
  ],
});
