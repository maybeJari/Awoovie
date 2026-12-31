import hashlib
import http.client
import ipaddress
import json
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse

from core.plugin_api import (
    DATA,
    Offline,
    Pass,
    Plugin,
    Reply,
    codec_name,
    file_id,
    has_hosting,
    hosted_link,
    is_intro,
    lang_code,
    plays_directly,
    read_json,
    resolution,
    server_address,
    upload_soon,
    write_json,
)

REFRESH = 15 * 60
NOT_ANSWERING = "This Jellyfin is not answering"
PAGE, MOST = 500, 100_000  # items asked for at once, and from one jellyfin
CLIENT = 'MediaBrowser Client="Awoovie", Device="Awoovie", Version="1.0"'


class NotOutside(ValueError):
    pass


def clean_address(text):
    text = text.strip().rstrip("/")
    if not re.match(r"https?://", text, re.I):
        text = "https://" + text
    parts = urllib.parse.urlsplit(text)
    if not parts.hostname or parts.username:
        raise ValueError("That does not look like a Jellyfin address")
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
        raise Offline("This Jellyfin has no valid https certificate") from None
    except (OSError, ValueError):
        sock.close()
        raise
    connection = http.client.HTTPConnection(parts.hostname, port, timeout=20)
    connection.sock = sock
    return connection


def ask(address, home, path, token="", body=None, headers=None):
    # returns the open response, the caller reads and closes it
    parts = urllib.parse.urlsplit(address)
    connection = connect(address, home)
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
            raise ValueError("Wrong Jellyfin username or password")
        if response.status in (301, 302, 307, 308):
            raise ValueError("This address sends visitors to another one. Use the final address.")
        if response.status != 200:
            raise ValueError(f"No Jellyfin found at this address (it answered {response.status})")
        try:
            return json.loads(response.read(50_000_000))
        except ValueError:
            raise ValueError("No Jellyfin found at this address") from None


