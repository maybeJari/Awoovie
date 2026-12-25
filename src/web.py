import re
import threading
import time
import urllib.parse
from pathlib import Path

import external
import hosting
import iptv
import jellyfin
import library
import login
import media
from books import Books
from invites import Invites
from library import (
    convert_next,
    converter,
    intros,
    lookup,
    mark_opened,
    origins,
    posters,
    recent,
    refresh,
    scan,
    seasons,
    start_converting,
)
from music import Music
from places import Places
from posters import plain
from services import share_address
from settings import DATA, LOGIN_PORT, SITE, config, log
from streams import Streams, spent
from templates import control_page
from together import Rooms
from wishes import Wishes

sessions = login.Sessions(DATA / "sessions.json")
accounts = login.Accounts(DATA / "accounts.json")


def password_mark(user):
    if user == config["username"].lower():
        return config["password_hash"]
    return accounts.items.get(user, {}).get("salt", "")


def everyone():
    # what the hosted website needs to check passwords
    main = config["username"].lower()
    found = {main: {"bcrypt": config["password_hash"], "name": config["username"]}} if main else {}
    for user, a in accounts.items.items():
        found[user] = {k: a[k] for k in ("salt", "rounds", "hash", "name")}
        found[user]["convert"] = bool(a.get("convert"))
    return {
        u: {**a, "mark": password_mark(u), "since": sessions.signed_out(u), "iptv": links.iptv_key(u)}
        for u, a in found.items()
    }


hosting.accounts = everyone
links = login.Links(DATA / "links.json", password_mark, lambda: [config["username"].lower(), *accounts.items])
library.file_key = links.file_key
jellyfins = jellyfin.Jellyfins(
    DATA / "jellyfin.json",
    lambda: config["username"].lower(),
    lambda name: name == config["username"].lower() or accounts.exists(name),
    hosting.upload_soon,
    log,
)
hosting.shared = jellyfins.snapshot
hosting.local = iptv.for_hosting
hosting.take_over = jellyfins.take_over
streams = Streams(lambda: dict(config), log)
songs = Music(DATA, SITE, lambda: dict(config), log)
books = Books(DATA, SITE, lambda: dict(config), log)
invites = Invites(DATA / "invites.json")
hosting.invites = invites.marks
places = Places(DATA / "places.json")
rooms = Rooms(log)


def is_here(title, year, kind):
    for item in (i for part in recent() for i in part):
        years = not year or not item["year"] or abs(item["year"] - year) <= 1
        same_kind = (item["season"] is None) == (kind == "movie")
        if same_kind and years and plain(item["title"]) == plain(title):
            return True
    return False


wishes = Wishes(DATA / "wishes.json", is_here)


def nothing_to_do():
    return not converter.busy() and not streams.busy()


def look_for_intros():
    # listening to episodes takes work, so only while nothing else is going on
    while True:
        time.sleep(20)
        try:
            while config["find_intros"] and nothing_to_do() and intros.find_next(seasons()):
                pass
        except Exception as error:
            log("Could not look for intros", "warning", error, simple=False)


def sign_up(mark, name, password="", secret=None):
    # mark is the scrambled invite code
    if name.lower() == config["username"].lower():
        raise ValueError(f"There is already an account called {name}")
    friend = invites.use(mark, name, lambda: accounts.add(name, password, secret))
    log(f"{name} made an account with an invite code", "people", f"Invited by {friend}" if friend else "")
    hosting.upload_soon()


# never add paths or programs here, that would let the website run anything
ADMIN_ACTIONS = {
    "status",
    "logs",
    "logs_clear",
    "sources",
    "library",
    "titles",
    "convert",
    "cancel",
    "clear",
    "add_subs",
    "rename",
    "delete",
    "poster_search",
    "poster_set",
    "poster_retry",
    "anime_set",
    "accounts",
    "account_add",
    "account_password",
    "account_remove",
    "account_signout",
    "account_convert",
    "invites",
    "invite_make",
    "invite_decline",
    "invite_remove",
    "wishes",
    "wish_decide",
    "wish_remove",
    "iptv",
    "jellyfins",
    "settings",
    "save",
}


ADMIN_SETTINGS = {
    "site_name",
    "auto_convert",
    "settle_minutes",
    "audio_language",
    "crf",
    "max_mbps",
    "use_gpu",
    "parallel",
    "show_pending",
    "show_external",
    "show_jellyfin",
    "transcode",
    "max_streams",
    "delete_days",
    "convert_ahead",
    "find_intros",
    "open_links",
}


LOG_KINDS = {"watching": "watch", "listening to": "listen", "reading": "read"}


