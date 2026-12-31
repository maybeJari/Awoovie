# Making a Plugin

Everything on the website that is not the core is a plugin: Movies, Music, Jellyfin, Watch Together and
so on. Yours works the same way. A plugin is one folder with a `plugin.json`, and all other files are
optional.

> Plugins from others are marked Community. They are not made or checked by Awoovie, and people use them at
> their own risk. There is no sandbox: a plugin can do everything Awoovie can on the PC of the person who
> installs it. Say clearly what yours does, and never ask for more than it needs.

## Your first plugin

1. Press **Open Plugins Folder** at the bottom of the Plugins tab in the app.
2. Copy [example-plugin](example-plugin) into it and name the folder `guestbook`.
3. In its `plugin.json`, change `author` to your name and remove `github` until you have a repository.
4. Press **Load Plugins Again** and turn Guestbook on.
5. Open the website. Guestbook is in the row of tabs, and its message limit is under Settings on the Plugins tab.

After each change press **Load Plugins Again**, then reload the website. Problems are shown on the
Plugins tab and in Logs. Errors in your JavaScript are in the console of the browser (F12).

You can also keep it in a folder named `pre-release-plugins` next to `Awoovie.exe`, a copy of the repository has
one already. Turn on **Development Mode** in Settings under Advanced, which is there when that folder is. Your
plugin is then used from that folder instead of the one you installed from GitHub, with the same settings. Turn
Development Mode off to go back to the installed one.

## Files

| File | What it is |
| --- | --- |
| `plugin.json` | Name, version, link and settings. The only one you need. |
| `icon.svg`, `icon.png` or `icon.webp` | The icon. An SVG that uses `currentColor` takes the color of the page. |
| `plugin.py` | Runs on the PC, in the app |
| `page.html`, `page.css`, `page.js` | Added to the website |
| `app.html`, `app.css`, `app.js` | Added to the app and to the Admin page |

You can have more Python files next to `plugin.py`. Get them with `from .other import something`.

## plugin.json

```json
{
  "id": "guestbook",
  "name": "Guestbook",
  "version": "1.0.0",
  "author": "Your Name",
  "description": "A tab where everyone can leave a message.",
  "github": "https://github.com/name/guestbook",
  "app": "1.2.0",
  "tab": { "name": "Guestbook", "place": "more", "order": 100 },
  "settings": [{ "key": "most", "type": "number", "label": "How Many Messages to Keep", "default": 50 }]
}
```

| Field | |
| --- | --- |
| `id` | Needed. Small letters, numbers and single dashes, 30 at most. Never change it later. |
| `name` | Needed. 40 characters at most. |
| `version` | Needed. Numbers with dots, like `1.0.0`. An update must have a higher one. `1.0.0-pre_release` and `1.0.0-pre_release.2` come before `1.0.0`. |
| `author` | Needed when there is no `github` |
| `github` | Where updates come from. Can point to a folder: `https://github.com/name/repo/tree/main/plugins/guestbook` |
| `description` | One sentence for the Plugins tab |
| `app` | The oldest version of Awoovie it works with, like `1.2.0`. The Plugins tab shows it, and an older app doesn't run the plugin. |
| `tab` | Leave it out if you don't need a tab on the website. `place` is `main` (next to Movies) or `more`, a lower `order` comes first. |
| `needs` | Ids of plugins yours can't work without, like `["converter"]`. They are turned on with yours and stay on as long as it is. For one that isn't from Awoovie, its `id` is enough. |
| `settings` | The app makes the form for these, under Settings on the Plugins tab |

Each setting has a `key` (small letters, numbers and `_`), a `type`, a `label` and maybe a `default`:

| Type | You get |
| --- | --- |
| `text`, `password` | Text |
| `number` | A whole number |
| `check` | True or false |
| `folder` | The path of a folder, or empty |
| `choice` | One of the keys in `choices`, for example `"choices": { "new": "Newest First", "old": "Oldest First" }` |

## When someone else picks the same id

