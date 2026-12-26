from website import hosting
from core.pluginhost import Plugin
from core.settings import config

from .playlist import Playlist, local_items


class Iptv(Plugin):
    # the lists TV apps ask for. login.py checks who asks, this has what they see
    def _live(self):
        return self.host.value("converter", "live", False)

    def playlist(self, base, user, key):
        jellyfin = self.host.on("jellyfin")
        return Playlist(base, user, key, jellyfin.for_iptv(user) if jellyfin else [], self._live())

    def for_hosting(self):
        # what the hosted website has to know to list our own files
        keys = ("title", "year", "season", "episode", "file", "url", "added", "poster", "key", "ending")
        return [{k: i[k] for k in keys} for i in local_items(self._live())]

    def web(self, request):
        from website import web

        return {"user": request.user, "key": web.links.iptv_key(request.user)}

    def app(self, do, data):
        from website import web
        from website.services import local_address, share_address, website

        names = [config["username"], *(a["name"] for _, a in sorted(web.accounts.items.items()))]
        addresses = [
            ("From Anywhere" if config["tunnel_mode"] != "off" else "This PC Only", website()),
            ("Also While This PC Is Off", share_address() if hosting.hosted() else ""),
            ("At Home", local_address()),
        ]
        return {
            "accounts": [
                {"name": n, "user": n.lower(), "key": web.links.iptv_key(n.lower())} for n in names if n
            ],
            "addresses": [{"label": label, "url": url} for label, url in addresses if url],
        }
