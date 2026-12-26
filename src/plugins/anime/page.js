addPlugin(pluginId, {
  controls: ['animetype'],
  shows: (t) => TYPES[$('animetype').value](t),
  sign: () => !titles.some((t) => t.anime) && ['star', 'No Anime Yet'],
});
$('animetype').onchange = () => draw();
