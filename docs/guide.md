# Awoovie Guide

How each part works, and the settings worth knowing. To install it, see the [README](../README.md).

## Folders

| Name | What is in it |
| --- | --- |
| `Awoovie.exe` | The app, made by `build.bat` |
| `data` | Settings, posters, accounts and keys. Never share it. |
| `Media` | Converted videos |
| `server` | Caddy, cloudflared and the tunnel config. Never share it. |
| `plugins` | Plugins you added, and updated ones |
| `src` | The code |

## The app

Closing the window with the X quits the app, and with it the website and any conversions. To
keep them running without the window, press "Hide to Tray". Open it again with `Awoovie.exe`, or
with the icon next to the clock. Right-click that icon to open the website, start or stop the
server, or quit. Windows may put new icons behind the small arrow there, drag it out to always see it.
There is only one window. When Awoovie is running already, opening it again brings that one to the front.

To start with Windows and stay hidden there, turn on "Start with Windows" in Settings or in
that menu. "Quit App" does the same as the X, but asks first. Without Microsoft Edge the app opens
in a normal browser tab, and closing that tab does not quit it.

While the app starts, and after "Quit App", the window shows what it is doing and how far it is. With the X
the window is gone at once, and the rest stops in the background.

Posters are found without any setup. For the best results, get a free API key at
themoviedb.org (account settings > API) and paste it into Settings.

The version you are running is at the bottom of Settings. Include it when you report a bug.

## Plugins

The Plugins tab has a switch for each part of the website. When you turn one off, its tab, buttons and links
stop working for everyone, and its settings stay for the next time. Settings next to the switch has what you
can change about it. On the Admin page you can do this too, except for folders and plugins you added.

- Without VRChat Playback, links for VRChat stop. Without IPTV, the lists for TV apps stop. Links to converted
  videos work while one of the two is on. Links your own web hosting made to a Jellyfin can go on for up to 7 days.
- Without Online Converter there is no Convert button on the website. The same plugin has a setting to stop
  converting originals while they play. Convert Files in the app always works.
- Some plugins need another one, their card says which. Turning one on asks first and turns on what it needs too.
  That one stays on until nothing needs it anymore, its switch says what does.
- Without Invites nobody can make an account with a code. Accounts that are there stay.

To add a plugin, paste the link of its GitHub repository or a link to a zip file under Add a Plugin, or press
Choose Zip File. It stays off until you turn it on. The app looks for newer versions on GitHub once a day,
unless you turn off "Check for Updates Automatically" there, and "Check Now" always looks. For a
plugin from a zip without a GitHub link, turn it off and add the newer zip. Its settings stay.
Each plugin is marked Stable, Pre-Release (for trying early) or Community (made by others).
Two plugins from different people can have the same name, look at who made them on the card.

Under Pre-Release Plugins, "Show Plugins" lists new plugins for Awoovie that you can try early. "Install" adds
one, and you turn it on in the list like any other. They are not confirmed to work with the stable version, and
may become part of it in the future. When one does, it keeps its settings.

When there is a pre-release version of a plugin that comes with Awoovie, its settings have "Use Pre-Release
Version". Its card shows the number when that version is newer and works with your Awoovie. The app sees that when
it looks for plugin updates. You get the version that is still being tested, with
the same warning. When you turn it off, the plugin goes back to its stable version and keeps its settings.
Pre-release versions have a number like 1.0.0-pre_release.

**Community plugins are not made or checked by Awoovie. You use them at your own risk.** A plugin can do
everything Awoovie can on this PC, and it sees what your visitors do. Only use plugins from people you trust,
and restart Awoovie after you remove one that you don't trust anymore.

To make your own, see [Making a Plugin](plugins.md).

## Updates

The app looks for updates once a day, and a number next to Settings says how many there are. Nothing
is installed until you press "Update" or "Update All" at the top of Settings, unless you turn on "Install Updates
Automatically" there. It updates Awoovie, Caddy,
Cloudflare Tunnel and FFmpeg from their GitHub releases. Updates can only be installed on the PC, not
from the admin page on the website.