That is fine, both can be installed and turned on. Awoovie adds the GitHub name to the id
(`guestbook--alice`), or the author when there is no GitHub link (`guestbook--by-alice`). Settings, files,
updates and web addresses are kept apart by that full id.

So never write your id in code. Use `self.id` in Python and `pluginId` in JavaScript. Changing `author` or
moving to another GitHub account makes it a different plugin, which starts without the old settings.

Two plugins from the same person need different ids. CSS is shared by the whole page, so begin your class names
and element ids with something of your own.

## plugin.py

Make one class from `Plugin`. Everything is optional, and
[pluginhost.py](../src/core/pluginhost.py) has the full list.

```python
from core.plugin_api import Plugin


class Guestbook(Plugin):
    def web(self, request):
        return {"hello": request.user, "most": self.setting("most")}
```

**To use**

| | |
| --- | --- |
| `self.setting("most")` | A setting as it is now |
| `self.data` | A folder for your own files. Updates leave it alone, Remove deletes it. |
| `self.log("Text", "warning", "details")` | A line in Logs. Leave out the last two for a normal one. |
| `self.loop(run, 600, "Could not look")` | Calls `run` now and every 600 seconds, until the plugin is turned off. The text is for the log when it fails. |
| `self.wake.set()` | Lets the loop run right away |
| `self.folder`, `self.id`, `self.name` | About the plugin itself |

**To fill in**

| | |
| --- | --- |
| `setup()` | Once, when it is loaded |
| `start()`, `stop()` | When it is turned on or off. Stop everything you started. |
| `web(request)` | Answers the website, see below |
| `app(do, data)` | Answers `askPlugin` in `app.js`. Only the owner gets here. |
| `check_settings(new)` | Raise `ValueError` with a text when something is not right |
| `settings_changed()`, `rescan()` | New settings, or someone pressed Refresh. Both wake the loop if you don't fill them in. |
| `tab(user)` | Whether this person sees the tab |
| `status(user)` | Something small for `status()` in `page.js`, every few seconds. Keep it fast. |
| `badge()` | How many things wait for the owner |
| `routes()` | Folders with files to send, see below |
| `transcoder()` | For a plugin that converts videos while they play. [pluginhost.py](../src/core/pluginhost.py) says what it has to give back, and [Online Converter](../pre-release-plugins/converter) is an example. |
| `look_of(address)` | For videos your plugin links to on another server: the languages one plays in, like `{'audio': 'ko', 'subtitles': 'en'}`. `languages_for(anime, korean)` gives what the owner chose in Settings. |
| `link_subtitles(address)` | The subtitle files on this PC for such a video, as `[(path, language)]` |
| `account_removed(user)`, `account_renamed(old, new)` | Clean up or move what you keep about someone |

### Answering the website

`ask('web/plugin/' + pluginId + '/messages?new=1')` in `page.js` ends up in `web(request)`:

- `request.user` is the name of the account. Only people who are signed in get here.
- `request.path` is `messages`, and `request.query` has what comes after the `?`.
- `request.body` is what the page sent, or `None` when it only asks for something.

Return anything that fits in JSON, or `Reply(data, "image/png")` for bytes. Raise `LookupError("...")` for not
found (404), `ValueError("...")` when the visitor did something wrong (400), and `Offline("...")` when something
else is not answering (500). The visitor sees those texts, but not the text of other errors.

Requests come in at the same time, so use a `threading.Lock` around files and shared data. Never trust
what is in a request: visitors can send anything.

### Sending files

```python
def routes(self):
    return [{"at": "sounds", "folder": self.setting("folder"), "types": (".mp3", ".ogg")}]
```

The page finds them at `` `${pluginId}/sounds/file.mp3` ``. Only the types you name are sent, only to people who
are signed in, and only while the plugin is on.

### What you can use

From the app, only import from `core.plugin_api`. What is in there keeps working when the app is updated,
everything else can change at any time. [plugin_api.py](../src/core/plugin_api.py) says what each one does:

