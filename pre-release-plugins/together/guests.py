# The page for people without an account who have an invite link. They only get what their party is watching
# now, and all of it goes through here, so it stops when the party ends or the owner turns this off.
import base64
import hashlib
import html
import http.client
import os
import re
import urllib.parse

from core.plugin_api import (
    Pass,
    Reply,
    account_names,
    app_setting,
    converts_live,
    file_id,
    library_items,
    mark_opened,
    path_of,
    playlist_of,
    plays_directly,
    server_address,
    shown,
    video_link,
)

from .rooms import Restarting

LINK = re.compile(r"/party/([0-9a-f]{10})/([\w-]{20,40})(?:/(.*))?")
PIECE = re.compile(r"live/([0-9a-f]{16})/([0-9a-f]{16})/((?:init|\d{1,5})\.(?:m4s|ts)|index\.m3u8)")
TEXT = "text/plain; charset=utf-8"


def place_of(i):
    # the address of a file changes when it is converted, so people who watch together go by the episode. Same
    # as placeKey() on the page
    number = i["file"] if i["episode"] is None else i["episode"]
    return i["key"] if i["season"] is None else f"{i['key']}|{i['season']}|{number}"


def item_at(place):
    # the best file for it in our own library. What is in someone's Jellyfin is not for guests
    items, pending = library_items()
    ready = items + [i for i in pending if i["source"] and not i["download"]]
    return next((i for i in ready if place_of(i) == place and shown(i)), None)


class Part:
    # a piece of a file, looks like the answer of another server for Pass
    def __init__(self, path, span):
        size = os.path.getsize(path)
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", span or "")
        start, end = 0, size - 1
        if m and m[1]:
            start, end = int(m[1]), min(int(m[2] or end), end)
        elif m and m[2]:
            start = max(0, size - int(m[2]))
        partly = bool(m and (m[1] or m[2]))
        self.status = 416 if partly and start > end else 206 if partly else 200
        self.left = 0 if self.status == 416 else end - start + 1
        self.headers = {
            "Content-Type": "video/mp4",
            "Content-Length": str(self.left),
            "Accept-Ranges": "bytes",
        }
        if partly:
            place = "*" if self.status == 416 else f"{start}-{end}"
            self.headers["Content-Range"] = f"bytes {place}/{size}"
        self.file = open(path, "rb")
        self.file.seek(min(start, size))

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.file.close()

    def getheader(self, name, otherwise=None):
        return self.headers.get(name, otherwise)

    def read(self, most):
        data = self.file.read(min(most, self.left))
        self.left -= len(data)
        return data