def added(text):
    try:
        return max(0, int(time.mktime(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S"))))
    except (TypeError, ValueError, OverflowError):
        return 0


def marked_intro(chapters):
    chapters = chapters or []
    for c, after in zip(chapters, chapters[1:]):
        start, end = ((x.get("StartPositionTicks") or 0) / 10_000_000 for x in (c, after))
        if is_intro(c.get("Name") or "") and 5 <= end - start <= 300:
            return [start, end]
    return None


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
        "url": f"web/jellyfin/song/{code}",
        "cover": f"web/jellyfin/cover/{cover}" if cover else None,
        "remote": {"item": raw["Id"], "image": album, "plain": bool(SONG_TYPES & set(kinds))},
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
    old = {"direct": "off", "iptv": True, **server}
    return {"convert": "jellyfin_first" if old["direct"] == "all" else "host", **old}


class SharedFile:
    # a video or a song in a Jellyfin, as the app and other plugins see it
    KINDS = {"file": "video/mp4", "poster": "image/jpeg", "song": "audio/mpeg", "cover": "image/jpeg"}

    def __init__(self, plugin, found, user, song=False):
        self.plugin, self.found, self.user = plugin, found, user
        self.server, self.item = found[0], None if song else found[1]
        self.code = found[1]["id" if song else "url"]
        # who converts it, in the order they are tried. "host" is this pc
        self.order = CONVERTERS[self.server["convert"]]
        # how a link to it ends, an mp4 that plays everywhere is sent as it is
        self.name = "song" if song else "video.mp4" if plays_directly(self.item) else "index.m3u8"

    @property
    def source(self):
        # ffmpeg reads through us, so it never sees the token
        return f"{server_address()}/jellyfin/{self.plugin.secret}/{self.code}" if self.item else ""

    def link(self):
        # one that works while this pc is off, or empty
        direct = self.server["direct"]
        if not self.item or direct == "off" or self.name == "index.m3u8" and direct != "all":
            return ""
        kind = "m3u8" if self.name == "index.m3u8" else "mp4"
        return hosted_link(self.server["id"], self.code, self.user, kind)

    def answers(self):
        return self.plugin.answers(self.server)

    def playlist(self, parts="", asked=False):
        # lets the jellyfin convert it
        self.plugin.log("Playing a Jellyfin video", "watch", "Converted by that Jellyfin", simple=not asked)
        return self.plugin.converting(self.found, parts)

    def file(self, what, span=""):
        # "file", "song", "poster", "cover" or the number of subtitles
        if what not in self.KINDS and not re.fullmatch(r"\d{1,4}", what):
            raise LookupError("Not found")
        if (what in ("song", "cover")) == bool(self.item):
            raise LookupError("Not found")
        try:
            response = self.plugin.open(self.found, "poster" if what == "cover" else what, span)
        except (OSError, ValueError, Offline):
            return Reply(status=502)
        kept = "private, max-age=86400" if what in ("poster", "cover") else "no-store"
        return Pass(response, self.KINDS.get(what, "text/plain; charset=utf-8"), kept)


class Jellyfins(Plugin):
    addresses = ("/web/jellyfin", "/web/jellyfin/")
    inside = ("/jellyfin/",)

    def setup(self):
        self.file, self.asked = DATA / "jellyfin.json", 0
        self.main_user, self.known, self.changed = self.host.owner, self.host.known, upload_soon
        self.servers = {k: upgrade(s) for k, s in read_json(self.file, {}).items()}
        self.items, self.songs, self.errors = {}, {}, {}
        self.versions = {}  # changes with the items of a server, so pages can ask if there is anything new
        self.online, self.checked, self.checking = {}, 0, False
        self.lock = threading.Lock()
        self.secret = secrets.token_urlsafe(24)

    def start(self):
        self.loop(self._refresh_all, REFRESH, "Could not read the Jellyfins")

    def rescan(self):
        if time.time() - self.asked > 60:
            self.asked = time.time()
            self.wake.set()

    def playing(self, wanted, user):
        # what is in someone's jellyfin stays between them
        if self.find(wanted, user):
            return "watching", "a Jellyfin video"
        return ("listening to", "music from a Jellyfin") if self.find_song(wanted, user) else None

    def video(self, wanted, user):
        found = self.find(wanted, user)
        if found:
            return SharedFile(self, found, user)
        song = self.find_song(wanted, user)
        return SharedFile(self, song, user, song=True) if song else None

    def visit(self, request):
        # only ffmpeg on this pc knows the secret
        m = re.fullmatch(r"/jellyfin/([\w-]+)/([0-9a-f]{16})", request.path)
        found = m and self.by_internal(m[1], m[2])
        if not found:
            raise LookupError("Not found")
        return SharedFile(self, found, "").file("file", request.span)

    def web(self, request):
        user, what = request.user, request.path[len("/web/jellyfin") :].strip("/")
        if request.body is not None:
            return self._change(user, what, request.body)
        m = re.fullmatch(r"(file|poster|sub|song|cover)/([0-9a-f]{16})(?:/(\d+))?", what)
        if m:
            return self._file(m[2], user, m[3] or m[1], request.span)
        mark = self.mark_of(user)
        if request.query.get("have") == mark:
            return Reply(status=204)
        return {**(self.music(user) if what == "music" else self.catalogue(user)), "mark": mark}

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
                self.add(user, *(str(data.get(k, "")) for k in keys), *links)
                self.log(f"{user} added a Jellyfin", "people")
            elif name == "share":
                rule = (str(data.get(k, "")) for k in ("access", "people", "direct", "convert"))
                self.share(user, data["id"], *rule, data.get("iptv") is not False)
            elif name == "remove":
                self.remove(user, data["id"])
                self.log(f"{user} removed a Jellyfin", "people")
            else:
                raise ValueError("Unknown action")
        except Offline as error:
            raise ValueError(str(error)) from None
        except (OSError, KeyError, TypeError, AttributeError, http.client.HTTPException):
            raise ValueError("Could not connect to this Jellyfin") from None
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

    def add(self, owner, address, name, password, access, people, direct="off", convert="host"):
        rule = self._rule(owner, access, people)
        direct = self._links(direct, convert)
        address = clean_address(address)
        home = owner == self.main_user()
        info = ask_json(address, home, "/System/Info/Public")
        found = ask_json(address, home, "/Users/AuthenticateByName", body={"Username": name, "Pw": password})
        server = {
            "id": secrets.token_hex(6),
            "owner": owner,
            "name": str(info.get("ServerName") or "Jellyfin")[:40],
            "address": address,
            "user": found["User"]["Id"],
            "token": found["AccessToken"],
            "direct": direct,
            "convert": convert,
            "iptv": True,
            **rule,
        }
        try:
            self._check_direct(server, direct, convert)
        except (Offline, ValueError):
            self._log_out([server])
            raise
        with self.lock:
            if any(s["owner"] == owner and s["address"] == address for s in self.servers.values()):
                raise ValueError("You have already added this Jellyfin")
            self._save({**self.servers, server["id"]: server})
        self.changed()
        self._refresh(server)

    def _mine(self, owner, wanted):
        server = self.servers.get(wanted)
        if not server or server["owner"] != owner:
            raise ValueError("Only the person who added this Jellyfin can change it")
        return server

    def take_over(self, server):
        # added, changed or removed on the hosted website
        if server.get("removed"):
            if self.servers.get(server["id"], {}).get("owner") == server["owner"]:
                self.remove(server["owner"], server["id"])
                self.log(f"{server['owner']} removed a Jellyfin on the hosted website", "people")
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
        server = {k: server[k] for k in keys}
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
        self.log(f"{server['owner']} {did} a Jellyfin on the hosted website", "people")
        if old and old["token"] != server["token"]:
            self._log_out([old])
        self._refresh(server)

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

    def share(self, owner, wanted, access, people, direct, convert, in_iptv):
        rule = self._rule(owner, access, people)
        server = self._mine(owner, wanted)
        direct = self._links(direct, convert)
        if (direct, convert) != (server["direct"], server["convert"]):
            self._check_direct(server, direct, convert)
        with self.lock:
            server = self._mine(owner, wanted)
            self._save(
                {
                    **self.servers,
                    wanted: {**server, **rule, "direct": direct, "convert": convert, "iptv": in_iptv},
                }
            )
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
        if convert != "host":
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
        for key, server in list(self.servers.items()):
            items = {}
            # the rest is only listed by name, so people can see why it does not play
            shared = self.items.get(key, {}) if server["direct"] != "off" else {}
            for code, item in sorted(shared.items()):
                kind = "mp4" if plays_directly(item) else "m3u8" if server["direct"] == "all" else ""
                if not kind:
                    continue
                ids = item["remote"]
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
                    for k in ("name", "owner", "access", "people", "address", "direct", "convert", "iptv")
                },
                "token": server["token"] if server["direct"] == "all" else "",
                "items": items,
                "songs": songs,
                "read": key in self.items or server["direct"] == "off",
            }
        return found

    def remove(self, owner, wanted):
        with self.lock:
            server = self._mine(owner, wanted)
            self._drop({wanted})
        self._log_out([server])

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
            self.errors.pop(key, None)
            self.online.pop(key, None)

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
        for server in list(self.servers.values()):
            self._refresh(server)

    def _anime(self, server):
        # ids of the movies and series it knows as anime, by genre, tag or the name of the library
        def read(path):
            return ask_json(server["address"], self._home(server), path, token=server["token"])["Items"]

        found = set()
        try:
            views = read(f"/Users/{server['user']}/Views")
            wanted = [{"genres": "Anime"}, {"tags": "anime"}]
            wanted += [{"parentId": v["Id"]} for v in views if "anime" in v.get("Name", "").lower()]
            for query in wanted:
                query = {
                    "userId": server["user"],
                    "recursive": "true",
                    "includeItemTypes": "Movie,Series",
                    **query,
                }
                found |= {i["Id"] for i in read("/Items?" + urllib.parse.urlencode(query))}
        except (Offline, ValueError, KeyError, OSError, http.client.HTTPException):
            return None  # they stay what they were
        return found

    def _read(self, server, kinds, fields):
        start = 0
        while True:
            query = {
                "userId": server["user"],
                "recursive": "true",
                "includeItemTypes": kinds,
                "fields": fields,
                "startIndex": start,
                "limit": PAGE,
            }
            path = "/Items?" + urllib.parse.urlencode(query)
            page = ask_json(server["address"], self._home(server), path, token=server["token"])["Items"]
            yield from page
            start += PAGE
            if len(page) < PAGE or start >= MOST:
                return

    def _refresh(self, server):
        found, songs = {}, {}
        songs_before = self.songs.get(server["id"])
        try:
            for raw in self._read(server, "Movie,Episode", "MediaSources,DateCreated,Chapters"):
                item = convert_item(server, raw)
                if item:
                    found[item["url"]] = item
            for raw in self._read(server, "Audio", "Container"):
                song = convert_song(server, raw)
                songs[song["id"]] = song
            anime = self._anime(server)
            before = self.items.get(server["id"], {})
            for code, item in found.items():
                if anime is None:
                    item["anime"] = before.get(code, {}).get("anime", False)
                else:
                    item["anime"] = item["remote"]["image"] in anime
            error = ""
        except (Offline, ValueError, KeyError, OSError, http.client.HTTPException) as problem:
            error = str(problem) if isinstance(problem, Offline) else "Could not read this Jellyfin"
            if "username" in str(problem):
                error = "This Jellyfin signed us out. Remove it and add it again."
        with self.lock:
            if server["id"] in self.servers:
                self.errors[server["id"]] = error
                self.online[server["id"]] = error != NOT_ANSWERING
                if not error and (found != self.items.get(server["id"]) or songs != songs_before):
                    self.items[server["id"]], self.songs[server["id"]] = found, songs
                    self.versions[server["id"]] = time.time_ns()
        if not error and (found != before or songs != songs_before):
            if self.servers.get(server["id"], {}).get("direct", "off") != "off":
                self.changed()

    def check(self, wait=30):
        # asks every jellyfin if it is there, at most once every 30 seconds
        with self.lock:
            if self.checking or time.time() - self.checked < wait:
                return
            self.checking = True
        threading.Thread(target=self._check_all, daemon=True).start()

    def _check_all(self):
        try:
            threads = [threading.Thread(target=self._check, args=(s,)) for s in list(self.servers.values())]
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
            self._refresh(server)

    def overview(self):
        # for the app: which ones are connected, not what is in them
        self.check()
        servers = sorted(self.servers.values(), key=lambda s: (s["owner"], s["name"].lower()))
        return {
            "checking": self.checking,
            "servers": [
                {
                    "name": s["name"],
                    "owner": s["owner"],
                    "access": s["access"],
                    "people": len(s["people"]),
                    "convert": s["convert"],
                    "files": len(self.items.get(s["id"], {})),
                    "online": self.online.get(s["id"]),
                    "error": self.errors.get(s["id"], ""),
                }
                for s in servers
            ],
        }

    def status_of(self, owner):
        self.check()
        mine = [k for k, s in self.servers.items() if s["owner"] == owner.lower()]
        return {
            "count": len(mine),
            "online": sum(self.online.get(k) is True for k in mine),
            "checking": any(self.online.get(k) is None for k in mine),
        }

    def visible(self, user):
        return [
            s
            for s in self.servers.values()
            if s["owner"] == user or s["access"] == "all" or s["access"] == "some" and user in s["people"]
        ]

    def _shown(self, user):
        return [
            {
                "id": s["id"],
                "name": s["name"],
                "owner": s["owner"],
                "mine": s["owner"] == user,
                "convert": s["convert"],
                "error": self.errors.get(s["id"], ""),
                "reading": s["id"] not in self.items and not self.errors.get(s["id"]),
                "count": len(self.items.get(s["id"], {})),
                **(
                    {k: s[k] for k in ("address", "access", "people", "direct", "iptv")}
                    if s["owner"] == user
                    else {}
                ),
            }
            for s in sorted(self.visible(user), key=lambda s: s["name"].lower())
        ]

    def mark_of(self, user):
        # changes with everything this person sees
        servers = self._shown(user)
        state = [servers, [self.versions.get(s["id"]) for s in servers], has_hosting()]
        return hashlib.md5(json.dumps(state).encode()).hexdigest()

    def catalogue(self, user):
        servers = self._shown(user)
        items = [
            {k: v for k, v in item.items() if k != "remote"}
            for s in servers
            for item in self.items.get(s["id"], {}).values()
        ]
        return {"servers": servers, "items": items, "hosting": has_hosting()}

    def music(self, user):
        servers = [s for s in self.visible(user) if self.songs.get(s["id"])]
        return {
            "servers": [{"id": s["id"], "name": s["name"], "owner": s["owner"]} for s in servers],
            "songs": [
                {k: v for k, v in song.items() if k != "remote"}
                for s in servers
                for song in self.songs[s["id"]].values()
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

    def shelves(self, user):
        servers = sorted(self.visible(user), key=lambda s: s["name"].lower())
        shown = [s for s in servers if s["iptv"] and self.answers(s)]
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

    @staticmethod
    def converting(found, parts):
        # a playlist that lets the jellyfin convert, players then talk to it directly
        server, item = found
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
        video = f"{server['address']}/Videos/{urllib.parse.quote(item['remote']['item'], safe='')}"
        address = f"{video}/main.m3u8?{urllib.parse.urlencode(query)}"
        return f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8192000\n{address}\n"

    def by_internal(self, secret, code):
        if not secrets.compare_digest(secret.encode(), self.secret.encode()):
            return None
        for key, items in list(self.items.items()):
            if code in items and key in self.servers:
                return self.servers[key], items[code]
        return None

    def open(self, found, what, span=""):
        server, item = found
        if what == "song":
            headers = {"Range": span} if span and item["remote"]["plain"] else {}
            path = song_path(item["remote"])
            return ask(server["address"], self._home(server), path, token=server["token"], headers=headers)
        ids = {k: urllib.parse.quote(str(v), safe="") for k, v in item["remote"].items()}
        if what == "poster":
            path = f"/Items/{ids['image']}/Images/Primary?maxWidth=500&quality=85"
        elif what == "file":
            path = f"/Videos/{ids['item']}/stream?static=true&mediaSourceId={ids['media']}"
        else:
            path = f"/Videos/{ids['item']}/{ids['media']}/Subtitles/{int(what)}/0/Stream.srt"
        headers = {"Range": span} if span else {}
        return ask(server["address"], self._home(server), path, token=server["token"], headers=headers)
