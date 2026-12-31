# Pre-Release Plugins

Plugins that are not part of the stable version of Awoovie yet. The app reads this folder from the
`pre-release` branch and offers them under Pre-Release Plugins on the Plugins tab.

> These plugins are not confirmed to work with the stable version. They may become part of it in the future.

## What is here now

**VRChat Playback** also works with Watch Together. Turn on "Watch Parties in VRChat" in its settings in the
app. On the website, open a movie or series, turn on "VRChat Watch Party" and press "Copy VRChat Link". The
party starts when VRChat plays that link. Others can join it on the front page, and it goes on as long as
someone watches it in VRChat. Playing the video on the website starts one as well, and copies its link. In a
party that is going on, the same switch is in the window of Watch Together. The link shows what the party is
showing, also when someone pauses, skips or picks another video. Turn it off to end it in VRChat, the party on
the website goes on.

- It is a live stream: everything arrives 10 to 15 seconds later, and a pause is a picture with a pause sign.
- It needs an AVPro player and Online Converter, which is turned on with it. "Convert Originals While They Play" has
  to be on in the settings of that one, or "Transcode on This Server" in its pre-release version.
- Others with an account can join the party in their browser. It is on the front page with a Join button and says
  "Also in VRChat".
- Any watch party on the front page has "Copy VRChat Link" next to Join, to watch it in VRChat without joining in a
  browser. People in the party can turn that off with the switch.
- The link works as long as someone is in the party, on the website or in VRChat. The next party has its own.
- Videos from a Jellyfin and External are not shown.

A movie or series with more than one language has "VRChat Audio" on its page, and "VRChat Subtitles" when it has any.
The subtitles are drawn into the picture. Copy a new link after you choose. Default is what the app does by itself:
the preferred audio from Settings, and for anime Japanese with English subtitles.

**Online Converter** now has everything that converts videos while they play, so it gets updates of its own and other
plugins can do it in another way. Its settings have two ways, which can be used together:

- "Transcode on This Server" is what it always did, with a limit for how many at the same time. VRChat, TV apps and
  iPhones always use this one, because their players can't convert by themselves.
- "Transcode in the Viewer's Browser" can be before this server, when this server can't (it is off or full), or never.
  The picture stays as it is and only the sound is made new, from AC3, EAC3, DTS, TrueHD and others. The browser gets
  the whole original, so this takes more upload. When a browser can't do it, this server does.
