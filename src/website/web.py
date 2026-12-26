import re
import threading
import time
import urllib.parse
from pathlib import Path

from website import hosting
from video import library
from website import login
from video import media
from video.library import (
    convert_next,
    converter,
    intros,
    lookup,
    mark_opened,
    origins,
    recent,
    refresh,
    scan,
    seasons,
    start_converting,
)
from website.places import Places
from core.pluginhost import host
from core.settings import DATA, LOGIN_PORT, SITE, config, log
from video.streams import Streams, spent
from core.templates import control_page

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
host.known = lambda name: name == config["username"].lower() or accounts.exists(name)


def jellyfin():
    # what people share from their Jellyfins, None while that plugin is off
    return host.on("jellyfin")


def shared_jellyfins():
    return jellyfin().snapshot() if jellyfin() else {}


def take_over(server):
    if host.get("jellyfin"):
        host.get("jellyfin").take_over(server)


hosting.shared, hosting.take_over = shared_jellyfins, take_over
hosting.local = lambda: host.on("iptv").for_hosting() if host.on("iptv") else []
hosting.invites = lambda: host.on("invites").invites.marks() if host.on("invites") else []


def live():
    # whether originals may be converted while they play
    return host.value("converter", "live", False)


streams = Streams(lambda: {**config, "max_streams": host.value("converter", "max_streams", 1)}, log)
places = Places(DATA / "places.json")


def nothing_to_do():
    return not converter.busy() and not streams.busy()


def look_for_intros():
    # listening to episodes takes work, so only while nothing else is going on
    while True:
        time.sleep(20)
        try:
            while (
                host.value("series", "find_intros", False) and nothing_to_do() and intros.find_next(seasons())
            ):
                pass
        except Exception as error:
            log("Could not look for intros", "warning", error, simple=False)


def sign_up(mark, name, password="", secret=None):
    # mark is the scrambled invite code
    if name.lower() == config["username"].lower():
        raise ValueError(f"There is already an account called {name}")
    if not host.on("invites"):
        raise LookupError("Making an account with a code is turned off.")
    friend = host.on("invites").invites.use(mark, name, lambda: accounts.add(name, password, secret))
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
    "jellyfins",
    "plugins",
    "plugin_toggle",
    "plugin_save",
    "plugin_ask",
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
    "delete_days",
}