- Your settings, accounts and videos stay.
- The website is offline for a moment, except when only FFmpeg is updated. Updating Awoovie also stops
  conversions that are running.
- Each download is checked before it is used. If a new version doesn't start, the old one stays.
- FFmpeg has a new build every day, so it is only offered when yours is over a month old.
- If you chose your own copy of a program in Settings, it is left alone. The new one goes into the
  `server` folder and is used from then on.

It also checks when you open Settings, at most once an hour. Turn off "Check for Updates Automatically"
there to only check when you press "Check Now". Plugins have their own switch on the Plugins page.

"Install Updates Automatically" is off until you turn it on, and there is one for plugins on the Plugins page.
Updates are then installed when nobody watches or listens and no conversion is running. If one doesn't work, it is
tried again a day later and the logs say why. Community plugins always wait until you press "Update", because
Awoovie doesn't check them.

GitHub answers a limited number of times an hour. When that runs out, the app says when you can try again.
Plugins don't count for that limit, so you can have many of them.

Turn on "Get Pre-Release Versions of Awoovie" there to try new versions early. They can have more bugs.
When you turn it off, you keep the version you have until a newer finished one is out.

## Links and privacy

- Links to converted videos play without signing in, because VRChat players can't sign in.
  Each one has its own key, so nobody can guess it from the name of a film. Anyone you give
  the link to can open that one video. Renaming a file ends its link.
- Links copied before this version had no key. If you need them, turn on "Old VRChat Links
  Without a Key Still Work" in the settings of VRChat Playback on the Plugins tab.
- Links to originals and Jellyfin videos run out after 7 days, and stop when the account
  that made them changes its password.
- Links don't show which account made them.
- Everyone can pick their own password with Change Password in the account menu.
- The Logs tab shows the admin who watches, listens to and reads what from your own library.
  Videos and music from a Jellyfin are only shown as "a Jellyfin video" or "music from a Jellyfin".
- People don't see the address of a shared Jellyfin while looking around. When their player
  connects straight to it, which its owner can turn off, they can find the address out.

## Subtitles

Converting writes .srt files next to each video (from the file itself, or from
subtitle files beside the original). The web page has a copy button for each;
paste the link into the video player's subtitle field, if it has one.
VRChat may need "Allow Untrusted URLs" turned on.
Settings has the languages that videos start with:

- "Preferred Audio" is for everything. Empty means the first one in the file.
- "Preferred Audio for Anime" is Japanese, and "Preferred Audio for Korean Movies and Series" is Korean, when the
  file has it. The app looks up which titles are Korean, so new ones can take a few minutes.
- "Preferred Subtitles" is for everything too, and is English. Empty means the language of the visitor's browser,
  and English for anime and Korean titles. Someone who picked other subtitles in the player keeps those.

Videos from other servers follow these settings too. Players that can't show subtitles by themselves, like the ones in
VRChat, get them in the picture. For that, and for audio that is not the first in the file, the video has to be
converted while it plays, by whoever the owner of that server chose.

The window with the details of a movie or series shows both. Videos that are already converted keep the audio
they have. To change it, delete them and convert them again.

When an original is converted while it plays and the audio is in another language than the preferred subtitles,
those are drawn into the picture. The first time that can take a few minutes for a big file, because all of it
has to be read once. The video starts without them then, and they appear as soon as they are ready.

Picture subtitles (Blu-ray PGS / DVD) cannot become .srt. Use "Burn Subtitles into Picture".
For files you converted earlier, select them and press Convert: the video is
kept and only the subtitles are added.

## Home network

The website normally opens only through the tunnel or on this PC. Turn on
"Allow Devices on Your Home Network" in Settings to open it straight from a TV or
phone at home. The address is shown there. Windows may ask to allow Caddy.

Auto convert is off by default. Make sure a download has finished
before it is converted (keeping unfinished downloads in another folder is safest).

## File names

