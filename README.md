# Awoovie

A media server for your own movies, series, anime, music and books, made for watching with
friends. It runs on your Windows PC, gives everyone their own account on a website, and its
links play in VRChat. Movie night, with an awoo.

![The website with Continue Watching and a watch party](docs/website.png)

## What it does

**Watching**
- Plays in the browser, on phones and in TV apps (IPTV), with subtitles
- Converts files ahead of time or while they play, with an NVIDIA, Intel or AMD card if there is one
- Direct links for VRChat video players, no sign-in needed there
- Continue Watching on every device, and a Skip Intro button for series
- Watch Together: playing, pausing and skipping stays in sync for everyone

**Library**
- Finds posters, titles and episodes from the file names
- Separate places for anime, music and books (EPUB, MOBI, AZW3, FB2, PDF, CBZ, CBR, TXT)
- Everyone can add their own Jellyfin and choose who may watch it

**People**
- An account for each friend, invite codes that work once, and requests for new titles
- An admin page on the website for when you are not at the PC
- Optional: the website on your own web hosting, so it stays up while the PC is off

<img src="docs/phone.png" alt="The website on a phone" width="260">

**Plugins**
- Every part is a plugin that you can turn off: Movies, Series, Anime, Music, Books, Jellyfin, External,
  VRChat Playback, IPTV, Watch Together, Online Converter, Requests and Invites
- Add plugins that other people made, from a GitHub repository or a zip file

## Install

You need Windows 10 or 11, and [Python 3.9 or newer](https://www.python.org/downloads/) for building it.

1. Download this repository (**Code > Download ZIP**) and unzip it into a folder of its own.
2. Run `build.bat`. It makes `Awoovie.exe`.
3. Start `Awoovie.exe` and follow the setup. It downloads Caddy and FFmpeg, and Cloudflare Tunnel
   if you want the website to open from outside your home.

To update, open Settings in the app and press **Update All**. If you change the code yourself, run
`build.bat` again instead. Your settings and accounts are in `data` and stay.

To give the app to a friend, send `Awoovie-Setup.exe`, which `build.bat` makes too. It installs Awoovie for
their account, without admin rights, and Windows can uninstall it like any other app. If they already have
Awoovie in a folder, they can choose that folder to keep their settings. `Awoovie.exe` alone also still works,
in a folder of its own. Windows may show a blue warning because the app is not signed: **More info > Run anyway**.

The [guide](docs/guide.md) explains every part, including your own web hosting and which Jellyfin
permissions to pick.

## Plugins

The Plugins tab in the app has a switch and the settings for each one. To add another, paste the link of its
GitHub repository or a zip file under Add a Plugin, or choose a zip file on your PC.

**Community plugins are not made or checked by Awoovie. You use them at your own risk.** A plugin can do
everything Awoovie can on your PC, so only use ones from people you trust.

Want to make one? [Making a Plugin](docs/plugins.md) explains it, with an [example](docs/example-plugin)
to start from.

## Keep private

`data` and `server` hold passwords, keys and tunnel settings. The included `.gitignore` leaves them
out. Don't upload them, and don't send them to anyone.

Found a security problem? Please report it privately, the [security policy](SECURITY.md) says how.

## Working on the code

Want to help? Start with [Contributing](CONTRIBUTING.md).

The app is Python with nothing but the standard library, the pages are plain HTML, CSS and
JavaScript, and the hosted website is PHP 7.3 or newer.

```
python src/app.py               start the app
python src/app.py --no-window   only the server
```

It also starts on Linux, with Caddy, FFmpeg and optionally cloudflared installed and their paths
filled in under Settings. The tray icon and starting with the system are for Windows only.

| Where | What |
| --- | --- |
| `src/app.py` | Starts everything, the window of the app |
| `src/build.py`, `src/installer.iss` | Make `Awoovie.exe` and its installer |
| `src/core` | Settings, updates, the tray icon, and what loads and installs plugins |
| `src/video` | Finding, converting and streaming files, posters and intros |
| `src/website` | Sign-in, what the website asks for, the web server, your own hosting |
| `src/plugins` | The plugins that come with the app, a folder for each |
| `src/pages/app` | The window of the app and the Admin page |
| `src/pages/website`, `src/pages/login` | The website and its sign-in page |
| `src/pages/shared`, `src/pages/public` | Used by both, and files that are sent as they are |
| `src/pages/hosting` | The PHP for your own web hosting |

The version number is `VERSION` in `src/version.py`. Change it before building a new release. The updater
in the app needs a release with the tag `v` and that number, and the file `Awoovie.exe`. Add `Awoovie-Setup.exe` too, for new people. For a version like
`1.2.0-beta.1`, tick "Set as a pre-release" on GitHub, so only people who turned those on get it.

PyInstaller, which makes the exe, is the only package it needs. Its version is in `requirements.txt`, and
Dependabot opens a pull request when there is a newer one.

Python is formatted with `black -l 110`, the pages with
`prettier --print-width 110 --single-quote`.

## Made with

[Caddy](https://caddyserver.com), [FFmpeg](https://ffmpeg.org) and
[cloudflared](https://github.com/cloudflare/cloudflared) are downloaded during setup and have their
own licenses. [PDF.js](https://mozilla.github.io/pdf.js/) by Mozilla is included under the Apache
License 2.0, see [pdf-license.txt](src/pages/public/pdf-license.txt).

Posters and descriptions come from TMDB, TVmaze, Wikipedia, Wikidata and iTunes. This product uses the TMDB API but is not
endorsed or certified by TMDB. Awoovie is not connected to VRChat, Jellyfin, Silo or Cloudflare.

## License

[MIT](LICENSE). It is given as is, without any warranty, and you use it at your own risk. Only share
media you have the rights to.