LOG_KINDS = {"listening to": "listen", "reading": "read"}  # the rest is "watch"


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
                log(f"{user} is {doing} {name}", LOG_KINDS.get(doing, "watch"))
            self.items[key]["last"] = time.time()

    def has(self, name):
        return any(i["name"] == name for i in list(self.items.values()))

    def _gone(self, key, quiet=False):
        item = self.items.pop(key)
        if quiet:
            return
        log(
            f"{key[0]} stopped {item['doing']} {item['name']}",
            LOG_KINDS.get(item["doing"], "watch"),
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

    last_scan = 0

    def rescan(self):
        if time.time() - self.last_scan > 3:
            self.last_scan = time.time()
            refresh()
            lookup.set()
            host.tell("rescan")

    def is_admin(self, user):
        return bool(user) and user == config["username"].lower()

    def admin_page(self):
        return control_page(remote=True)

    def admin(self, name, data):
        if name not in ADMIN_ACTIONS:
            raise ValueError("This can only be done in the app on the PC")
        if name == "save":
            data = {k: v for k, v in data.items() if k in ADMIN_SETTINGS}
        if name.startswith("plugin"):
            data = {**data, "remote": True}
        result = self.api(name, data)
        if name == "settings":
            result = {k: v for k, v in result.items() if k in ADMIN_SETTINGS}
        return result

    def allowed(self, user):
        if not host.value("converter", "button", False):
            return False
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
            "transcode": live(),
            "tabs": host.tabs(user),
            "admin": self.is_admin(user),
            "user": user,
            "places": places.mark(user),
            "plugins": host.statuses(user),
        }

    @staticmethod
    def _shared(wanted, user):
        # a video in a jellyfin that is shared with this user
        return jellyfin().find(wanted, user) if jellyfin() else None

    def places(self, user, sent=None):
        return places.of(user) if sent is None else places.merge(user, sent["places"])

    def plugin(self, name, request):
        found = host.on(name)
        if not found:
            raise LookupError("This is turned off")
        request.admin = self.is_admin(request.user)
        return found.web(request)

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
        found = ("watching", name) if name else host.ask("playing", wanted, user)
        if found:
            viewers.seen(user, viewer, found[1], data.get("state") == "stop", found[0])
        streams.stay(str(data.get("stream", "")))

    noticed = {}

    def watching(self, path):
        if (
            not path
            or host.value("series", "convert_ahead", 0) <= 0
            or time.time() - self.noticed.get(path, 0) < 300
        ):
            return
        self.noticed[path] = time.time()
        threading.Thread(target=convert_next, args=(path, streams.playing), daemon=True).start()

    def jellyfin_file(self, wanted, user):
        found = self._shared(wanted, user)
        if not found:
            raise LookupError("This file is not available")
        return found

    def jellyfin_song(self, wanted, user, what):
        shared = jellyfin()
        find = shared and (shared.find_song if what == "song" else shared.find_cover)
        found = find(wanted, user) if find else None
        if not found:
            raise LookupError("This song is not available")
        return found

    def jellyfin_music(self, user):
        return jellyfin().music(user) if jellyfin() else {"servers": [], "songs": []}

    def jellyfin_open(self, found, what, span):
        return host.get("jellyfin").open(found, what, span)

    def jellyfin_inside(self, secret, code):
        return jellyfin().by_internal(secret, code) if jellyfin() else None

    def jellyfin_action(self, user, name, data):
        jellyfins = jellyfin()
        if not jellyfins:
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
        return jellyfin().mark(user) if jellyfin() else "off"

    def jellyfin(self, user):
        return jellyfin().catalogue(user) if jellyfin() else {"servers": [], "items": []}

    def _original(self, wanted, user):
        if live() and self._shared(wanted, user):
            return f"http://127.0.0.1:{LOGIN_PORT}/jellyfin/{jellyfin().internal(wanted)}"
        path = origins.by_id(wanted, config["source_dir"]) if live() else ""
        if not path:
            raise LookupError("This file is not available")
        return path

    def stream_details(self, wanted, user):
        return streams.details(self._original(wanted, user))

    def hosted_link(self, wanted, user):
        found = self._shared(wanted, user)
        if not found or found[0]["direct"] == "off":
            return ""
        direct = media.plays_directly(found[1])
        if not direct and found[0]["direct"] != "all":
            return ""
        return hosting.play_link(found[0]["id"], wanted, user, "mp4" if direct else "m3u8")

    def link_name(self, wanted, user):
        if jellyfin() and jellyfin().find_song(wanted, user):
            return "song"
        # an mp4 that plays everywhere is sent as it is
        found = self._shared(wanted, user)
        if found and media.plays_directly(found[1]):
            return "video.mp4"
        if not found or found[0]["convert"] == "host":
            self._original(wanted, user)
        return "index.m3u8"

    def has_room(self):
        return live() and streams.has_room()

    def _index(self, wanted, viewer, user, only, parts):
        # the owner of a jellyfin chooses who converts, and who is tried first
        found, jellyfins = self._shared(wanted, user), jellyfin()
        order = jellyfins.converters[found[0]["convert"]] if found else ("host",)
        order = [w for w in order if only in ("", w) and (w != "host" or live())]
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
        return host.on("iptv").playlist(base, user, key)

    def invited(self, code):
        invites = host.on("invites")
        return bool(invites) and invites.invites.valid(invites.mark(code))

    def sign_up(self, code, name, password):
        sign_up(host.get("invites").mark(code), name, password)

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
