import calendar
import hashlib
import html
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse

from core.plugin_api import (
    DATA,
    Busy,
    Offline,
    Pass,
    Plugin,
    Reply,
    codec_name,
    converts_live,
    file_id,
    has_hosting,
    hosted_link,
    hosting_sign,
    is_intro,
    lang_code,
    languages_for,
    plays_directly,
    read_json,
    resolution,
    server_address,
    upload_soon,
    visitor,
    write_json,
)

from .big import BIG, FOLDER, FULL, MOST_TITLES, NEWEST, BigLibrary, is_korean, title_row
from .room import GRACE, PAGE as PAGE_STAYS, Counted, Room

REFRESH = 15 * 60
NOT_ANSWERING = "This server is not answering"
PROFILE_NEEDED = (
    "The password is right, but this account needs a profile. Type the username as account#Profile."
)
# what can be added, each has a switch in the settings. A Silo answers like a Jellyfin, with a few differences
KINDS = {"jellyfin": "Jellyfin", "silo": "Silo"}
PAGE, MOST = 500, 100_000  # items asked for at once, and from one jellyfin
TITLES = 1000  # without the details of their files a server gives more at once
ON_HOSTING = 1000  # videos of a big library that the hosted website gets
CLIENT = 'MediaBrowser Client="Awoovie", Device="Awoovie", Version="1.0"'


class NotOutside(ValueError):
    pass


class WrongLogin(ValueError):
    pass


def clean_address(text):
    text = text.strip().rstrip("/")
    if not re.match(r"https?://", text, re.I):
        text = "https://" + text
    parts = urllib.parse.urlsplit(text)
    if not parts.hostname or parts.username:
        raise ValueError("That does not look like the address of a server")
    # people often copy the address of the page they are on
    path = re.sub(r"/web(/.*)?$", "", parts.path).rstrip("/")
    return f"{parts.scheme.lower()}://{parts.netloc}{path}"


def reach(name, port, home):
    # friends may not reach into the home network through this server, or find out what is there
    if home:
        return socket.create_connection((name, port), 15)
    found = [f[4][0] for f in socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)]
    outside = [ip for ip in found if ipaddress.ip_address(ip.split("%")[0]).is_global]
    if not outside:
        raise NotOutside("Use an address that works from outside, not a home network address")
    for ip in outside:
        try:
            return socket.create_connection((ip, port), 15)
        except OSError as error:
            problem = error
    raise problem


def connect(address, home):
    parts = urllib.parse.urlsplit(address)
    secure = parts.scheme == "https"
    try:
        port = parts.port or (443 if secure else 80)
        sock = reach(parts.hostname, port, home)
    except NotOutside:
        raise
    except (OSError, ValueError):
        raise Offline(NOT_ANSWERING) from None
    try:
        if secure:
            context = ssl.create_default_context()
            context.minimum_version = ssl.TLSVersion.TLSv1_2  # python 3.9 also takes older ones
            sock = context.wrap_socket(sock, server_hostname=parts.hostname)
    except ssl.SSLError:
        sock.close()
        raise Offline("This server has no valid https certificate") from None
    except (OSError, ValueError):
        sock.close()
        raise
    connection = http.client.HTTPConnection(parts.hostname, port, timeout=20)
    connection.sock = sock
    return connection


def ask(address, home, path, token="", body=None, headers=None, patience=15):
    # returns the open response, the caller reads and closes it
    parts = urllib.parse.urlsplit(address)
    connection = connect(address, home)
    connection.sock.settimeout(patience)
    login = CLIENT + f', DeviceId="{file_id(address)}"' + (f', Token="{token}"' if token else "")
    headers = {"Host": parts.netloc, "Authorization": login, "Connection": "close", **(headers or {})}
    if body is not None:
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    try:
        connection.request("GET" if body is None else "POST", parts.path + path, body, headers)
        return connection.getresponse()
    except (OSError, http.client.HTTPException):
        connection.close()
        raise Offline(NOT_ANSWERING) from None


def ask_json(*args, **kw):
    with ask(*args, **kw) as response:
        if response.status == 401:
            raise WrongLogin("Wrong username or password")
        if response.status == 403:
            raise ValueError("This server refused the account. Sign in there once to see why.")
        if response.status == 429:
            raise ValueError("This server got too many tries. Wait a few minutes.")
        if response.status in (301, 302, 307, 308):
            raise ValueError("This address sends visitors to another one. Use the final address.")
        if response.status != 200:
            raise ValueError(f"No Jellyfin or Silo found at this address (it answered {response.status})")
        try:
            return json.loads(response.read(50_000_000))
        except ValueError:
            raise ValueError("No Jellyfin or Silo found at this address") from None


def look_at(address, home, name, password):
    # the address to talk to, and what the server says about itself
    try:
        return address, ask_json(address, home, "/System/Info/Public")
    except ValueError as problem:
        try:
            silo = ask_json(address, home, "/api/v1/health")
            silo["server_name"]
        except (ValueError, TypeError, KeyError, Offline):
            raise problem from None
    return jellyfin_side(address, home, silo, name, password)


def jellyfin_side(address, home, silo, name, password):
    # A Silo talks like a Jellyfin only at a second address, and tells which one to people who sign in.
    # Only the part before the # is the account, a profile and its pin come after it.
    logins = [(name.rpartition("#")[0] or name, password)]
    if "#" in password:
        logins.append((logins[0][0], password.rpartition("#")[0]))
    for account, secret in logins:
        login = {"username": account.strip(), "password": secret}
        try:
            found = ask_json(address, home, "/api/v2/auth/login", body=login)
            break
        except WrongLogin:
            if secret is logins[-1][1]:
                raise
    key = {"Authorization": "Bearer " + found["access_token"]}
    try:
        side = ask_json(address, home, "/api/v2/compat/connect-info", headers=key)["jellyfin"]
    finally:
        try:
            ask(address, home, "/api/v2/auth/logout", body={}, headers=key).close()
        except (OSError, ValueError):
            pass  # this sign-in ends by itself too
    if not side["enabled"]:
        raise ValueError("The part for Jellyfin apps is turned off on this Silo, and Awoovie needs it")
    if not side["public_url"].strip():
        raise ValueError(
            "This Silo does not say what its address for Jellyfin apps is. Ask its owner and use that one."
        )
    other = clean_address(side["public_url"])
    if address.startswith("https:") and not other.startswith("https:"):
        raise ValueError(
            f"The address of this Silo for Jellyfin apps has no https. To use it anyway, type {other}"
        )
    try:
        info = ask_json(other, home, "/System/Info/Public")
    except (ValueError, Offline) as problem:
        raise ValueError(f"This Silo sends Jellyfin apps to {other}, but: {problem}") from None
    if silo.get("server_id", info.get("Id")) != info.get("Id"):
        raise ValueError(f"This Silo sends Jellyfin apps to {other}, but that is another server")
    return other, info


def limit(value):
    # how many at the same time, empty and 0 are no limit
    text = str(value or "").strip() or "0"
    if not text.isdigit() or int(text) > 99:
        raise ValueError("A limit must be a number from 1 to 99, or empty for no limit")
    return int(text)


def silo_wants(item, convert, parts, audio=None, burn=None):
    # tells a Silo what the player can play, it answers with an address for this one time
    video = {"Type": "Video", "VideoCodec": "h264", "AudioCodec": "aac", "Protocol": "hls"}
    kinds = ("mp4", "ts") if parts == "mp4" else ("ts",)
    most = 40_000_000 if parts == "mp4" else 8_000_000  # browsers do better with a copy of the video
    direct = {"Type": "Video", "Container": "mp4,m4v,mov", "VideoCodec": "h264", "AudioCodec": "aac,mp3"}
    limits = [("VideoBitDepth", 8), ("VideoLevel", 42), ("Width", 1920)]
    return {
        "MediaSourceId": item["remote"]["media"],
        "SubtitleStreamIndex": -1 if burn is None else burn,
        "AlwaysBurnInSubtitleWhenTranscoding": burn is not None,
        **({} if audio is None else {"AudioStreamIndex": audio}),
        "MaxStreamingBitrate": most,
        "MaxAudioChannels": 2,
        "EnableDirectPlay": not convert,
        "DeviceProfile": {
            "Name": "Awoovie",
            "MaxStreamingBitrate": most,
            "DirectPlayProfiles": [] if convert else [direct],
            "TranscodingProfiles": [{**video, "Container": k, "MaxAudioChannels": "2"} for k in kinds],
            "CodecProfiles": [
                {
                    "Type": "Video",
                    "Codec": "h264",
                    "Conditions": [
                        {"Condition": "LessThanEqual", "Property": k, "Value": str(v), "IsRequired": False}
                        for k, v in limits
                    ],
                }
            ],
            "SubtitleProfiles": [{"Format": "srt", "Method": "External"}],
        },
    }