New conversions are named after what is really in them, for example
Some_Film_2020_1080p_H264_AAC.mp4. For older files use Converted Files >
"Fix File Names". Links copied before renaming stop working.

## Faster converting

Videos that need re-encoding use an NVIDIA, Intel or AMD graphics card if one
works (the Logs tab says which). Turn it off or change how many files are converted
at the same time in Settings.

## Smooth playback and skipping

The bitrate limit in Settings (15 Mbps) keeps files light enough to stream.
Lower it if your upload speed is slow. Files above it are re-encoded.

## Downloads

Files your download client has not finished are shown as "Downloading" and
cannot be played or converted from the web page until they are complete. The
percentage is an estimate from how much of the file is filled in.
The app looks every 15 seconds, and a finished file is usually ready within half a minute, also while your
client is still seeding it.

## Converting from the web page

Files that are not converted yet are shown too, with a Convert button. Friends
only get the button if you tick "Can Convert" on the Accounts tab. To hide
unconverted files, turn off "Show Unconverted Files" in Settings.

## Web page

The All tab also has what is shared from Jellyfins. Right-click (or hold a finger on) a title, a song, the
player or an empty spot for a menu with what you can do there. Hold Shift while
right-clicking to get the browser's own menu. Refresh looks for new files, music and
Jellyfin titles, and for this PC when it was off.

## Checkmarks on posters

Green: converted. Purple: the original plays in VRChat without converting it first,
because that happens while it plays. Many titles have both. Hover over one to see how
many episodes it counts. Purple goes away if the original file is deleted.

## Media folder

Converted videos are sorted into Movies and Series, their subtitles into Captions.
Older files are moved there when the app starts. Links only have the file name in
them, so links you copied earlier keep working.

## Anime tab

Anime is kept out of Movies and Series. The app finds out by itself, with TMDB (if
you added a key), TVmaze and AniList. Everything inside a folder with "anime" in its
name counts as anime too. To correct one, click it on the Posters tab in the app.
On another server it goes by the Anime genre or tag, or a library with anime in its name.

## Korean tab

The Korean plugin keeps Korean movies and series out of Movies and Series, in a tab of their own. It is a
pre-release plugin, turn it on and off on the Plugins page. The app looks up which language a title was made in with
TMDB (if you added a key), TVmaze and Wikipedia. Everything inside a folder called "Korean", "Korean Movies",
"Korean Series" or "K-Drama" counts as Korean too. Anime stays in its own tab. On another server it goes by the
language or the country that the server knows.

## External tab

Free films from Blender Studio, the Internet Archive, Wikimedia Commons, the
Wellcome Collection and NASA. They stream from those sites, not from this PC.
Turn it off with External on the Plugins tab.

### Big libraries

A new server is added right away and its library loads in the background, so you can close the window. When it has
more than 8,000 movies and episodes, Awoovie only reads its titles. The episodes of a series load when someone opens
it. New titles show up within about an hour, and the hosted website gets the list once a day. A library this big is
left out of IPTV apps, because those ask for everything at once.

### Where posters come from

Posters and covers load straight from the other server, not through your PC, when its address starts with https and
its owner lets it convert videos or turned on Works While the Host Is Offline. People it is shared with can then see its
address. Otherwise they come through your PC, which does not save them.

## Other people's servers and genres in the tabs

When someone shares a server with you, its movies, series and anime are in those tabs too. "Hide Other Servers"
next to the search leaves them out on every tab, and the browser remembers it. The switch is only there when a tab
has something from another server.

The genre list next to it shows what is in the open tab, and a title shows its years, age rating, ratings and
description when you open it. For your own movies and series these come from TMDB if you added a key, otherwise from
TVmaze for series and Wikipedia for movies. They are looked up in the background, so a large library takes a while.
Ratings from Wikipedia can be some years old. For titles on other servers they come from those servers, with the
pre-release version of Other Servers. Music and Books have the list and the switch in their pre-release version, from the tags in the files.

## Music