- It needs Awoovie 1.3.0-pre_release.3. What is in its folder `browser` comes from
  [Mediabunny](https://mediabunny.dev), see the [licenses](converter/browser/README.md).

**Watch Together** can also let people in who have no account. Turn on "Invite Links Work Without an Account" in its
settings in the app. The invite link of a watch party then opens a page where they type a name and watch along.

- Everyone who gets the link can join, up to 20 guests in a party. Each party has its own link, which stops working
  when the party ends.
- Guests only see what the party is watching, not the library. Only whoever started the party can play, pause and skip.
- When everyone with an account has left, the party ends after two minutes.
- Turning the setting off sends all guests away. Videos from a Jellyfin are not shown to them.

**Korean** is a new tab for Korean movies and series, the way Anime has one. They leave Movies and Series while it is
on. The app looks up what is Korean, and a folder called "Korean" or "K-Drama" counts too. With Other Servers it also
has the Korean titles from those.

**Radio** is a new tab with stations from all over the world, by country, genre or name. The star keeps a station in
"My Stations", everyone has their own. The radio plays on while you look around, and stops when a video or song starts.

- The stations come from [Radio Browser](https://www.radio-browser.info), a free directory that everyone can add to.
  Awoovie doesn't check them.
- The browser asks the directory and plays the station by itself, not through this PC. Both see the address of the
  listener, but not their name.
- Stations without https are left out, because browsers don't play them on a secure website.
- With your own web hosting it also works while this PC is off. Stars you press then are saved in that browser, and
  in your account when the PC is back.

**Other Servers** is the next version of Jellyfin. It also takes a Silo, and its settings in the app have a switch for
each kind of server. Everything people added stays. Under My Servers on the website, each owner can limit how many
streams and conversions run on their server at the same time. The [guide](../docs/guide.md#other-servers) has more.

- It needs Awoovie 1.3.0-pre_release.3.
- Videos use the languages for audio and subtitles from Settings, like your own. VRChat gets the subtitles in the picture.
- A Silo also plays in VRChat, and while the host is off with your own web hosting. It has no music.

- A Silo can be added with the address of its website, its CDN one or the one for Jellyfin apps.
- Big libraries load in the background. With more than 8,000 movies and episodes only the titles are read, and the
  episodes of a series when someone opens it.
- Posters and covers come straight from the other server when its owner turned on links to it.
- Movies and series show the description, ratings, age rating and years from their server.
- Books from a Jellyfin are in the Books tab, with the pre-release version of Books.

**Books** and **Music** have a list of genres and the switch "Hide Other Servers", and show an icon when they are
empty. Books also shows and opens the books from Jellyfins that people share. All files are read once more after
the update, to find their genres.

- They need Awoovie 1.3.0-pre_release.2.

**External** has a category for anime: about 40 free films from Wikimedia Commons, most of them shorts from 1907 to
1952. The list is picked by hand, because many files elsewhere that say they are free are not. They have no English
subtitles, and they are WebM files, which may not play in VRChat.

## Trying your own changes

When this folder is next to `Awoovie.exe`, Settings has "Development Mode" under Advanced. While it is on, the
app uses the plugins in this folder instead of the ones on GitHub. After a change, press "Load Plugins Again" on
the Plugins tab and reload the website. It needs no new version and no push.

Your own plugin can be here too while you work on it. It is in the list on the Plugins tab right away, marked
Community and turned off, and needs no line in `plugins.json`. When you also have it installed from GitHub, the
one in this folder is used, with the same settings. Awoovie knows its own plugins by the `github` in their
`plugin.json`, so yours needs your own link there, or none and an `author`. To take it out of the list, move its folder
somewhere else. Don't add it when you commit.

## Adding one

1. Put the plugin in a folder here with the same name as its `id`, for example `guestbook`.
   [Making a Plugin](../docs/plugins.md) explains what goes in it.
2. In its `plugin.json`, set `github` to
   `https://github.com/maybeJari/Awoovie/tree/pre-release/pre-release-plugins/guestbook`,
   and `app` to the oldest version of Awoovie it works with.
3. Set `version` to `1.0.0-pre_release`. The next ones are `1.0.0-pre_release.2`, `1.0.0-pre_release.3` and so on.
4. Add the name of the folder to [plugins.json](plugins.json): `["together", "vrchat", "guestbook"]`
5. Run `python src/plugin_check.py`. It says what is not right.
6. Push it to the `pre-release` branch. It needs no build and no release.

For an update, use the next `version` in its `plugin.json` and push again.

## Trying a new version of a plugin that comes with Awoovie

Copy its folder from `src/plugins` to here and change that copy, the stable one stays as it is. In its
`plugin.json`:

- Set `github` to its folder here, like above.
- Set `version` to the one it is going to have with `-pre_release` after it. From `1.2.0` that is
  `1.3.0-pre_release`.

Add the name of the folder to `plugins.json` as well. "Use Pre-Release Version" only shows in the settings of plugins
that are in it. When it is finished, put the changed files back in `src/plugins`, with the old `github`
and the `version` without `-pre_release`, delete the folder here and take it out of `plugins.json`.

## Making one part of the stable version

Move its folder to `src/plugins` and take it out of `plugins.json`. In its `plugin.json`, change `github` to
`https://github.com/maybeJari/Awoovie/tree/main/src/plugins/guestbook`, take `-pre_release` off
its `version`, and set `app` to the version of Awoovie it comes with. Keep the `id`: people who already have the
plugin then keep their settings and files when they update Awoovie.