class Guests:
    def __init__(self, plugin):
        self.plugin, self.rooms = plugin, plugin.rooms

    def answer(self, request):
        m = LINK.fullmatch(request.path)
        allowed = m and self.plugin.setting("guests") and self.rooms.fits(m[1], m[2])
        if not m or not m[3]:
            return self._page(allowed)
        if not allowed:
            raise LookupError("This watch party has ended")
        try:
            return self._do(m[1], m[3], request)
        except ValueError:
            return Reply(b"Bad request", status=400)
        except Restarting:
            return Reply(status=503)

    def _do(self, room, do, request):
        sent = request.query
        piece = PIECE.fullmatch(do)
        viewer = piece[1] if piece else sent.get("viewer", "")
        if not re.fullmatch(r"[0-9a-f]{16}", viewer):
            raise ValueError("No viewer")
        # never the name of someone with an account, others see those in what happens in a room
        guest = f"guest-{viewer}"
        if do == "join":
            return self._state(self._join(room, guest, sent.get("name", "")), guest)
        if do == "leave":
            self.rooms.leave(room, guest)
            return Reply(status=204)
        self.rooms.check_in(room, guest)
        if piece:
            return self._piece(room, viewer, piece[2], piece[3])
        if do == "video":
            return self._video(room, guest, sent.get("file", ""), request.span)
        if do == "subtitles":
            return self._subtitles(room, sent.get("file", ""), int(sent.get("number", "")))
        if do == "news":
            state = self.rooms.wait(room, guest, int(sent.get("have", "0")))
        elif do == "ready":
            state = self.rooms.ready(room, guest, int(sent.get("mark", "")))
        elif do in ("set", "settle"):
            at = float(sent.get("at", ""))
            if not 0 <= at <= 1e6:
                raise ValueError("No such place")
            if do == "set":
                state = self.rooms.update(room, guest, at, sent.get("playing") == "true")
            else:
                state = self.rooms.settle(room, guest, at)
        else:
            raise LookupError("Not found")
        return self._state(state, guest)

    def _join(self, room, guest, name):
        name = " ".join("".join(c for c in name if c.isprintable()).split())[:20]
        if not name:
            raise ValueError("No name")
        state, new = self.rooms.join_guest(room, f"{name} (Guest)", guest)
        if new:
            self.plugin.log(f"{name} joined a watch party with an invite link", "people")
        return state

    def _state(self, state, guest):
        # only what the page needs, not who did it or how files are called here
        item = item_at(state["file"])
        about = {k: state[k] for k in ("at", "playing", "held", "mark", "note", "people", "count")}
        about["mine"] = state["by"] == guest
        about.update(title="", video="", live=False, subtitles=[], problem="")
        path = path_of(item) if item else ""
        if not path or not os.path.isfile(path):
            return {**about, "problem": "This video can only be watched with an account."}
        number = f" S{item['season']:02}E{item['episode']:02}" if item["season"] is not None else ""
        about["title"] = item["title"] + (number if item["episode"] else "")
        about["live"] = not item["converted"] and not plays_directly(item)
        if about["live"] and not converts_live():
            return {**about, "problem": "This video has to be converted before guests can watch it."}
        about["video"] = file_id(path)
        about["subtitles"] = [s["label"] for s in item["subs"]] if item["converted"] else []
        return about

    def _current(self, room, code):
        item = item_at(self.rooms.file(room))
        path = path_of(item) if item else ""
        if not path or file_id(path) != code or not os.path.isfile(path):
            raise LookupError("The party watches something else now")
        return item, path

    def _video(self, room, guest, code, span):
        item, path = self._current(room, code)
        if not item["converted"] and not plays_directly(item):
            raise LookupError("This one is converted while it plays")
        mark_opened(item)

        def allowed():
            if not self.plugin.setting("guests"):
                raise LookupError("Not for guests anymore")
            self.rooms.check_in(room, guest)
            self._current(room, code)

        return Pass(Part(path, span), "video/mp4", allowed=allowed)

    def _subtitles(self, room, code, number):
        item, path = self._current(room, code)
        subs = item["subs"] if item["converted"] else []
        if not 0 <= number < len(subs):
            raise LookupError("Not found")
        # they are next to the video
        name = urllib.parse.unquote(subs[number]["url"].partition("?")[0]).rpartition("/")[2]
        try:
            with open(os.path.join(os.path.dirname(path), name), "rb") as file:
                return Reply(file.read(5_000_000), TEXT)
        except OSError:
            raise LookupError("Not found") from None

    def _piece(self, room, viewer, code, name):
        # the app makes these. Its link works for a week, so it stays here
        item, path = self._current(room, code)
        if item["converted"] or not converts_live():
            raise LookupError("Not found")
        if name == "index.m3u8":
            return Reply(playlist_of([(path, "")], viewer).encode(), "application/vnd.apple.mpegurl")
        link = video_link(item["url"], account_names()[0].lower(), self.plugin)
        address = link.rpartition("/")[0] + f"/{name}?v=guest-{viewer}"
        connection = http.client.HTTPConnection(server_address().partition("//")[2], timeout=60)
        try:
            connection.request("GET", address)
            response = connection.getresponse()
            data, status = response.read(), response.status
        except (OSError, http.client.HTTPException):
            data, status = b"", 503
        finally:
            connection.close()
        kind = "video/mp4" if name.endswith("m4s") else "video/mp2t"
        return Reply(data if status == 200 else b"", kind if status == 200 else TEXT, status=status)

    def _page(self, allowed):
        page = (self.plugin.folder / "guest.html").read_text("utf-8")
        page = page.replace("{{name}}", html.escape(app_setting("site_name")))
        page = page.replace("{{ended}}", "" if allowed else "ended")
        script = re.search(r"<script>(.*?)</script>", page, re.S)[1]
        known = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        rules = (
            f"default-src 'none'; script-src 'sha256-{known}'; style-src 'unsafe-inline'; "
            "media-src 'self' blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        headers = {"Content-Security-Policy": rules, "Referrer-Policy": "no-referrer"}
        return Reply(page.encode(), "text/html; charset=utf-8", headers, 200 if allowed else 404)
