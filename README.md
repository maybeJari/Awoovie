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

## Install

You need Windows 10 or 11, and [Python 3.9 or newer](https://www.python.org/downloads/) for building it.

1. Download this repository (**Code > Download ZIP**) and unzip it into a folder of its own.
2. Run `build.bat`. It makes `Awoovie.exe`.
3. Start `Awoovie.exe` and follow the setup. It downloads Caddy and FFmpeg, and Cloudflare Tunnel
   if you want the website to open from outside your home.

To update, open Settings in the app and press **Update All**. If you change the code yourself, run
`build.bat` again instead. Your settings and accounts are in `data` and stay.

To give the app to a friend, send only `Awoovie.exe`. They put it in a folder of its own and start it.
Windows may show a blue warning because the app is not signed: **More info > Run anyway**.

The [guide](docs/guide.md) explains every part, including your own web hosting and which Jellyfin
permissions to pick.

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
| `src/login.py`, `src/web.py` | What the website asks for |
| `src/library.py`, `src/converter.py`, `src/streams.py` | Finding, converting and streaming files |
| `src/jellyfin.py`, `src/hosting.py` | Shared Jellyfins, the website on your own hosting |
| `src/pages` | The pages, with the PHP in `hosting` |

The version number is `VERSION` in `src/settings.py`. Change it before building a new release. The updater
in the app needs a release with the tag `v` and that number, and the file `Awoovie.exe`.

PyInstaller, which makes the exe, is the only package it needs. Its version is in `requirements.txt`, and
Dependabot opens a pull request when there is a newer one.

Python is formatted with `black -l 110`, the pages with
`prettier --print-width 110 --single-quote`.

## Made with

[Caddy](https://caddyserver.com), [FFmpeg](https://ffmpeg.org) and
[cloudflared](https://github.com/cloudflare/cloudflared) are downloaded during setup and have their
own licenses. [PDF.js](https://mozilla.github.io/pdf.js/) by Mozilla is included under the Apache
License 2.0, see [pdf-license.txt](src/pages/pdf-license.txt).

Posters come from TMDB, TVmaze, Wikipedia and iTunes. This product uses the TMDB API but is not
endorsed or certified by TMDB. Awoovie is not connected to VRChat, Jellyfin or Cloudflare.

## License

[MIT](LICENSE). It is given as is, without any warranty, and you use it at your own risk. Only share
media you have the rights to.