Choose a folder in the settings of Music on the Plugins tab to get a Music tab with albums, artists and songs,
and a player that keeps playing while you look around. It plays MP3, M4A, AAC, FLAC,
OGG, Opus and WAV without converting. Titles come from the tags in the files, covers
from the tags or a cover.jpg in the folder. Without tags the folders are used, like
Artist\Album\01 - Song.mp3.
Music from Jellyfins that are shared with an account is in the same tab, also while
this PC is off if the owner allows that. Files a browser can't play become MP3 there.
Spotify downloads can't be used, they are locked to the Spotify app.

## Books

Choose a folder in the settings of Books on the Plugins tab to get a Books tab. Books open on the web page, with
your place, text size and colors remembered on that device: EPUB, MOBI, AZW3, FB2,
PDF, TXT, and comics as CBZ or CBR. DJVU files and books locked to a store can only be
downloaded. CBR needs Windows 10 (2018) or newer. Titles, authors and covers come from
the files, or from the metadata.opf and cover.jpg that Calibre makes. Several formats
of the same book are one card. PDF files are shown with PDF.js by Mozilla.

## Invite codes

Friends can make their own account with a code, using Create Account on the sign-in
page. They only choose a username and a password. Each code works once. Make one with
New Invite Code on the Accounts tab, or let people ask for one with Invite a Friend in the
account menu of the web page: the Accounts tab then shows a number, and the code appears on
their page when you press Give a Code. It also works on your own web hosting while this
PC is off, with codes made before that.

## Continue Watching

The All tab starts with what you were watching, or the next episode when one is
finished. The place is kept per account, so another device goes on from there. Right
click a title to take it off the row.

## Watch Together

Press the people button in the player and start a watch party. The invite link is copied
and people with an account here also see a Join button on the front page. Only whoever started it can play, pause,
skip and change the episode, make it private, or send it to VRChat and choose its audio and subtitles there. That
works on every device with their account. When they leave, the video goes on, and they can come back to control it.
After a skip it waits up to 12 seconds for people who are still loading. Films from the External tab can't be
watched together.

A party of your own that goes on elsewhere, like in VRChat, has an Invite button on your front page that copies
its link. Turn on "Private Watch Party" in the same window before you start one, or under "VRChat Watch Party" on
the page of a movie or series. Then only you see it on the front page, and others can only join with the invite
link. Make Private and Make Public on the front page change it while it runs.

## When the app starts again

Running build.bat, installing an update or pressing Load Plugins Again does not stop what people watch. The web
server and the tunnel keep running and let everyone wait until the app is back, and players go on with what they
loaded, about 30 seconds. When it takes longer the video waits and then goes on by itself. Watch parties go on
too, if the app is back within 10 minutes. An
update of Caddy or cloudflared only starts that one again, for a moment. Quitting the app or stopping the server yourself still stops the videos.

## Requests

The plus button on the web page asks for a movie or series. Approve or decline it on
the Requests tab. It is marked as here by itself when the title is in your library.

## Autoplay

When an episode ends, the next one starts after a few seconds, also when it isn't converted yet. Press Cancel
to stop it once, or turn off "Autoplay Next Episode" in the playback settings of the player. That is kept on
each device. In a watch party the next one starts right away for everyone.

For VRChat, open a series and turn on "Autoplay Next Episode in VRChat". "Copy VRChat Link" on any of its
episodes then gives one link that plays that episode and up to 11 after it, as one long video. The switch is
kept for each series on each device, and links copied before stay as they were. These links need an AVPro
player and work for 7 days. This PC converts all of the episodes while they play, also the ones that are
converted already, so "Convert Originals While They Play" has to be on in the settings of Online Converter.
New episodes are only in it when the link is loaded again.

## Skip Intro

The app listens to the first 10 minutes of each episode while nothing else is running,
and looks for the part that episodes of a season have in common. It needs at least two
episodes. Intros marked as chapters in the file, or in a Jellyfin, are used as they
are. Turn it off in the settings of Series on the Plugins tab.

## Admin page

