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
// one link that shows what the watch party is showing, also when someone pauses, skips or picks another video
async function copyPartyLink() {
  const r = await ask(`web/plugin/${pluginId}/party?` + new URLSearchParams({ id: party.room.id }));
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || 'Could not copy the link');
  await copy(new URL(out.url, home).href);
  toast('Link copied. Paste it into an AVPro player in VRChat as a stream. It is up to 15 seconds behind.');
}
const PARTY_LINK = 'Copy VRChat Link for This Party';
const partyLink = () => copyPartyLink().catch((e) => toast(e.message));
// Watch Together draws its window again after every change
const panel = $('party');
if (panel)
  new MutationObserver(() => {
    if (party.room && status.transcode && !panel.querySelector('.vrchat'))
      panel.append(el('button', { className: 'vrchat', textContent: PARTY_LINK, onclick: partyLink }));
  }).observe(panel, { childList: true });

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
    [PARTY_LINK, partyLink, !!party.room && !!status.transcode],
  ],
});