def whole_addresses(text, address):
    # the ones in a playlist of a Silo begin at the server
    def whole(found):
        return found if re.match(r"https?://", found) else f"{address}/{found.lstrip('/')}"

    lines = [
        (
            whole(line)
            if line.strip() and line[0] != "#"
            else re.sub(r'URI="([^"]+)"', lambda m: f'URI="{whole(m[1])}"', line)
        )
        for line in text.splitlines()
    ]
    return "\n".join(lines) + "\n"


def kind_of(user):
    # a Silo says that it is a Jellyfin, only its accounts are different
    return "silo" if user.get("Policy", {}).get("AuthenticationProviderId") == "silo-local" else "jellyfin"


def about_item(raw, kind):
    # what the window with details shows, from a movie or series
    text = re.sub(r"<(p|br)\b[^>]*>", " ", raw.get("Overview") or "", flags=re.I)
    series, ended = raw.get("Type") == "Series", raw.get("Status") == "Ended"
    rating, critics = raw.get("CommunityRating"), raw.get("CriticRating")
    ratings = [["IMDb" if kind == "silo" else "Rating", f"{rating:.1f}"]] if rating else []
    return {
        "text": " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split()),
        "tagline": next(iter(raw.get("Taglines") or []), ""),
        "from": str(raw.get("ProductionYear") or ""),
        "to": (raw.get("EndDate") or "")[:4] if series and ended else "",
        "going": raw.get("Status") == "Continuing",
        "age": raw.get("OfficialRating") or "",
        "network": next((s["Name"] for s in raw.get("Studios") or []), "") if series else "",
        "ratings": ratings + ([["RT", f"{critics:.0f}%"]] if critics else []),
        "genres": raw.get("Genres") or [],
    }


