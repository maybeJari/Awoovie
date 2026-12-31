addPlugin(pluginId, {
  keepsApart: 'korean',
  controls: ['koreantype'],
  shows: (t) => TYPES[$('koreantype').value](t),
  sign: () => !everything().some(TYPES.korean) && ['taegeuk', 'No Korean Movies or Series Yet'],
});
$('koreantype').onchange = () => draw();