| | |
| --- | --- |
| `read_json(file, otherwise)`, `write_json(file, data)` | Your own files, for example `self.data / "messages.json"` |
| `library_items()`, `shown(item)`, `path_of(item)` | The movies and episodes |
| `run(args)`, `ffmpeg(args)`, `probe(path)` | Programs, without a window |
| `app_setting(key)`, `account_names()` | Settings of the app, and who has an account |
| `website_address()`, `share_address()`, `home_address()` | Where the website is |
| `Reply`, `Redirect`, `Pass`, `Offline` | What `web()` can give back, or raise |

Another plugin can be off or missing. Ask all of them at once with `self.host.ask("video", id, user)`, which
gives the first answer or `None`.

Only the standard library of Python, and it has to work on 3.9. The people who install your plugin run
`Awoovie.exe` and can't add packages. You can put pure Python files in your folder.

## The website

`page.js` runs in a function of its own, so your names don't clash with other plugins. It gets:

| | |
| --- | --- |
| `pluginId`, `pluginIcon` | The full id, and the icon as HTML |
| `$('name')` | An element by its id, your own `page.html` first |
| `store.get(key)`, `store.set(key, text)` | Saved in this browser, for this plugin only |
| `keepChoice('name')` | A `<select>` that stays as it was the next time and draws the tab again |

These also stay the same when the app is updated. Other names from the page can change, the full list is
in [plugin_check.py](../src/plugin_check.py).

Also from the page: `ask(address, options)`, `el(tag, properties, ...children)`, `draw()`, `toast(text)`,
`filter` (the open tab), `field()`, `stackForm()`, `heading()`, `showSheet()`, `closeSheet()`, `fillGrid()`,
`signIn()`, `watch(file)`, `hidesOthers()` (that switch is on), `withGenre(list)` (fills the list of genres from the
`genres` of each thing and returns the ones that fit). The example uses most of them. When you send something, use `method: 'POST'`
with the header `'X-Media': '1'` and a JSON body.

`addPlugin(pluginId, { ... })` connects it. All parts are optional:

| Part | |
| --- | --- |
| `controls` | Ids of elements from `page.html` that go next to the search, only in your tab |
| `extras` | Ids of elements that stay where they are, only shown in your tab |
| `always` | Ids of elements that are gone while the plugin is off |
| `draw()` | Draws your tab |
| `shows(title)` | Or: whether a title of the library belongs in your tab |
| `keepsApart` | `'korean'` keeps Korean titles out of Movies and Series, because your tab has them |
| `others()` | With `draw()`: whether your tab has something from the servers of others. Then "Hide Other Servers" is shown. |
| `entered(tab)` | Someone opened a tab, maybe yours |
| `load()`, `refresh(online)` | The page has opened, or someone pressed Refresh |
| `search()` | Someone typed in the search while your tab is open, instead of `draw()` |
| `status(found)` | What `status(user)` in Python returned |
| `connection(down)` | The PC went offline or is back |
| `menu()`, `playerMenu()` | Lines for the right-click menus: `[['Text', () => run(), true]]`, the last one says if it is shown |
| `titleMenu(title, file, which)` | The same for one title |
| `titleButtons(title)`, `buttons(file)` | Buttons in the window with details, as a list of elements |
| `about(title)` | For titles your plugin brings: a promise of `{ text, tagline, from, to, going, age, network, ratings, genres }` |
| `files(title)` | For titles that come with `closed: true` and no files: a promise that is done when their files are in |
| `notes(file)` | Texts under a file, as a list |
| `transcoders(file)`, `stream(file, name)` | For converting in the browser: `{ first: ['name'] }` or `{ after: ['name'] }`, before or after the server. `stream` then gives a promise of `{ duration, codecs, read, goodbye }`, see `LiveStream` in [player.js](../src/pages/website/player.js). |
| `notFound(text)` | A search found nothing. The text is empty when it did find something. |
| `route(hash)` | Return true when a link with this `#...` is yours |

