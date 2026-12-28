# Pre-Release Plugins

Plugins that are not part of the stable version of Awoovie yet. The app reads this folder from the
`pre-release` branch and offers them under Pre-Release Plugins on the Plugins tab.

> These plugins are not confirmed to work with the stable version. They may become part of it in the future.

## Adding one

1. Put the plugin in a folder here with the same name as its `id`, for example `guestbook`.
   [Making a Plugin](../docs/plugins.md) explains what goes in it.
2. In its `plugin.json`, set `github` to
   `https://github.com/maybeJari/Awoovie/tree/pre-release/pre-release-plugins/guestbook`,
   and `app` to the oldest version of Awoovie it works with.
3. Set `version` to `1.0.0-pre_release`. The next ones are `1.0.0-pre_release.2`, `1.0.0-pre_release.3` and so on.
4. Add the name of the folder to [plugins.json](plugins.json): `["guestbook"]`
5. Run `python src/plugin_check.py`. It says what is not right.
6. Push it to the `pre-release` branch. It needs no build and no release.

For an update, use the next `version` in its `plugin.json` and push again.

## Trying a new version of a plugin that comes with Awoovie

Those stay in `src/plugins`. Change the plugin on the `pre-release` branch only, and give it the version it is
going to have with `-pre_release` after it. From `1.1.2` that is `1.1.3-pre_release`. People who turned on "Use
Pre-Release Version" for it get that one. Before you merge it into `main`, make it `1.1.3`. Then everyone gets it.

## Making one part of the stable version

Move its folder to `src/plugins` and take it out of `plugins.json`. In its `plugin.json`, change `github` to
`https://github.com/maybeJari/Awoovie/tree/main/src/plugins/guestbook`, take `-pre_release` off
its `version`, and set `app` to the version of Awoovie it comes with. Keep the `id`: people who already have the
plugin then keep their settings and files when they update Awoovie.