Your main account has Admin in the account menu of the web page. It has the queue, files,
posters, accounts, log and everyday settings. Folders, programs and quitting
stay in the app on this PC.
On your own web hosting the page also works while this PC is off. You can add, change
and remove accounts, change settings, delete converted files and correct posters and
anime. Accounts and passwords work there right away, and the app makes the same
changes when it is back.

## IPTV

IPTV in the account menu of the web page and the IPTV tab in the app show a playlist link
and an Xtream Codes login for TV apps. Each account has its own. Changing the
account's password or removing the account stops them. Jellyfins the account may
watch are included in their own groups, unless their owner turned that off.
With your own web hosting, use the details from the hosted website: that list also
loads while this PC is off. It only has what can be played at that moment: your own
files while this PC is on, and the Jellyfins that answer. TV apps keep the old list
until they refresh it. Jellyfins that need the host are only in this PC's list.

## Jellyfin

The pre-release version of this plugin is called Other Servers and also takes a Silo, see below.
Everyone with an account can add their own Jellyfin on the Jellyfin tab of the web
page (My Jellyfin). They choose who can watch it: only them, everyone here, or
people they name. Their address must work from outside their home. The videos go
through this PC, so they use its internet connection. Turn it off with
Jellyfin on the Plugins tab. Its settings there show which ones are connected and
online.

## Which Jellyfin account to add

Not an administrator. Make a user only for this website, allow remote connections,
playback and transcoding, and give it only the libraries you want to share. The Add
a Jellyfin window lists what to turn on and off. Downloads can stay off, this app
only uses playback.

## Who converts Jellyfin videos

In My Jellyfin each owner picks who converts files that need it, on the web page
and in VRChat links: this PC, their Jellyfin, or both with one tried first. The
other one takes over when the first is offline or busy. Links to videos a Jellyfin
converts contain the key of the account they added, so it must be a normal
account, not an administrator.
With your own web hosting a Jellyfin also works while this PC is off, on the web
page and in VRChat links. Players then connect straight to it. That is on for new
ones, and each owner can turn it off. If only this PC converts, just the MP4 files
that need no converting play without it.
Open pages notice new, changed and removed Jellyfins within about 15 seconds, and
playback stops for people who may no longer watch.
Jellyfins can also be added, changed and removed on the hosted website while this PC
is off. Changing one needs signing in to it again. The app takes that over when it is
back.

## Other Servers

Choose "Use Pre-Release Version" in the settings of Jellyfin on the Plugins tab to get it. The servers people
added stay, and the tab is called Other Servers. In its settings you choose which kinds can be used: Jellyfin,
Silo or both. A kind that is off is hidden, its servers are kept.

To add a Silo, open My Servers on the web page and type any of its addresses: the one of its website, a CDN one
or the one for Jellyfin apps. Awoovie talks to the last one. When you type another, it signs in there for a
moment to find out which one that is, so videos always come from the address for Jellyfin apps. The owner of the
Silo has to have that part turned on. If the account has several profiles, type the username as
account#Profile. A Silo can convert, plays in VRChat and has no music or books here. With your own web hosting it can also be
added and watched while this PC is off. Its address then has to work from outside. The hosting keeps the key of
the account for that, and every player gets an address for only one video, which works for a day.

Of a big library the hosting only knows the titles people opened. The first link to a video that was opened just
now goes to this PC, so it needs this PC to stay on. Copy the link again after a minute for one that also works
without it.

Books from a Jellyfin are in the Books tab when you also use the pre-release version of Books. This PC keeps a copy
of the ones people read, up to 3 GB. Books don't work while this PC is off.

Each owner can set the most streams at the same time from their server, and the most conversions by it:

- What this PC converts is one stream, no matter how many watch it together in VRChat.
- When players connect straight to the server, everyone in the VRChat world counts. This PC does not hear when
  such a player stops, so it counts until the video would be over or that person starts another one.
- When the server has no conversions left, this PC converts if the owner allows both.
- Only videos count, not music. Watching on the server itself or in other apps doesn't count either.