def added(text):
    try:
        return max(0, calendar.timegm(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError, OverflowError):
        return 0


def marked_intro(chapters):
    chapters = chapters or []
    for c, after in zip(chapters, chapters[1:]):
        start, end = ((x.get("StartPositionTicks") or 0) / 10_000_000 for x in (c, after))
        if is_intro(c.get("Name") or "") and 5 <= end - start <= 300:
            return [start, end]
    return None


def look_of(item):
    # which audio and subtitles the settings of the app choose for a video. text is for players that can't show
    # subtitles by themselves, only when what people hear is another language
    remote, wanted = item["remote"], languages_for(item["anime"], item.get("korean", False))
    sounds, texts = remote.get("sounds") or [], remote.get("texts") or []
    at = next((n for n, (_, language) in enumerate(sounds) if language == wanted["audio"]), None)
    # without that language it is what the server would play
    usual = next((s for s in sounds if s[0] == remote.get("usual")), (sounds or [[None, "und"]])[0])
    spoken = wanted["audio"] if at is not None else usual[1]
    text = None
    if wanted["subtitles"] and wanted["subtitles"] != spoken:
        fits = [t for t in texts if t[1] in (wanted["subtitles"], "und")]
        text = min(fits, key=lambda t: (t[1] == "und", not t[2], t[0]), default=None)
    return {
        "audio": sounds[at][0] if at is not None else None,
        "spoken": spoken,
        # players take the first one when they get the file as it is
        "other": bool(at),
        "text": text,
        "subtitles": wanted["subtitles"] if text else "",
    }


def with_look(item):
    # the same for the website
    look = look_of(item)
    source = {**item["source"], "other": look["other"]}
    return {**item, "spoken": look["spoken"], "drawn": look["subtitles"], "source": source}


def convert_item(server, item):
    # same shape as the files in our own library
    source = (item.get("MediaSources") or [None])[0]
    if not source or item.get("LocationType") == "Virtual":
        return None
    streams = source.get("MediaStreams") or []
    video = next((s for s in streams if s.get("Type") == "Video"), None)
    if not video:
        return None
    sounds = [s for s in streams if s.get("Type") == "Audio"]
    audio = next((s for s in sounds if s.get("Index") == source.get("DefaultAudioStreamIndex")), None)
    codec = ((audio or (sounds or [{}])[0]).get("Codec") or "").lower()
    picture, kind = (video.get("Codec") or "").lower(), (source.get("Container") or "").lower()
    ending = ".mp4" if "mp4" in kind else "." + kind.split(",")[0]
    size = resolution({"width": video.get("Width"), "height": video.get("Height")})
    ten = (video.get("BitDepth") or 8) > 8 or "10" in (video.get("PixelFormat") or "")
    episode = item["Type"] == "Episode"
    title = (item.get("SeriesName") if episode else item.get("Name")) or "Untitled"
    season = item.get("ParentIndexNumber") if episode else None
    code = file_id(f"{server['id']}/{item['Id']}")
    counts, subs = {}, []
    for s in streams:
        if s.get("Type") == "Subtitle" and s.get("IsTextSubtitleStream"):
            label = lang_code(s.get("Language")).upper() + (" forced" if s.get("IsForced") else "")
            counts[label] = counts.get(label, 0) + 1
            label += f" {counts[label]}" if counts[label] > 1 else ""
            subs.append(
                {"label": label, "number": s["Index"], "url": f"web/jellyfin/sub/{code}/{s['Index']}"}
            )
    names = [codec_name(c) for c in (picture, codec)]
    return {
        "title": title,
        "year": None if episode else item.get("ProductionYear"),
        "season": (1 if season is None else season) if episode else None,
        "episode": item.get("IndexNumber") if episode else None,
        "file": f"jellyfin/{code}",
        "name": item.get("Name") or title,
        "url": code,
        "server": server["id"],
        "converted": False,
        "anime": False,
        "korean": is_korean(item),
        "genres": item.get("Genres") or [],
        "subs": subs,
        "burned": False,
        "size": source.get("Size") or 0,
        "length": (source.get("RunTimeTicks") or item.get("RunTimeTicks") or 0) // 10_000_000,
        "intro": marked_intro(item.get("Chapters")) if episode else None,
        "added": added(item.get("DateCreated")),
        "download": None,
        "poster": f"web/jellyfin/poster/{code}",
        "key": f"{server['id']}|{item.get('SeriesId') or title if episode else item['Id']}",
        "source": {
            "id": code,
            "url": f"web/jellyfin/file/{code}",
            "type": ending,
            "video": picture,
            "tenbit": ten,
            "audio": codec,
            "label": " ".join(x for x in (size, *names) if x),
            "bytes": source.get("Size") or 0,
        },
        # what we need to fetch it, never sent to the browser
        "remote": {
            "item": item["Id"],
            "media": source.get("Id") or item["Id"],
            "image": item.get("SeriesId") if episode and item.get("SeriesId") else item["Id"],
            # their numbers and languages, and whether the subtitles are text
            "sounds": [[s.get("Index"), lang_code(s.get("Language"))] for s in sounds],
            "usual": source.get("DefaultAudioStreamIndex"),
            "texts": [
                [s.get("Index"), lang_code(s.get("Language")), bool(s.get("IsTextSubtitleStream"))]
                for s in streams
                if s.get("Type") == "Subtitle" and not s.get("IsForced")
            ],
        },
    }


# what browsers play as it is, a jellyfin turns the rest into mp3
SONG_TYPES = {"mp3", "m4a", "mp4", "aac", "flac", "ogg", "opus", "wav"}


def song_path(remote):
    item = urllib.parse.quote(remote["item"], safe="")
    if remote["plain"]:
        return f"/Audio/{item}/stream?static=true"
    return f"/Audio/{item}/stream.mp3?audioCodec=mp3&audioBitRate=192000"


def convert_song(server, raw):
    # same shape as the songs in our own music folder
    kinds = (raw.get("Container") or "").lower().split(",")
    artists, album = raw.get("Artists") or [], raw.get("AlbumId") or ""
    code = file_id(f"{server['id']}/{raw['Id']}")
    cover = file_id(f"{server['id']}/{album}") if album else ""
    return {
        "id": code,
        "server": server["id"],
        "title": raw.get("Name") or "Untitled",
        "artist": ", ".join(artists),
        "band": raw.get("AlbumArtist") or (artists or ["Unknown Artist"])[0],
        "album": raw.get("Album") or "Unknown Album",
        "track": raw.get("IndexNumber") or 0,
        "disc": raw.get("ParentIndexNumber") or 1,
        "year": raw.get("ProductionYear") or 0,
        "length": (raw.get("RunTimeTicks") or 0) // 10_000_000,
        "genres": raw.get("Genres") or [],
        "url": f"web/jellyfin/song/{code}",
        "cover": f"web/jellyfin/cover/{cover}" if cover else None,
        "remote": {"item": raw["Id"], "image": album, "plain": bool(SONG_TYPES & set(kinds))},
    }


# the last two are not for the reader of the Books plugin, one opens by itself and one can only be downloaded
BOOK_TYPES = ("epub", "cbz", "cbr", "mobi", "azw", "azw3", "fb2", "txt", "pdf", "djvu")
BIGGEST_BOOK = 1_000_000_000
BOOKS_KEPT = 3_000_000_000  # bytes of copies on this pc


def convert_book(server, raw):
    # same shape as the books in our own folder
    ending = re.split(r"[/\\.]", raw.get("Path") or "")[-1].lower()
    if ending not in BOOK_TYPES:
        return None
    writers = [p["Name"] for p in raw.get("People") or [] if p.get("Type") in ("Author", "Writer")]
    code = file_id(f"{server['id']}/{raw['Id']}")
    source = (raw.get("MediaSources") or [{}])[0]
    cover = (raw.get("ImageTags") or {}).get("Primary")
    return {
        "id": code,
        "server": server["id"],
        "title": raw.get("Name") or "Untitled",
        "author": ", ".join(writers[:3]),
        "year": raw.get("ProductionYear") or 0,
        "series": raw.get("SeriesName") or "",
        "number": raw.get("IndexNumber") or 0,
        "genres": raw.get("Genres") or [],
        "type": ending,
        "reads": ending != "djvu",
        "size": source.get("Size") or 0,
        "added": added(raw.get("DateCreated")),
        "cover": f"web/jellyfin/bookcover/{code}" if cover else None,
        "url": f"web/jellyfin/book/{code}",
        "remote": {"item": raw["Id"], "image": raw["Id"]},
    }


# who converts a video while it plays, in the order they are tried
CONVERTERS = {
    "host": ("host",),
    "host_first": ("host", "jellyfin"),
    "jellyfin_first": ("jellyfin", "host"),
    "jellyfin": ("jellyfin",),
}


def upgrade(server):
    # older versions let jellyfin convert whenever "all" was chosen
    old = {"direct": "off", "iptv": True, "kind": "jellyfin", "streams": 0, "transcodes": 0, **server}
    return {"convert": "jellyfin_first" if old["direct"] == "all" else "host", **old}


class SharedFile:
    # a video or a song in someone's server, as the app and other plugins see it
    KINDS = {
        "file": "video/mp4",
        "poster": "image/jpeg",
        "song": "audio/mpeg",
        "cover": "image/jpeg",
        "book": "application/octet-stream",
        "bookcover": "image/jpeg",
    }

    def __init__(self, plugin, found, user, song=False):
        self.plugin, self.found, self.user = plugin, found, user
        self.server, self.item = found[0], None if song else found[1]
        self.code = found[1]["id" if song else "url"]
        self.player = visitor() or "host"  # ffmpeg on this pc asks for everyone it converts for
        # who converts it, in the order they are tried. "host" is this pc
        self.order = CONVERTERS[self.server["convert"]]
        # how a link to it ends, an mp4 that plays everywhere is sent as it is. Other audio than the first one, or
        # subtitles in the picture, only come with converting
        self.look = None if song else look_of(self.item)
        plain = not song and plays_directly(self.item)
        if plain and (self.look["other"] or self.look["text"]):
            plain = not any(who != "host" or converts_live() for who in self.order)
        self.name = "song" if song else "video.mp4" if plain else "index.m3u8"

    @property
    def source(self):
        # ffmpeg reads through us, so it never sees the token
        return f"{server_address()}/jellyfin/{self.plugin.secret}/{self.code}" if self.item else ""

    def link(self):
        # one that works while this pc is off, or empty
        direct = self.server["direct"]
        if not self.item or direct == "off":
            return ""
        kind = "m3u8" if self.name == "index.m3u8" else "mp4"
        if kind == "m3u8" and direct != "all":
            return ""
        return hosted_link(self.server["id"], self.code, self.user, kind)

    def has_room(self, kind="stream"):
        # its owner can limit how much plays at the same time
        return self.plugin.room.free(self.server, kind, self.player, self.code)

    def answers(self):
        return self.plugin.answers(self.server) and self.has_room("transcode")

    def playlist(self, parts="", asked=False):
        # lets the server convert it. Asked means that the website plays it
        seconds = PAGE_STAYS if asked else self.plugin.lasts(self.item)
        if not self.plugin.room.take(self.server, "transcode", self.player, self.code, seconds, asked):
            raise Busy()
        name = KINDS[self.server["kind"]]
        self.plugin.log(f"Playing a {name} video", "watch", f"Converted by that {name}", simple=not asked)
        # the website shows subtitles by itself
        text = None if asked else self.look["text"]
        return self.plugin.converting(self.found, parts, self.look["audio"], text and text[0])

    def file(self, what, span=""):
        # "file", "song", "poster", "cover" or the number of subtitles
        if what not in self.KINDS and not re.fullmatch(r"\d{1,4}", what):
            raise LookupError("Not found")
        if (what in ("song", "cover")) == bool(self.item):
            raise LookupError("Not found")
        if what == "file" and not self._take():
            return Reply(status=503)
        try:
            response = self.plugin.open(self.found, "poster" if what == "cover" else what, span)
        except (OSError, ValueError, Offline):
            if what == "file":
                self._leave()
            return Reply(status=502)
        if what == "file":
            response = Counted(response, self._leave)
        kept = "private, max-age=86400" if what in ("poster", "cover") else "no-store"
        return Pass(response, self.KINDS.get(what, "text/plain; charset=utf-8"), kept)

    def _take(self):
        # what ffmpeg played before may still be closing
        until = time.time() + (8 if self.player == "host" else 0)
        while not self.plugin.room.take(self.server, "stream", self.player, self.code, GRACE, opened=True):
            if time.time() > until:
                return False
            time.sleep(0.5)
        return True

    def _leave(self):
        self.plugin.room.close(self.server, self.player, self.code)


class Jellyfins(Plugin):
    addresses = ("/web/jellyfin", "/web/jellyfin/")
    outside = ("/other-servers/room",)
    inside = ("/jellyfin/",)

    def setup(self):
        self.file, self.asked = DATA / "jellyfin.json", 0
        self.main_user, self.known, self.changed = self.host.owner, self.host.known, upload_soon
        self.servers = {k: upgrade(s) for k, s in read_json(self.file, {}).items()}
        self.items, self.songs, self.books, self.errors = {}, {}, {}, {}
        self.copies, self.copying = DATA / "shared-books", threading.Lock()
        self.versions = {}  # changes with the items of a server, so pages can ask if there is anything new
        self.big, self.turns = {}, {}  # the libraries that are too big to read whole, see big.py
        self.opening = {}  # one title is not read twice at the same moment
        self.online, self.checked, self.checking = {}, 0, False
        self.lock, self.room = threading.Lock(), Room()
        self.secret = secrets.token_urlsafe(24)

    def start(self):
        for key in self.servers:
            if (FOLDER / key / "about.json").is_file():
                self.big[key] = BigLibrary(key).load()
                self.items[key] = self.big[key].items
        self.loop(self._refresh_all, REFRESH, "Could not read the other servers")

    def settings_changed(self):
        # the hosted website may only have what is turned on
        self.wake.set()
        self.changed()

    def used(self):
        # the servers of the kinds that are turned on, others stay saved
        return [s for s in list(self.servers.values()) if self.setting(s["kind"])]

    def rescan(self):
        if time.time() - self.asked > 60:
            self.asked = time.time()
            self.wake.set()

    def playing(self, wanted, user):
        # what is in someone's server stays between them
        found = self.find(wanted, user)
        if found:
            return "watching", f"a {KINDS[found[0]['kind']]} video"
        if self.find_song(wanted, user):
            return "listening to", "music from a Jellyfin"
        return ("reading", "a book from a Jellyfin") if self.find_book(wanted, user) else None

    def video(self, wanted, user):
        found = self.find(wanted, user)
        if found:
            return SharedFile(self, found, user)
        song = self.find_song(wanted, user)
        return SharedFile(self, song, user, song=True) if song else None

    @staticmethod
    def lasts(item):
        return (item["length"] or 3 * 3600) + 60

    def _hosted_room(self, query):
        # the hosted website asks before it sends a player to a server, so both count together
        names = ("server", "code", "kind", "player", "page", "until")
        values = [str(query.get(name, "")) for name in names]
        sign = hosting_sign("room." + ".".join(values))
        if not sign or not secrets.compare_digest(sign.encode(), str(query.get("key", "")).encode()):
            raise LookupError("Not found")
        wanted, code, kind, player, page, until = values
        if not until.isdigit() or int(until) < time.time():
            raise LookupError("Not found")
        server = next((s for s in self.used() if s["id"] == wanted), None)
        if not server:
            raise LookupError("Not found")
        # one that was opened there may not be known here
        item = self.items.get(wanted, {}).get(code) or {"length": 0}
        seconds = PAGE_STAYS if page else self.lasts(item)
        kind = "transcode" if kind == "transcode" else "stream"
        return {"room": self.room.take(server, kind, player, code, seconds, bool(page))}

    def visit(self, request):
        if request.path == "/other-servers/room":
            return self._hosted_room(request.query)
        # only ffmpeg on this pc knows the secret
        m = re.fullmatch(r"/jellyfin/([\w-]+)/([0-9a-f]{16})", request.path)
        found = m and self.by_internal(m[1], m[2])
        if not found:
            raise LookupError("Not found")
        shared = SharedFile(self, found, "")
        shared.player = "host"
        return shared.file("file", request.span)

    def web(self, request):
        user, what = request.user, request.path[len("/web/jellyfin") :].strip("/")
        if request.body is not None:
            return self._change(user, what, request.body)
        m = re.fullmatch(r"about/([0-9a-f]{16})", what)
        if m:
            found = self.find(m[1], user)
            if not found:
                raise LookupError("This title is not available")
            return self._about(found[0], found[1]["remote"]["image"])
        m = re.fullmatch(r"(all|title|art|about)/(\w+)(?:/([\w-]+))?", what)
        if m:
            return self._big(m[1], m[2], m[3] or "", user)
        if what == "opened":
            return self._opened(re.findall(r"[0-9a-f]{16}", str(request.query.get("codes", "")))[:100], user)
        m = re.fullmatch(r"(book|bookcover)/([0-9a-f]{16})", what)
        if m:
            return self._book(m[1], m[2], user, request.span)
        m = re.fullmatch(r"(file|poster|sub|song|cover)/([0-9a-f]{16})(?:/(\d+))?", what)
        if m:
            return self._file(m[2], user, m[3] or m[1], request.span)
        m = re.fullmatch(r"(stay|room)/([0-9a-f]{16})", what)
        if m:
            return self._room(m[1], m[2], user, str(request.query.get("page", "")))
        mark = self.mark_of(user)
        if request.query.get("have") == mark:
            return Reply(status=204)
        lists = {"music": self.music, "books": self.shared_books}
        return {**lists.get(what, self.catalogue)(user), "mark": mark}

    def _about(self, server, title):
        path = f"/Users/{server['user']}/Items/{urllib.parse.quote(title, safe='')}"
        try:
            raw = ask_json(server["address"], self._home(server), path, token=server["token"])
            return about_item(raw, server["kind"])
        except (OSError, ValueError, Offline, http.client.HTTPException):
            return {}  # the window opens without it

    def _big(self, do, key, title, user):
        # the titles of a big library, and what belongs to one of them
        def find():
            server = next((s for s in self.visible(user) if s["id"] == key), None)
            if not server or key not in self.big or (do != "all" and title not in self.big[key].rows):
                raise LookupError("This title is not available")
            return server

        server = find()
        if do == "all":
            # its address has the version in it, so browsers can keep it
            kept = {"Cache-Control": "private, max-age=604800"}
            return Reply(self.big[key].text, "text/plain; charset=utf-8", kept)
        if do == "about":
            return self._about(server, title)
        if do == "art":
            try:
                response = self.open(
                    (server, {"remote": {"item": title, "media": title, "image": title}}), "poster"
                )
            except (OSError, ValueError, Offline):
                return Reply(status=502)
            return Pass(response, SharedFile.KINDS["poster"], "private, max-age=86400", find)
        try:
            return {"items": [self._plain(item) for item in self.open_title(server, title)]}
        except (OSError, ValueError, KeyError, Offline, http.client.HTTPException):
            raise LookupError("This server did not answer. Try again.") from None

    def _opened(self, codes, user):
        # for Continue Watching, links and watch parties, which only know the code of a video
        found = [self.big[s["id"]].with_codes(codes) for s in self.visible(user) if s["id"] in self.big]
        return {"items": [self._plain(item) for items in found for item in items]}

    @staticmethod
    def _plain(item):
        return {k: v for k, v in with_look(item).items() if k != "remote"}

    def open_title(self, server, title):
        # its videos, from the server or as they were lately
        library = self.big[server["id"]]
        with self.lock:
            turn = self.opening.setdefault((server["id"], title), threading.Lock())
        with turn:
            known, fresh = library.opened(title)
            if fresh:
                return known
            try:
                items = self._read_title(server, library.rows[title])
            except (OSError, ValueError, KeyError, Offline, http.client.HTTPException):
                if known is None:
                    raise
                return known
            finally:
                self.opening.pop((server["id"], title), None)
            if server["id"] in self.servers:
                library.keep(title, items)
            return items

    def _read_title(self, server, row):
        title, series = row[0], row[3]
        name = urllib.parse.quote(title, safe="")
        if series:
            query = {"userId": server["user"], "fields": "MediaSources,DateCreated,Chapters"}
            found = [
                raw for raws, _ in self._pages(server, f"/Shows/{name}/Episodes", query, 200) for raw in raws
            ]
        else:
            path = f"/Users/{server['user']}/Items/{name}"
            found = [
                ask_json(server["address"], self._home(server), path, token=server["token"], patience=60)
            ]
        items = []
        for raw in found:
            item = convert_item(server, {"Type": "Episode" if series else "Movie", **raw})
            if item:
                item["remote"]["image"] = title
                item.update(key=f"{server['id']}|{title}", genres=row[4], anime=bool(row[5]))
                item["korean"] = row[9:10] == [1]
                items.append({**item, "title": row[1]} if series else item)
        return items

    def _room(self, do, code, user, page):
        # a page that still plays a video, or that wants to know why it can't
        found = self.find(code, user)
        if not found:
            raise LookupError("This file is not available")
        if do == "stay":
            return self.room.stay(found[0], (visitor(), page), code)
        shared = SharedFile(self, found, user)
        only = shared.order == ("jellyfin",)
        return {"full": not shared.has_room("transcode" if only else "stream")}

    def _file(self, code, user, what, span):
        def find():
            found = self.find_cover(code, user) if what == "cover" else None
            shared = SharedFile(self, found, user, song=True) if found else self.video(code, user)
            if not shared:
                raise LookupError("This file is not available")
            return shared

        answer = find().file(what, span)
        if isinstance(answer, Pass):
            answer.allowed = find
        return answer

    def _change(self, user, name, data):
        try:
            if name == "add":
                keys = ("address", "username", "password", "access", "people")
                links = (str(data.get("direct", "off")), str(data.get("convert", "host")))
                most = [limit(data.get(k)) for k in ("streams", "transcodes")]
                kind = self.add(user, *(str(data.get(k, "")) for k in keys), *links, *most)
                self.log(f"{user} added a {KINDS[kind]}", "people")
            elif name == "share":
                rule = (str(data.get(k, "")) for k in ("access", "people", "direct", "convert"))
                most = [limit(data.get(k)) for k in ("streams", "transcodes")]
                self.share(user, data["id"], *rule, data.get("iptv") is not False, *most)
            elif name == "remove":
                kind = self.remove(user, data["id"])
                self.log(f"{user} removed a {KINDS[kind]}", "people")
            else:
                raise ValueError("Unknown action")
        except Offline as error:
            raise ValueError(str(error)) from None
        except (OSError, KeyError, TypeError, AttributeError, http.client.HTTPException):
            raise ValueError("Could not connect to this server") from None
        return self.catalogue(user)

    def app(self, do, data):
        if do != "servers":
            raise ValueError("Unknown action")
        if data.get("now"):
            self.check(wait=0)
        return self.overview()

    def _save(self, servers):
        write_json(self.file, servers)
        self.servers = servers

    def _home(self, server):
        return server["owner"] == self.main_user()

    def add(
        self,
        owner,
        address,
        name,
        password,
        access,
        people,
        direct="off",
        convert="host",
        streams=0,
        transcodes=0,
    ):
        rule = self._rule(owner, access, people)
        direct = self._links(direct, convert)
        address = clean_address(address)
        home = owner == self.main_user()
        typed = address
        address, info = look_at(address, home, name, password)
        try:
            found = ask_json(
                address, home, "/Users/AuthenticateByName", body={"Username": name, "Pw": password}
            )
        except WrongLogin:
            if address == typed:
                raise
            raise ValueError(PROFILE_NEEDED) from None
        kind = kind_of(found["User"])
        server = {
            "id": secrets.token_hex(6),
            "owner": owner,
            "kind": kind,
            "name": str(info.get("ServerName") or KINDS[kind])[:40],
            "address": address,
            "user": found["User"]["Id"],
            "token": found["AccessToken"],
            "direct": direct,
            "convert": convert,
            "iptv": True,
            "streams": streams,
            "transcodes": transcodes,
            **rule,
        }
        try:
            if not self.setting(kind):
                raise ValueError(f"{KINDS[kind]} servers are turned off here")
            self._check_direct(server, direct, convert)
        except (Offline, ValueError):
            self._log_out([server])
            raise
        with self.lock:
            if any(s["owner"] == owner and s["address"] == address for s in self.servers.values()):
                raise ValueError("You have already added this server")
            self._save({**self.servers, server["id"]: server})
        self.changed()
        # a big library takes a while, nobody has to wait for it
        self._start_reading(server)
        return kind

    def _mine(self, owner, wanted):
        server = self.servers.get(wanted)
        if not server or server["owner"] != owner:
            raise ValueError("Only the person who added this server can change it")
        return server

    def take_over(self, server):
        # added, changed or removed on the hosted website
        if server.get("removed"):
            if self.servers.get(server["id"], {}).get("owner") == server["owner"]:
                self.remove(server["owner"], server["id"])
                self.log(f"{server['owner']} removed a server on the hosted website", "people")
            return
        # keeps its id so links stay the same
        keys = (
            "id",
            "owner",
            "name",
            "address",
            "user",
            "token",
            "direct",
            "convert",
            "iptv",
            "access",
            "people",
        )
        kind = "silo" if server.get("kind") == "silo" else "jellyfin"
        most = {k: limit(server.get(k)) for k in ("streams", "transcodes")}
        server = {"kind": kind, **most, **{k: server[k] for k in keys}}  # the hosting only takes those
        with self.lock:
            if not self.known(server["owner"]):
                return
            # one that is here already only gets its new settings
            place = (server["owner"], server["address"])
            old = next((s for s in self.servers.values() if (s["owner"], s["address"]) == place), None)
            if old:
                server["id"] = old["id"]
            self._save({**self.servers, server["id"]: server})
        did = "changed" if old else "added"
        self.log(f"{server['owner']} {did} a {KINDS[kind]} on the hosted website", "people")
        if old and old["token"] != server["token"]:
            self._log_out([old])
        self._start_reading(server)

    def _rule(self, owner, access, people):
        # access is "me", "all" or "some"
        if access not in ("me", "all", "some"):
            raise ValueError("Choose who can watch")
        names = sorted({n.lower() for n in re.split(r"[\s,;]+", people) if n} - {owner})
        if access == "some":
            if not names:
                raise ValueError("Type at least one username")
            unknown = [n for n in names if not self.known(n)]
            if unknown:
                raise ValueError(f"There is no account called {', '.join(unknown)}")
        return {"access": access, "people": names if access == "some" else []}

    def share(self, owner, wanted, access, people, direct, convert, in_iptv, streams=0, transcodes=0):
        rule = self._rule(owner, access, people)
        server = self._mine(owner, wanted)
        direct = self._links(direct, convert)
        if (direct, convert) != (server["direct"], server["convert"]):
            self._check_direct(server, direct, convert)
        new = {"direct": direct, "convert": convert, "streams": streams, "transcodes": transcodes}
        with self.lock:
            server = self._mine(owner, wanted)
            self._save({**self.servers, wanted: {**server, **rule, **new, "iptv": in_iptv}})
        self.changed()

    @staticmethod
    def _links(direct, convert):
        # "mp4" links hold nothing secret, links for "all" have to include the jellyfin key
        if convert not in CONVERTERS:
            raise ValueError("Choose who converts videos")
        if direct == "off":
            return "off"
        return "mp4" if convert == "host" else "all"

    @staticmethod
    def _check_direct(server, direct, convert):
        if direct == "off" and convert == "host":
            return
        try:
            ask_json(server["address"], False, "/System/Info/Public")
        except ValueError as error:
            raise ValueError(
                f"{error}. Or let only this server convert and turn the offline links off."
            ) from None
        # the links to a Silo never have its key in them
        if convert != "host" and server["kind"] == "jellyfin":
            me = ask_json(server["address"], False, "/Users/Me", token=server["token"])
            policy = me.get("Policy", {})
            if policy.get("IsAdministrator", True):
                raise ValueError(
                    "This Jellyfin account is an administrator, and the links would give others that access. "
                    "Add it with a normal Jellyfin account, or let only this server convert."
                )
            if policy.get("EnableContentDeletion") or policy.get("EnableContentDeletionFromFolders"):
                raise ValueError(
                    "This Jellyfin account may delete media, and the links would give others that access. "
                    "Turn off media deletion for it in Jellyfin, or let only this server convert."
                )

    def snapshot(self):
        # for the hosted website, so it can hand out links while this pc is off
        found = {}
        for server in self.used():
            key, items = server["id"], {}
            # the rest is only listed by name, so people can see why it does not play
            library = self.big.get(key) if server["direct"] != "off" else None
            shared = self.items.get(key, {}) if server["direct"] != "off" else {}
            if library:
                shared = library.latest(ON_HOSTING)
            for code, item in sorted(shared.items()):
                look, all_kinds = look_of(item), server["direct"] == "all"
                plain = plays_directly(item) and not (look["other"] and all_kinds)
                kind = "mp4" if plain else "m3u8" if all_kinds else ""
                if not kind:
                    continue
                ids = item["remote"]
                chosen = {"sound": look["audio"], "burn": look["text"] and look["text"][0]}
                item = {**with_look(item), "remote": {**ids, **chosen}}
                base = f"{server['address']}/Videos/{ids['item']}/{ids['media']}/Subtitles"
                image = f"{server['address']}/Items/{ids['image']}/Images/Primary?maxWidth=500&quality=85"
                subs = [{**s, "url": f"{base}/{s['number']}/0/Stream.srt"} for s in item["subs"]]
                items[code] = {**item, "link": kind, "poster": image, "subs": subs}
            songs = [
                {
                    **{k: v for k, v in song.items() if k != "remote"},
                    "url": server["address"] + song_path(song["remote"]),
                    "cover": song["cover"]
                    and f"{server['address']}/Items/{song['remote']['image']}/Images/Primary?maxWidth=420",
                }
                for _, song in sorted((self.songs.get(key, {}) if server["direct"] != "off" else {}).items())
            ]
            found[key] = {
                **{
                    k: server[k]
                    for k in (
                        "kind",
                        "name",
                        "owner",
                        "access",
                        "people",
                        "address",
                        "direct",
                        "convert",
                        "iptv",
                        "streams",
                        "transcodes",
                    )
                },
                "user": server["user"],
                # the hosting needs it to ask a Silo for a video, even for one that needs no converting
                "token": (
                    server["token"]
                    if server["direct"] == "all" or server["kind"] == "silo" and server["direct"] != "off"
                    else ""
                ),
                "items": items,
                "songs": songs,
                # how many titles a big one has, and the list of them once it was read
                "big": self._count(key) if library else 0,
                "titles": library.for_hosting() if library else None,
                "read": key in self.items or server["direct"] == "off",
            }
        return found

    def remove(self, owner, wanted):
        with self.lock:
            server = self._mine(owner, wanted)
            self._drop({wanted})
        self._log_out([server])
        return server["kind"]

    def account_removed(self, owner):
        with self.lock:
            gone = [s for s in self.servers.values() if s["owner"] == owner.lower()]
            self._drop({s["id"] for s in gone})
            # someone else could get the same username later
            self._save(
                {
                    k: {**s, "people": [p for p in s["people"] if p != owner.lower()]}
                    for k, s in self.servers.items()
                }
            )
        self._log_out(gone)

    def _log_out(self, servers):
        # makes the key useless, also in links that are already out there
        def run():
            for s in servers:
                try:
                    ask(s["address"], self._home(s), "/Sessions/Logout", token=s["token"], body={}).close()
                except (Offline, ValueError, OSError):
                    pass

        threading.Thread(target=run, daemon=True).start()
        self.changed()

    def _drop(self, gone):
        self._save({k: s for k, s in self.servers.items() if k not in gone})
        for key in gone:
            self.items.pop(key, None)
            self.songs.pop(key, None)
            self.books.pop(key, None)
            if key in self.big:
                self.big.pop(key).forget()
            self.errors.pop(key, None)
            self.online.pop(key, None)
            self.room.forget(key)

    def account_renamed(self, old, new):
        old, new = old.lower(), new.lower()
        with self.lock:
            self._save(
                {
                    k: {
                        **s,
                        "owner": new if s["owner"] == old else s["owner"],
                        "people": [new if p == old else p for p in s["people"]],
                    }
                    for k, s in self.servers.items()
                }
            )

    def _refresh_all(self):
        for server in self.used():
            self._start_reading(server, wait=False)

    def _start_reading(self, server, wait=True):
        # each on its own, so a big or slow one does not hold up the others
        turn = self.turns.setdefault(server["id"], threading.Lock())

        def run():
            if not turn.acquire(blocking=wait):
                return  # it is being read right now
            try:
                self._refresh(server)
            except Exception as error:
                self.log("Could not read the other servers", "warning", error)
            finally:
                turn.release()

        threading.Thread(target=run, daemon=True).start()

    def _anime(self, server):
        # ids of the movies and series it knows as anime, by genre, tag or the name of the library
        found = set()
        try:
            path = f"/Users/{server['user']}/Views"
            views = ask_json(server["address"], self._home(server), path, token=server["token"])["Items"]
            wanted = [{"genres": "Anime"}]
            if server["kind"] != "silo":  # it does not know tags, and would answer with everything
                wanted.append({"tags": "anime"})
            wanted += [{"parentId": v["Id"]} for v in views if "anime" in v.get("Name", "").lower()]
            for query in wanted:
                query = {
                    "userId": server["user"],
                    "recursive": "true",
                    "includeItemTypes": "Movie,Series",
                    **query,
                }
                for raws, _ in self._pages(server, "/Items", query, TITLES):
                    found |= {raw["Id"] for raw in raws}
        except (Offline, ValueError, KeyError, OSError, http.client.HTTPException):
            return None  # they stay what they were
        return found

    def _pages(self, server, path, query, size):
        # every page of a list, and how many there are in all
        start = 0
        while True:
            asked = f"{path}?" + urllib.parse.urlencode({**query, "startIndex": start, "limit": size})
            answer = ask_json(
                server["address"], self._home(server), asked, token=server["token"], patience=60
            )
            page, total = answer["Items"], answer.get("TotalRecordCount") or 0
            yield page, total
            start += len(page)
            # some give less at once than they were asked for
            if not page or (start >= total if total else len(page) < size):
                return

    def _read(self, server, kinds, fields):
        query = {"userId": server["user"], "recursive": "true", "includeItemTypes": kinds, "fields": fields}
        count = 0
        for page, _ in self._pages(server, "/Items", query, PAGE):
            yield from page
            count += len(page)
            if count >= MOST:
                return

    def _is_big(self, server):
        query = {"userId": server["user"], "recursive": "true", "includeItemTypes": "Movie,Episode"}
        query["enableTotalRecordCount"] = "true"
        _, total = next(self._pages(server, "/Items", query, 1))
        # it doesn't go back and forth around the limit
        return total > (BIG // 2 if server["id"] in self.big else BIG)

    def _watched(self, server):
        # how many episodes of each series this account has seen, a Silo leaves those out of its numbers
        query = {
            "userId": server["user"],
            "recursive": "true",
            "includeItemTypes": "Episode",
            "isPlayed": "true",
            "enableTotalRecordCount": "true",
        }
        found = {}
        try:
            for page, total in self._pages(server, "/Items", query, TITLES):
                if total > MOST:
                    return {}  # it answers with every episode, seen or not
                for raw in page:
                    if (raw.get("UserData") or {}).get("Played") and raw.get("SeriesId"):
                        found[raw["SeriesId"]] = found.get(raw["SeriesId"], 0) + 1
        except (Offline, ValueError, KeyError, OSError, http.client.HTTPException):
            pass  # only the numbers on the cards are lower then
        return found

    def _title_pages(self, server, anime):
        # the newest first. Only files know when they were added, so the first ones of a page tell it for all
        query = {
            "userId": server["user"],
            "recursive": "true",
            "includeItemTypes": "Movie,Series",
            "sortBy": "DateCreated",
            "sortOrder": "Descending",
            "enableTotalRecordCount": "true",
        }
        start, when = 0, int(time.time())
        watched = self._watched(server) if server["kind"] == "silo" else {}
        while start < MOST_TITLES:

            def page(size, fields):
                asked = {**query, "startIndex": start, "limit": size, "fields": fields}
                return self._patiently(server, "/Items?" + urllib.parse.urlencode(asked))

            answer = page(TITLES, "Genres,RecursiveItemCount,ChildCount,ProductionLocations")
            raws = answer["Items"]
            if not raws:
                return
            # a Silo only knows it together with the files. The newest one, an old file can be in between
            dates = [added(raw.get("DateCreated")) for raw in page(20, "DateCreated,MediaSources")["Items"]]
            when = min(when, max(dates, default=0) or when)
            yield [title_row(raw, anime, max(0, when - n), watched) for n, raw in enumerate(raws)]
            start += len(raws)
            when -= len(raws)
            if start >= (answer.get("TotalRecordCount") or start + 1):
                return

    def _patiently(self, server, path):
        # one slow answer should not end the reading of thousands of titles
        for pause in (5, 30, 0):
            try:
                return ask_json(
                    server["address"], self._home(server), path, token=server["token"], patience=60
                )
            except WrongLogin:
                raise
            except (Offline, ValueError, OSError, http.client.HTTPException):
                if not pause or server["id"] not in self.servers:
                    raise
                time.sleep(pause)

    def _read_big(self, server):
        key, now = server["id"], time.time()
        library = self.big.get(key) or BigLibrary(key)
        with self.lock:
            if key not in self.servers:
                return False
            self.big[key], self.items[key] = library, library.items
        if library.done and now - library.read < FULL:
            if now - library.looked > NEWEST:
                self._read_newest(server, library)
            return False
        anime = self._anime(server)
        if anime is None:
            anime = {row[0] for row in library.rows.values() if row[5]}
        rows, shown = {}, 0
        for page in self._title_pages(server, anime):
            if key not in self.servers:
                return False
            for row in page:
                rows.setdefault(row[0], row)
            # people can already look around while the rest comes in
            if not library.done and len(rows) >= 2 * shown and len(rows) > len(library.rows):
                shown = len(rows)
                library.publish(rows, False)
        library.publish(rows, True, now)
        library.looked = now
        if key not in self.servers:
            library.forget()
        return True

    def _read_newest(self, server, library):
        rows, anime = {}, {row[0] for row in library.rows.values() if row[5]}
        for page in self._title_pages(server, anime):
            fresh = [row for row in page if row[0] not in library.rows]
            rows.update({row[0]: row for row in fresh})
            if len(fresh) < len(page):
                break
        library.looked = time.time()
        if rows:
            library.publish({**rows, **library.rows}, True)

    def _read_small(self, server, before):
        # every movie and episode with the details of its file
        found = {}
        # episodes don't have genres or a country, their series does
        genres, korean = {}, set()
        for raw in self._read(server, "Series", "Genres,ProductionLocations"):
            genres[raw["Id"]] = raw.get("Genres")
            korean |= {raw["Id"]} if is_korean(raw) else set()
        fields = "MediaSources,DateCreated,Chapters,Genres,ProductionLocations"
        for raw in self._read(server, "Movie,Episode", fields):
            item = convert_item(server, raw)
            if item:
                item["korean"] = item["korean"] or raw.get("SeriesId") in korean
                item["genres"] = item["genres"] or genres.get(raw.get("SeriesId")) or []
                found[item["url"]] = item
        anime = self._anime(server)
        for code, item in found.items():
            if anime is None:
                item["anime"] = before.get(code, {}).get("anime", False)
            else:
                item["anime"] = item["remote"]["image"] in anime
        return found

    def _refresh(self, server):
        key = server["id"]
        before = tuple(kept.get(key) for kept in (self.items, self.songs, self.books))
        found, songs, books, news = {}, before[1] or {}, before[2] or {}, False
        try:
            if self._is_big(server):
                news = self._read_big(server)
                found = self.items[key]
            else:
                found = self._read_small(server, before[0] or {})
            # a Silo has no music and no books
            if server["kind"] == "jellyfin" and (news or key not in self.big or before[1] is None):
                raws = self._read(server, "Audio", "Container,Genres")
                songs = {song["id"]: song for song in (convert_song(server, raw) for raw in raws)}
                raws = self._read(server, "Book", "Path,People,Genres,DateCreated,MediaSources")
                books = {book["id"]: book for book in (convert_book(server, raw) for raw in raws) if book}
            error = ""
        except (Offline, ValueError, KeyError, OSError, http.client.HTTPException) as problem:
            error = str(problem) if isinstance(problem, Offline) else "Could not read this server"
            if "username" in str(problem):
                error = "This server signed us out. Remove it and add it again."
        with self.lock:
            if key in self.servers:
                self.errors[key] = error
                self.online[key] = error != NOT_ANSWERING
                if not error and (found, songs, books) != before:
                    self.items[key], self.songs[key], self.books[key] = found, songs, books
                    self.versions[key] = time.time_ns()
                if not error and key in self.big and found is not self.big[key].items:
                    self.big.pop(key).forget()  # it got a lot smaller
        if not error and (news or (found, songs) != before[:2]):
            if self.servers.get(key, {}).get("direct", "off") != "off":
                self.changed()

    def check(self, wait=30):
        # asks every server if it is there, at most once every 30 seconds
        with self.lock:
            if self.checking or time.time() - self.checked < wait:
                return
            self.checking = True
        threading.Thread(target=self._check_all, daemon=True).start()

    def _check_all(self):
        try:
            threads = [threading.Thread(target=self._check, args=(s,)) for s in self.used()]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            self.checked, self.checking = time.time(), False

    def _check(self, server):
        key = server["id"]
        try:
            ask_json(server["address"], self._home(server), "/System/Info/Public")
            online = True
        except (Offline, ValueError, OSError, http.client.HTTPException):
            online = False
        with self.lock:
            if key not in self.servers:
                return
            self.online[key] = online
            if not online:
                self.errors[key] = NOT_ANSWERING
        if online and self.errors.get(key) == NOT_ANSWERING:
            self._start_reading(server)

    def overview(self):
        # for the app: which ones are connected, not what is in them
        self.check()
        servers = sorted(self.used(), key=lambda s: (s["owner"], s["name"].lower()))
        return {
            "checking": self.checking,
            "servers": [
                {
                    "name": s["name"],
                    "kind": KINDS[s["kind"]],
                    "owner": s["owner"],
                    "access": s["access"],
                    "people": len(s["people"]),
                    "convert": s["convert"],
                    "files": self._count(s["id"]),
                    "online": self.online.get(s["id"]),
                    "error": self.errors.get(s["id"], ""),
                }
                for s in servers
            ],
        }

    def status_of(self, owner):
        self.check()
        mine = [s["id"] for s in self.used() if s["owner"] == owner.lower()]
        return {
            "count": len(mine),
            "online": sum(self.online.get(k) is True for k in mine),
            "checking": any(self.online.get(k) is None for k in mine),
        }

    def visible(self, user):
        return [
            s
            for s in self.used()
            if s["owner"] == user or s["access"] == "all" or s["access"] == "some" and user in s["people"]
        ]

    @staticmethod
    def _pictures(server):
        # where browsers get posters by themselves, so they don't all go through this pc. Only when its owner
        # lets players connect to it too, others would find out where it is
        fits = server["direct"] != "off" and server["address"].startswith("https:")
        return server["address"] if fits else ""

    def _straight_cover(self, server, item, width):
        plain, address = self._plain(item), self._pictures(server)
        if address and item["cover"]:
            image = urllib.parse.quote(item["remote"]["image"], safe="")
            plain["cover"] = f"{address}/Items/{image}/Images/Primary?maxWidth={width}&quality=85"
        return plain

    def _reading(self, key):
        read = self.big[key].done if key in self.big else key in self.items
        return not read and not self.errors.get(key)

    def _count(self, key):
        # movies and series of a big one, files of the others
        return len(self.big[key].rows if key in self.big else self.items.get(key, {}))

    def _shown(self, user):
        return [
            {
                "id": s["id"],
                "kind": s["kind"],
                "name": s["name"],
                "owner": s["owner"],
                "mine": s["owner"] == user,
                "convert": s["convert"],
                "pictures": self._pictures(s),
                "error": self.errors.get(s["id"], ""),
                "reading": self._reading(s["id"]),
                "count": self._count(s["id"]),
                "big": self.big[s["id"]].version if s["id"] in self.big else "",
                **(
                    {
                        k: s[k]
                        for k in (
                            "address",
                            "access",
                            "people",
                            "direct",
                            "iptv",
                            "streams",
                            "transcodes",
                        )
                    }
                    if s["owner"] == user
                    else {}
                ),
            }
            for s in sorted(self.visible(user), key=lambda s: s["name"].lower())
        ]

    def mark_of(self, user):
        # changes with everything this person sees
        servers = self._shown(user)
        languages = [languages_for(), languages_for(anime=True), languages_for(korean=True)]
        state = [servers, [self.versions.get(s["id"]) for s in servers], has_hosting(), languages]
        return hashlib.md5(json.dumps(state).encode()).hexdigest()

    def catalogue(self, user):
        servers = self._shown(user)
        # the page asks for the titles of a big library by itself
        items = [
            self._plain(item)
            for s in servers
            if not s["big"]
            for item in self.items.get(s["id"], {}).values()
        ]
        return {"servers": servers, "items": items, "hosting": has_hosting()}

    def music(self, user):
        servers = [s for s in self.visible(user) if self.songs.get(s["id"])]
        return {
            "servers": [{"id": s["id"], "name": s["name"], "owner": s["owner"]} for s in servers],
            "songs": [
                self._straight_cover(s, song, 420) for s in servers for song in self.songs[s["id"]].values()
            ],
        }

    def has_music(self, user):
        return any(self.songs.get(s["id"]) for s in self.visible(user))

    def find_song(self, code, user):
        for server in self.visible(user):
            song = self.songs.get(server["id"], {}).get(code)
            if song:
                return server, song
        return None

    def find_cover(self, code, user):
        wanted = f"web/jellyfin/cover/{code}"
        for server in self.visible(user):
            for song in self.songs.get(server["id"], {}).values():
                if song["cover"] == wanted:
                    return server, song
        return None

    def shared_books(self, user):
        servers = [s for s in self.visible(user) if self.books.get(s["id"])]
        return {
            "servers": [{"id": s["id"], "name": s["name"], "owner": s["owner"]} for s in servers],
            "books": [
                self._straight_cover(s, book, 500) for s in servers for book in self.books[s["id"]].values()
            ],
        }

    def has_books(self, user):
        return any(self.books.get(s["id"]) for s in self.visible(user))

    def find_book(self, code, user):
        for server in self.visible(user):
            book = self.books.get(server["id"], {}).get(code)
            if book:
                return server, book
        return None

    def _book(self, what, code, user, span):
        def find():
            found = self.find_book(code, user)
            if not found:
                raise LookupError("This book is not available")
            return found

        found = find()
        try:
            response = self.open(found, what, span)
        except (OSError, ValueError, Offline):
            return Reply(status=502)
        kept = "private, max-age=86400" if what == "bookcover" else "no-store"
        return Pass(response, SharedFile.KINDS[what], kept, find)

    def shared_book(self, wanted, user):
        # the reader takes a book apart, so it needs the whole file
        found = self.find_book(wanted, user)
        if not found:
            return None
        book = found[1]
        stamp = (book["size"], book["added"])
        target = self.copies / f"{file_id(f'{wanted}{stamp}')}.{book['type']}"
        with self.copying:
            if target.is_file():
                os.utime(target)
                return str(target), stamp
            self.copies.mkdir(exist_ok=True)
            self._make_room()
            temp = target.with_suffix(".tmp")
            try:
                with self.open(found, "book") as response, open(temp, "wb") as file:
                    if response.status != 200:
                        raise Offline("This book could not be loaded")
                    while part := response.read(1 << 20):
                        file.write(part)
                        if file.tell() > BIGGEST_BOOK:
                            raise ValueError("This book is too big")
                os.replace(temp, target)
            except http.client.HTTPException:
                raise Offline(NOT_ANSWERING) from None
            finally:
                temp.unlink(missing_ok=True)
        return str(target), stamp

    def _make_room(self):
        # the ones that were opened last stay
        left = BOOKS_KEPT
        for file in sorted(self.copies.iterdir(), key=lambda f: -f.stat().st_mtime):
            left -= file.stat().st_size
            if left < 0:
                try:
                    file.unlink()
                except OSError:
                    pass  # someone is reading it

    def shelves(self, user):
        servers = sorted(self.visible(user), key=lambda s: s["name"].lower())
        # apps ask for everything at once, which is too much of a big library
        shown = [s for s in servers if s["iptv"] and s["id"] not in self.big and self.answers(s)]
        return [(s, list(self.items.get(s["id"], {}).values())) for s in shown]

    def find(self, code, user):
        # None if there is no such file or this person may not see it
        for server in self.visible(user):
            item = self.items.get(server["id"], {}).get(code)
            if item:
                return server, item
        return None

    def answers(self, server):
        self.check()
        return self.online.get(server["id"]) is not False

    def _silo_playlist(self, server, item, parts, audio, burn):
        # what it hands out works for this one video and for a day, and has no key in it
        path = f"/Items/{urllib.parse.quote(item['remote']['item'], safe='')}/PlaybackInfo"
        home, asked, path = self._home(server), path, None
        # not every video can get subtitles in the picture there, it plays without them then
        for text in dict.fromkeys((burn, None)):
            wanted = silo_wants(item, True, parts, audio, text)
            answer = ask_json(server["address"], home, asked, server["token"], wanted, patience=30)
            path = next((s.get("TranscodingUrl") for s in answer.get("MediaSources") or []), None)
            if path:
                break
        if not path:
            raise LookupError("This Silo can't convert this video")
        with ask(server["address"], home, path, patience=60) as response:
            if response.status != 200:
                raise RuntimeError(f"The Silo could not convert this video (it answered {response.status})")
            return whole_addresses(response.read(5_000_000).decode("utf-8", "replace"), server["address"])

    def converting(self, found, parts, audio=None, burn=None):
        # a playlist that lets the server convert, players then talk to it directly
        server, item = found
        if server["kind"] == "silo":
            try:
                return self._silo_playlist(server, item, parts, audio, burn)
            except (Offline, ValueError, http.client.HTTPException) as error:
                raise RuntimeError(str(error)) from None
        play = secrets.token_hex(16)
        query = {
            "MediaSourceId": item["remote"]["media"],
            "DeviceId": play,
            "PlaySessionId": play,
            "VideoCodec": "h264",
            "AudioCodec": "aac",
            "VideoBitrate": 8000000,
            "AudioBitrate": 192000,
            "MaxWidth": 1920,
            "TranscodingMaxAudioChannels": 2,
            "SegmentContainer": "mp4" if parts == "mp4" else "ts",
            "h264-profile": "high,main,baseline",
            "h264-level": 42,
            "h264-videobitdepth": 8,
            "ApiKey": server["token"],
        }
        if audio is not None:
            query["AudioStreamIndex"] = audio
        if burn is not None:
            query.update(SubtitleStreamIndex=burn, SubtitleMethod="Encode")
        video = f"{server['address']}/Videos/{urllib.parse.quote(item['remote']['item'], safe='')}"
        address = f"{video}/main.m3u8?{urllib.parse.urlencode(query)}"
        return f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8192000\n{address}\n"

    def _by_address(self, address):
        m = re.search(r"/jellyfin/([\w-]+)/([0-9a-f]{16})$", address)
        return self.by_internal(m[1], m[2]) if m else None

    def look_of(self, address):
        # this pc converts it
        found = self._by_address(address)
        look = found and look_of(found[1])
        return look and {"audio": look["spoken"], "subtitles": look["subtitles"]}

    def link_subtitles(self, address):
        # a copy of the ones to draw, pictures are taken from the video itself
        found = self._by_address(address)
        text = found and look_of(found[1])["text"]
        if not text or not text[2]:
            return []
        folder = self.data / "subtitles"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink(missing_ok=True)
        file = folder / f"{found[1]['url']}-{text[0]}.srt"
        if not file.is_file():
            with self.open(found, str(text[0])) as response:
                if response.status != 200:
                    raise Offline(f"The subtitles could not be loaded ({response.status})")
                content = response.read(10_000_000)
            temp = file.with_suffix(".tmp")
            temp.write_bytes(content)
            temp.replace(file)
        return [(file, text[1])]

    def by_internal(self, secret, code):
        if not secrets.compare_digest(secret.encode(), self.secret.encode()):
            return None
        for server in self.used():
            item = self.items.get(server["id"], {}).get(code)
            if item:
                return server, item
        return None

    def open(self, found, what, span=""):
        server, item = found
        if what == "song":
            headers = {"Range": span} if span and item["remote"]["plain"] else {}
            path = song_path(item["remote"])
            return ask(server["address"], self._home(server), path, token=server["token"], headers=headers)
        ids = {k: urllib.parse.quote(str(v), safe="") for k, v in item["remote"].items()}
        if what == "book":
            path = f"/Items/{ids['item']}/File"
        elif what in ("poster", "bookcover"):
            path = f"/Items/{ids['image']}/Images/Primary?maxWidth=500&quality=85"
        elif what == "file":
            path = f"/Videos/{ids['item']}/stream?static=true&mediaSourceId={ids['media']}"
        else:
            path = f"/Videos/{ids['item']}/{ids['media']}/Subtitles/{int(what)}/0/Stream.srt"
        headers = {"Range": span} if span else {}
        # subtitles inside a big file take a while the first time
        patience = 90 if what.isdigit() else 15
        return ask(server["address"], self._home(server), path, server["token"], None, headers, patience)