class Viewers:
    # who is watching, listening to or reading what on the website, for the log
    def __init__(self):
        self.items, self.lock = {}, threading.Lock()
        threading.Thread(target=self._clean, daemon=True).start()

    def seen(self, user, viewer, name, stopped, doing="watching"):
        key = (user, viewer)
        with self.lock:
            old = self.items.get(key)
            if old and (stopped or old["name"] != name):
                self._gone(key, quiet=doing != "watching" and not stopped)  # the next song says enough
            if stopped:
                return
            if key not in self.items:
                self.items[key] = {"name": name, "since": time.time(), "doing": doing}
                log(f"{user} is {doing} {name}", LOG_KINDS[doing])
            self.items[key]["last"] = time.time()

    def has(self, name):
        return any(i["name"] == name for i in list(self.items.values()))

    def _gone(self, key, quiet=False):
        item = self.items.pop(key)
        if quiet:
            return
        log(
            f"{key[0]} stopped {item['doing']} {item['name']}",
            LOG_KINDS[item["doing"]],
            f"Was open for {spent(item['since'])}",
        )

    def _clean(self):
        while True:
            time.sleep(5)
            with self.lock:
                for key in [k for k, i in self.items.items() if time.time() - i["last"] > 60]:
                    self._gone(key)


viewers = Viewers()


