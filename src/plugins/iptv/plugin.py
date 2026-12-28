import re

from core.plugin_api import (
    Plugin,
    Redirect,
    Reply,
    account_names,
    app_key,
    app_key_fits,
    app_setting,
    converts_live,
    file_link,
    has_hosting,
    home_address,
    poster_file,
    share_address,
    video_link,
    website_address,
)

from .playlist import Playlist, local_items

NO_GUIDE = b'<?xml version="1.0" encoding="utf-8"?><tv></tv>'


class Iptv(Plugin):
    # the lists TV apps ask for. They can't use the sign-in page, so they have a key in the address
    outside = ("/iptv/", "/movie/", "/series/", "/get.php", "/player_api.php", "/xmltv.php")
    opens_files = True

    def visit(self, request):
        path, query = request.path, request.query
        m = re.fullmatch(r"/(iptv|movie|series)/([\w.-]+)/(\w+)/([\w./-]+)", path)
        user, key = m.group(2, 3) if m else (query.get("username", ""), query.get("password", ""))
        user = user.lower()
        if not app_key_fits(user, key):
            return {"user_info": {"auth": 0}} if path == "/player_api.php" else Reply(status=403)
        if m and m[1] == "iptv" and "/" in m[4]:
            return self._poster(*m[4].split("/", 1), user)
        shelves = self.host.ask("shelves", user) or []
        playlist = Playlist(request.base, user, key, shelves, converts_live())
        if path == "/get.php" or m and m[4] == "list.m3u":
            return Reply(playlist.m3u().encode(), "audio/x-mpegurl; charset=utf-8")
        if path == "/player_api.php":
            return playlist.answer(query)
        if path == "/xmltv.php":
            return Reply(NO_GUIDE, "application/xml")
        wanted = m[4].split(".")[0] if m else ""
        item = playlist.find(int(wanted)) if wanted.isdigit() else None
        if not item:
            raise LookupError("Not found")
        if item["converted"]:
            return Redirect("/" + file_link(item))
        return Redirect(video_link(item["source"]["id"], user, self))

    def _poster(self, place, name, user):
        if place == "posters":
            image = poster_file(name)
            kept = {"Cache-Control": "public, max-age=86400"}
            return Reply(image, "image/jpeg", kept) if image else Reply(status=404)
        shared = place == "jellyfin" and re.fullmatch(r"([0-9a-f]{16})\.jpg", name)
        found = shared and self.host.ask("video", shared[1], user)
        if not found:
            raise LookupError("Not found")
        return found.file("poster")

    def for_hosting(self):
        # what the hosted website has to know to list our own files
        keys = ("title", "year", "season", "episode", "file", "url", "added", "poster", "key", "ending")
        return [{k: i[k] for k in keys} for i in local_items(converts_live())]

    def web(self, request):
        return {"user": request.user, "key": app_key(request.user)}

    def app(self, do, data):
        addresses = [
            ("From Anywhere" if app_setting("tunnel_mode") != "off" else "This PC Only", website_address()),
            ("Also While This PC Is Off", share_address() if has_hosting() else ""),
            ("At Home", home_address()),
        ]
        return {
            "accounts": [{"name": n, "user": n.lower(), "key": app_key(n.lower())} for n in account_names()],
            "addresses": [{"label": label, "url": url} for label, url in addresses if url],
        }
