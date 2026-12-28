// shown while the app starts, the real page comes when it is ready
const starting = splash('starting');
followProgress(starting, 'ready').then(async (ended) => {
  if (ended === 'gone') return starting.fail('Awoovie stopped while it was starting. Open it again.');
  if (ended === 'closed') return sayGoodbye(starting);
  await starting.leave();
  location.reload();
});