## Website on your own web hosting

The pages and the sign-in move there, videos still come from this PC. People can
sign in while this PC is off. For that the hosting gets a copy of the accounts
with scrambled passwords. You need your own domain for the tunnel, and PHP 7.3 or
newer on the hosting.

1. In cPanel > Domains, add a new address on the same domain as this server, for
   example watch.example.com when the server is media.example.com.
2. In your DNS (Cloudflare), add an A record for it with the server IP from cPanel,
   set to DNS only.
3. In cPanel > FTP Accounts, make an account that opens in that address's folder.
4. In Settings > Website Hosting choose This PC and My Own Web Hosting, fill in both
   addresses and the FTP details, and save. The pages are uploaded now and after every
   change. Without FTP, use Save as Zip and upload the zip in cPanel. Do that again
   after every update and account change, and keep the zip private. Did you upload the zip of
   version 1.1.0 or older before? Then delete the old files first, except the folder `private`.

When this PC or the server is off, the website says "Host Server is Offline" where
your own files are needed. The External and Jellyfin (or Other Servers) tabs keep working.
The tabs of all plugins that are on stay there, with an icon in the ones that have nothing to show.
The app shows both under Local Web Server and Online Web Server.
You can turn on both before the hosting details are ready. This PC then works on
its own and the app shows the online one as Not Connected.
With both on, the two addresses work at the same time and show the same library.
With Only My Own Web Hosting, this PC's address sends visitors to the hosted one.

## Converting ahead and cleaning up

While someone watches an episode, the next two are converted. Converted files
nobody has opened for 3 days are deleted, but only if the original still exists.
The first number is in the settings of Series on the Plugins tab, the second in Settings.
0 turns them off.

## Playing the original

"Play Original" on the web page streams the unconverted file (sign-in needed).
If the browser cannot play the format, this PC converts it while it plays. That
needs a fairly fast PC. The settings of Online Converter on the Plugins tab have the
limit for how many at the same time.
The pre-release version of Online Converter can also let the browser of the viewer do it, before or after this
PC. The picture stays as it is and the browser makes new sound from AC3, DTS or TrueHD, so it hardly costs either
of them anything. It downloads the original, which is bigger than what this PC sends. What a browser can't do,
like an AVI file, H265 it doesn't know or subtitles in the picture, goes to this PC. That also does VRChat, TV
apps and iPhones, their players can't convert by themselves.
"Copy VRChat Link" on a file that is not converted gives the same thing as a link
for VRChat (AVPro players only) and TV apps, so nobody has to convert it first. It
works for 7 days without signing in. On a converted file the link plays everywhere.
"Copy Original Link" gives a link for players like VLC (Media > Open Network
Stream). It works for 7 days without signing in, or until the password of the
account that copied it changes.
"Play" on the Convert Files tab opens it in your normal video player.

## Log

The Logs tab has a Simple and a Detailed view. Watching, listening and reading have
their own types. Routine website uploads are only in the Detailed view. Click a colored
event type to hide or show it. The app and the Admin page each remember what you picked. On the web page
a pause is not a stop. VRChat and TV apps do not tell, so there a minute without
any request ends the conversion. A stop shows up in Logs a little later, up to two
and a half minutes, so someone who comes right back is not listed again. Players that
load minutes ahead, like those on iPhones, count as watching until they have shown it all.

## What Is Playing, in Other Programs

The website tells your browser the title of the movie, episode, song or station. Windows and
phones show it with their media controls, and programs that read those, like
MagicChatbox for VRChat, can show it too. It works for what plays in a browser on that PC.

The address of the website has `?awoovie` in it, so the PreMiD browser extension can find it and show on
Discord what you play. If you don't use that, turn off "Let PreMiD Find the Website" under Web Page in
Settings. The address is then plain again after people reload the page.

## Web page sign-in

Uses the username and password from Settings. Changing your password signs
you out on every device. Give friends their own login on the Accounts tab. Five wrong
attempts block that visitor for 15 minutes.
