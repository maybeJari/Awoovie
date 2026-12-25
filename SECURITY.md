# Security Policy

## Supported versions

Only the [latest release](https://github.com/maybeJari/Awoovie/releases/latest) gets security fixes.
Your version is at the bottom of Settings.

## Reporting a problem

Please don't open a public issue, or post it on Discord. Use
[Report a vulnerability](https://github.com/maybeJari/Awoovie/security/advisories/new) instead, only
the maintainer can see it.

Include:

- The version of Awoovie, and whether the website runs on the PC, on web hosting or both
- What someone could do with it
- The steps to make it happen

Leave out real passwords, keys, video links and the address of your server. Only test on a server that
is yours, or whose owner said yes.

This is a hobby project, so an answer can take a few days. Once it is fixed, the problem is described in
the release notes, with your name if you want.

## Good to report

- Signing in, or using an account, without its password
- Seeing files, accounts, logs or a private Jellyfin without permission
- Making the server run a program, or read or change files it shouldn't
- Scripts from file names, titles or requests running in someone's browser
- Guessing the key in a video link

## Works as intended

- A video link plays for anyone who has it, because VRChat players can't sign in. See
  [Links and privacy](docs/guide.md#links-and-privacy).
- A player that connects straight to a shared Jellyfin can find out its address. Its owner can turn
  that off.
- Someone who can use the PC, or read the `data` and `server` folders, can control the server.

Report problems in Jellyfin, Caddy, FFmpeg, cloudflared or PDF.js to those projects, unless Awoovie uses
them in an unsafe way.