The page only loads scripts of its own, so a `<script>` in `page.html` or from another website does not run.
Put text from people in `textContent`, never in `innerHTML`.

People can have the website on their own web hosting. Your tab is there too, but `web()` only answers while
the PC is on.

## What is playing, for browser extensions

An extension such as [PreMiD](https://docs.premid.app/) can read what is on from the page. `<html>` always has
`data-app="awoovie"`, whatever the address is. While something is open it also has `data-playing`, which is JSON:

| Name | What it is |
| --- | --- |
| `player` | The id of the `<video>` or `<audio>`. Read `currentTime`, `duration` and `paused` from that. |
| `kind` | `movie`, `episode`, `song` or `station` |
| `title` | The movie, series, song or station |
| `season`, `episode` | Numbers for an episode, `null` when unknown |
| `artist`, `album` | For a song, may be empty |
| `image` | Address of the poster, cover or station picture, or empty |

```js
const { data, el } = (() => {
  const text = document.documentElement.dataset.playing;
  const data = text ? JSON.parse(text) : null;
  return { data, el: data && document.getElementById(data.player) };
})();
```

`image` works without signing in, so Discord can show it. It opens that one picture for a week, never the video.
It comes a moment after the rest, and stays empty when your server can't be reached from the internet. The
address of your server is in it, and others may be able to see that.

The address of the page has `?awoovie` in it, unless the owner turned that off in Settings. PreMiD looks at the address only, so this is how a module finds
every server. For its `regExp`: `^https?[:][/][/][^/]+[/][^?#]*[?]awoovie`

A station has no length, its `duration` is not a normal number. A plugin with a player of its own calls
`showPlaying('id-of-the-player', { kind, title, image })` when it starts, and `showPlaying('id-of-the-player', null)`
when it closes. That needs Awoovie 1.3.0.

## The app

`app.js` gets the same as above, except `keepChoice`. It also has:

```js
// a tab. app.html needs <section id="page-guestbook" hidden>, with the id from plugin.json
addPage(pluginId, 'Guestbook', pluginIcon, () => load());

// something of your own under Settings on the Plugins tab
addPanel(pluginId, (box) => box.append(el('p', { textContent: 'Hello' })));

// ends up in app(do, data) in plugin.py
const answer = await askPlugin(pluginId, 'list', { newest: true });
```

`api(name, data)`, `say(text)` and `sure(title, text, button)` are there too. `onBadge(pluginId, run)` runs when the number of
`badge()` changes, and `addPage` shows that number by itself. Added plugins can't be changed from the
Admin page on the website, so `askPlugin` only works for them in the app on the PC.

## Sharing it

**On GitHub.** Put the folder in a repository, at the top or in a folder of its own. Set `github` to that link.
People paste the same link under Add a Plugin. For an update, raise `version` in `plugin.json` on the main
branch. There is no need for a release. People see **Update to** after Check Now.

**As a zip.** Zip the folder. People press Choose Zip File, or paste a link to the zip that starts with `https://`.
There can be other files around it, but only one plugin. To update it, they turn the plugin off and add the
newer zip, and the settings stay. With `github` in `plugin.json` it also finds updates there.

Good to know:

- A new plugin is always off, and the app warns before it is turned on.
- When an update from GitHub does not start, the old version is put back.
- Updates come from the link the plugin was added with, also when `github` says something else.
  A fork therefore gets its updates from the fork.
- Turning off a plugin stops it, but its code only leaves the memory when Awoovie restarts.

Before you share it, try it: turn it off and on, use an account that is not the owner, use a small screen, and
install it once from the link or the zip.

## Plugins that come with Awoovie

They are in [src/plugins](../src/plugins) and are good examples. Requests is a small one with all parts, Movies is
the smallest possible. To change one, open a pull request as [Contributing](../CONTRIBUTING.md) says.

New ones start in [pre-release-plugins](../pre-release-plugins), where people can try them before they are part
of the stable version.