class WebActions:
    def __init__(self, api):
        self.api = api

    last_scan = last_jellyfin = 0

    def rescan(self):
        if time.time() - self.last_scan > 3:
            self.last_scan = time.time()
            refresh()
            lookup.set()
            songs.wake.set()
            books.wake.set()
            if time.time() - self.last_jellyfin > 60:
                self.last_jellyfin = time.time()
                jellyfins.wake.set()

    def is_admin(self, user):
        return bool(user) and user == config["username"].lower()

    def admin_page(self):
        return control_page(remote=True)

    def admin(self, name, data):
        if name not in ADMIN_ACTIONS:
            raise ValueError("This can only be done in the app on the PC")
        if name == "save":
            data = {k: v for k, v in data.items() if k in ADMIN_SETTINGS}
        result = self.api(name, data)
        if name == "settings":
            result = {k: v for k, v in result.items() if k in ADMIN_SETTINGS}
        return result

    def allowed(self, user):
        return user == config["username"].lower() or accounts.can_convert(user)

    def status(self, user):
        jobs = {}
        for job in list(converter.jobs):
            jobs[media.file_id(job["path"])] = {
                "state": job["state"],
                "stage": job["stage"],
                "progress": job["progress"],
            }
        return {
            "canConvert": self.allowed(user),
            "jobs": jobs,
            "external": config["show_external"],
            "transcode": config["transcode"],
            "jellyfin": config["show_jellyfin"],
            "music": bool(config["music_dir"]) or config["show_jellyfin"] and jellyfins.has_music(user),
            "books": bool(config["books_dir"]),
            "admin": self.is_admin(user),
            "user": user,
            "places": places.mark(user),
            "rooms": self._rooms(user),
        }

    def _title(self, wanted, user):
        # empty when it is not there, or not for this user. The address of a file changes when it is
        # converted, so people who watch together go by the episode. Same as placeKey() on the page.
        def name(i):
            number = i["file"] if i["episode"] is None else i["episode"]
            return i["key"] if i["season"] is None else f"{i['key']}|{i['season']}|{number}"

        items = [i for part in recent() for i in part if name(i) == wanted]
        if not items and config["show_jellyfin"]:
            items = [found[1] for found in [jellyfins.find(wanted, user)] if found]
        if not items:
            return ""
        i = items[0]
        number = f" S{i['season']:02}E{i['episode']:02}" if i["season"] is not None and i["episode"] else ""
        return i["title"] + number

    def _rooms(self, user):
        found = []
        for room in rooms.open_rooms():
            title = self._title(room["file"], user)
            if title:
                found.append({"id": room["id"], "people": room["people"], "title": title})
        return found

    def places(self, user, sent=None):
        return places.of(user) if sent is None else places.merge(user, sent["places"])

    def wishes(self, user, do, data):
        text = {k: str(data.get(k, "")) for k in ("q", "title", "year", "kind", "poster", "id")}
        if do == "search":
            query = text["q"].strip()[:80]
            return posters.suggest(query, "tv" if text["kind"] == "tv" else "movie") if query else []
        if do == "add":
            wishes.add(user, text["title"], text["year"], text["kind"], text["poster"])
            log(f"{user} requested {text['title'][:120]}", "people")
        if do == "remove":
            wishes.remove(text["id"], user)
        return wishes.of(user)

    def together(self, user, wanted, do, data):
        viewer = str(data.get("viewer", ""))[:40]
        file = str(data.get("file", ""))
        if file and not self._title(file, user):
            raise LookupError("This video is not here anymore")
        at, playing = min(max(0.0, float(data.get("at", 0))), 1e6), data.get("playing") is True
        if wanted == "start":
            title = self._title(file, user)
            if not title:
                raise LookupError("This video is not here anymore")
            private = jellyfins.find(file, user)  # what is in someone's jellyfin stays between them
            log(f"{user} started a watch party", "watch", "" if private else title, simple=False)
            return rooms.start(user, viewer, file, at, playing)
        if do == "leave":
            rooms.leave(wanted, viewer)
            return {}
        if not self._title(rooms.file(wanted), user):
            raise LookupError("This video is not shared with you")
        if do == "join":
            return rooms.join(wanted, user, viewer)
        if do == "ready":
            return rooms.ready(wanted, viewer, data.get("mark"))
        if do == "settle":
            return rooms.settle(wanted, viewer, at)
        if do == "set":
            return rooms.update(wanted, viewer, at, playing, file)
        have = str(data.get("have", ""))
        return rooms.wait(wanted, viewer, int(have) if have.isdigit() else 0)

    def external(self, query):
        if not config["show_external"]:
            raise ValueError("The external tab is turned off")
        if "id" in query:
            return external.item(query.get("source", ""), query["id"])
        found = external.search(
            query.get("q", "")[:60], query.get("kind", ""), query.get("source", ""), query.get("next", "")
        )
        for error in found.pop("errors"):
            log("An external source did not answer", "warning", error, simple=False)
        return found

    def direct_link(self, url):
        return library.with_key(url)

    def opened(self, uri):
        # caddy asks before it sends a video
        name = urllib.parse.unquote(uri.split("?")[0])
        if name.startswith("/original/"):
            parts = name[len("/original/") :].split("/")
            self.watching(str(Path(config["source_dir"]).joinpath(*parts)))
        elif name.lower().endswith(".mp4"):
            if mark_opened(name[1:]):
                # the website says itself who is watching, give it a moment to do so
                threading.Timer(4, self._log_opened, [name[1:]]).start()
            self.watching(origins.get(name[1:]))

    def _log_opened(self, name):
        log(f"Opened {name}", "watch", simple=not viewers.has(name))

    def playing(self, user, data):
        # the website tells what is on the screen, also while it is paused
        wanted, viewer = str(data.get("id", "")), str(data.get("viewer", ""))[:40]
        name = next((i["file"] for part in recent() for i in part if i["url"] == wanted), "")
        if not name and jellyfins.find(wanted, user):
            name = "a Jellyfin video"  # what is in someone's jellyfin stays between them
        song = "" if name else songs.name_of(wanted)
        if not song and not name and jellyfins.find_song(wanted, user):
            song = "music from a Jellyfin"
        book = "" if name or song else books.name_of(wanted)
        if name or song or book:
            doing = "reading" if book else "listening to" if song else "watching"
            viewers.seen(user, viewer, name or song or book, data.get("state") == "stop", doing)
        streams.stay(str(data.get("stream", "")))

    noticed = {}

    def watching(self, path):
        if not path or int(config["convert_ahead"]) <= 0 or time.time() - self.noticed.get(path, 0) < 300:
            return
        self.noticed[path] = time.time()
        threading.Thread(target=convert_next, args=(path, streams.playing), daemon=True).start()

    def jellyfin_file(self, wanted, user):
        found = jellyfins.find(wanted, user) if config["show_jellyfin"] else None
        if not found:
            raise LookupError("This file is not available")
        return found

    def jellyfin_song(self, wanted, user, what):
        find = jellyfins.find_song if what == "song" else jellyfins.find_cover
        found = find(wanted, user) if config["show_jellyfin"] else None
        if not found:
            raise LookupError("This song is not available")
        return found

    def jellyfin_music(self, user):
        return jellyfins.music(user) if config["show_jellyfin"] else {"servers": [], "songs": []}

    def jellyfin_open(self, found, what, span):
        return jellyfins.open(found, what, span)

    def jellyfin_inside(self, secret, code):
        return jellyfins.by_internal(secret, code)

    def jellyfin_action(self, user, name, data):
        if not config["show_jellyfin"]:
            raise ValueError("Jellyfin sharing is turned off")
        if name == "add":
            values = [str(data.get(k, "")) for k in ("address", "username", "password", "access", "people")]
            links = (str(data.get("direct", "off")), str(data.get("convert", "host")))
            jellyfins.add(user, *values, *links)
            log(f"{user} added a Jellyfin", "people")
        elif name == "share":
            rule = (str(data.get(k, "")) for k in ("access", "people", "direct", "convert"))
            jellyfins.share(user, data["id"], *rule, data.get("iptv") is not False)
        elif name == "remove":
            jellyfins.remove(user, data["id"])
            log(f"{user} removed a Jellyfin", "people")
        else:
            raise ValueError("Unknown action")
        return self.jellyfin(user)

    def jellyfin_mark(self, user):
        return jellyfins.mark(user) if config["show_jellyfin"] else "off"

    def jellyfin(self, user):
        return jellyfins.catalogue(user) if config["show_jellyfin"] else {"servers": [], "items": []}

    def _original(self, wanted, user):
        if config["show_jellyfin"] and config["transcode"] and jellyfins.find(wanted, user):
            return f"http://127.0.0.1:{LOGIN_PORT}/jellyfin/{jellyfins.internal(wanted)}"
        path = origins.by_id(wanted, config["source_dir"]) if config["transcode"] else ""
        if not path:
            raise LookupError("This file is not available")
        return path

    def stream_details(self, wanted, user):
        return streams.details(self._original(wanted, user))

    def hosted_link(self, wanted, user):
        found = jellyfins.find(wanted, user) if config["show_jellyfin"] else None
        if not found or found[0]["direct"] == "off":
            return ""
        direct = jellyfin.plays_directly(found[1])
        if not direct and found[0]["direct"] != "all":
            return ""
        return hosting.play_link(found[0]["id"], wanted, user, "mp4" if direct else "m3u8")

    def link_name(self, wanted, user):
        if config["show_jellyfin"] and jellyfins.find_song(wanted, user):
            return "song"
        # an mp4 that plays everywhere is sent as it is
        found = jellyfins.find(wanted, user) if config["show_jellyfin"] else None
        if found and jellyfin.plays_directly(found[1]):
            return "video.mp4"
        if not found or found[0]["convert"] == "host":
            self._original(wanted, user)
        return "index.m3u8"

    def has_room(self):
        return config["transcode"] and streams.has_room()

    def _index(self, wanted, viewer, user, only, parts):
        # the owner of a jellyfin chooses who converts, and who is tried first
        found = jellyfins.find(wanted, user) if config["show_jellyfin"] else None
        order = jellyfin.CONVERTERS[found[0]["convert"]] if found else ("host",)
        order = [w for w in order if only in ("", w) and (w != "host" or config["transcode"])]
        for who in order:
            last = who == order[-1]
            if who == "jellyfin" and (last or jellyfins.answers(found[0])):
                log("Playing a Jellyfin video", "watch", "Converted by that Jellyfin", simple=not only)
                return jellyfins.converting(found, parts)
            if who == "host":
                path = self._original(wanted, user)
                if last or streams.has_room(path):
                    return streams.playlist(path, viewer)
        raise LookupError("Nobody can convert this")

    def stream(self, wanted, name, viewer, user, only="", parts=""):
        # returns the content and its type, empty when the video has ended
        if name == "index.m3u8":
            return self._index(wanted, viewer, user, only, parts).encode(), "application/vnd.apple.mpegurl"
        path = self._original(wanted, user)
        if name == "stop":
            streams.stop(path, viewer)
            return b"ok", "text/plain"
        if not path.startswith("http://"):
            self.watching(path)
        m = re.fullmatch(r"(init|\d{1,5})\.(m4s|ts)", name)
        if not m:
            raise LookupError("Not found")
        first = m[1] == "init"
        stream = streams.get(path, m[2], viewer, 0 if first else int(m[1]))
        data = stream.init() if first else stream.part(int(m[1]))
        if stream.failed:
            raise RuntimeError("The original could not be played")
        return data, "video/mp4" if m[2] == "m4s" else "video/mp2t"

    def iptv_poster(self, name):
        file = SITE / "posters" / name
        return file.read_bytes() if re.fullmatch(r"[0-9a-f]{16}\.(jpg|png|webp)", name) else b""

    def iptv(self, base, user, key):
        shared = jellyfins.for_iptv(user) if config["show_jellyfin"] else []
        return iptv.Playlist(base, user, key, shared)

    def book(self, wanted, part):
        return books.part(wanted, part) if part else books.parts(wanted)

    def invite(self, user, asks):
        if asks and self.is_admin(user):
            invites.make(user)
            hosting.upload_soon()
        elif asks and invites.ask(user):
            log(f"{user} asked for an invite code for a friend", "people")
        return {**invites.of(user), "site": share_address()}

    def invited(self, mark):
        return invites.valid(mark)

    def sign_up(self, mark, name, password):
        sign_up(mark, name, password)

    def convert(self, user, ids):
        paths = [
            f["path"]
            for f in scan()
            if not f["converted"] and not f["download"] and media.file_id(f["path"]) in ids
        ]
        start_converting(paths)
        log(f"{user} started {len(paths)} conversion(s) from the web page", "people")

    def cancel(self, user, ids):
        for job in list(converter.jobs):
            if media.file_id(job["path"]) in ids and job["state"] in ("queued", "running"):
                log(f"{user} cancelled a conversion from the web page", "people")
                converter.cancel(job["id"])
