// links for video players in VRChat, which can't sign in
// the original works there too, the server or the jellyfin converts it while it plays
const works = (f) => f.converted || (!f.download && (f.server || (f.source && status.transcode)));
// a player there only knows the link it was given, so with autoplay the next episodes are in it too
const autoplay = new Set(JSON.parse(store.get('vrchat-autoplay') || '[]'));
function goesOn(f) {
  if (f.server || !status.transcode || !works(f) || f.season === null || f.episode === null) return false;
  const later = (o) => o.season > f.season || (o.season === f.season && o.episode > f.episode);
  const files = everything().find((t) => t.key === f.key)?.files || [];
  return files.some((o) => o.episode !== null && later(o) && works(o));
}
const withNext = (f) => autoplay.has(f.key) && goesOn(f);
async function link(f) {
  const next = withNext(f);
  if (f.converted && !next) return fileUrl(f);
  if (f.server) return sharedLink(f, pluginId);
  const r = next
    ? await ask(`web/plugin/${pluginId}/episodes?` + new URLSearchParams({ id: f.url }))
    : await ask('web/link/stream?' + new URLSearchParams({ id: f.source.id, for: pluginId }));
  if (r.status === 401) signIn();
  if (!r.ok) throw new Error('Could not copy the link');
  return new URL((await r.json()).url, home).href;
}
const copied = (f) =>
  withNext(f)
    ? 'Link copied. Paste it into an AVPro player in VRChat, the next episodes play after this one.'
    : f.converted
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
let shared = { parties: false, open: [] };
const partyBox = el('div', { className: 'vrparty' });
const partyOn = () => !!party.room && shared.open.includes(party.room.id);
async function shareParty(on) {
  const { id } = party.room;
  const r = await ask(`web/plugin/${pluginId}/party`, {
    method: 'POST',
    headers: { 'X-Media': '1' },
    body: JSON.stringify({ id, on }),
  });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || 'That did not work. Try again.');
  shared.open = shared.open.filter((other) => other !== id).concat(on ? [id] : []);
  drawShare();
  if (!on) return toast('The watch party is not shown in VRChat anymore');
  await copy(new URL(out.url, home).href);
  toast('Link copied. Paste it into an AVPro player in VRChat as a stream. It is up to 15 seconds behind.');
}
const tryShare = (on) =>
  shareParty(on).catch((e) => {
    drawShare();
    toast(e.message);
  });
function drawShare() {
  if (!shared.parties || !party.room) return partyBox.replaceChildren();
  const box = el('input', { type: 'checkbox', checked: partyOn() });
  box.setAttribute('role', 'switch');
  box.onchange = () => {
    box.disabled = true;
    tryShare(box.checked);
  };
  partyBox.replaceChildren(
    el('label', { className: 'toggle' }, box, 'VRChat Watch Party'),
    ...(partyOn() ? [el('button', { textContent: 'Copy VRChat Link', onclick: () => tryShare(true) })] : []),
  );
}
// Watch Together draws its window again after every change
const panel = $('party');
if (panel)
  new MutationObserver(() => {
    if (panel.contains(partyBox)) return;
    drawShare();
    panel.append(partyBox);
    // someone else can have changed it, and the page does not ask by itself while a video is open
    if (party.room) checkStatus().catch(() => {});
  }).observe(panel, { childList: true });
function showShare(found) {
  if (JSON.stringify(found) === JSON.stringify(shared)) return;
  shared = found;
  drawShare();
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

// the original plays there too, the server or the jellyfin converts it while it plays
function playsLive(f) {
  if (f.download) return false;
  const { type, video, tenbit, audio } = f.source || {};
  const plain = type === '.mp4' && video === 'h264' && !tenbit && ['aac', 'mp3', ''].includes(audio);
  if (f.server) return !!f.link || plain || convertersOf(f).length > 0;
  return !!f.source && status.transcode;
}

addPlugin(pluginId, {
  status: showShare,
  live: playsLive,
  liveText: () => 'in VRChat Without Converting First',
  buttons: (f) => (works(f) ? [button(f)] : []),
  notes: (f) => (f.converted || f.server || !works(f) ? [] : ['Plays in VRChat Without Converting First.']),
  titleButtons: (t) => (t.files.some(goesOn) ? [autoplaySwitch(t)] : []),
  titleMenu: (t, f, which) => [
    ['Copy VRChat Link' + (which && ` for${which}`), () => copyLink(f), !!works(f)],
  ],
  playerMenu: () => [
    ['Copy VRChat Link', () => copyLink(now.file), !!now && !now.title.external],
    ['Copy VRChat Link for This Party', () => tryShare(true), partyOn()],
  ],
});
