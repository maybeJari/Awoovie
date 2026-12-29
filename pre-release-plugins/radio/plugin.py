import json
import re
import threading
import urllib.request

from core.plugin_api import Plugin, read_json, write_json

MOST = 200  # stations one person can keep
SERVERS = ["de1.api.radio-browser.info", "fi1.api.radio-browser.info"]
AGENT = "Awoovie (personal media library)"
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Radio(Plugin):
    # the page finds and plays the stations by itself, so it can go on without this PC. This keeps the ones
    # people like, and knows the names for the log
    def setup(self):
        self.lock, self.names = threading.Lock(), {}
        self.file = self.data / "stations.json"
        self.kept = read_json(self.file, {})

    def web(self, request):
        if request.path == "mine":
            with self.lock:
                kept = self.kept.get(request.user.lower(), [])
                return {"user": request.user, "ids": [s["id"] for s in kept]}
        wanted = str((request.body or {}).get("id", ""))
        if request.path not in ("keep", "played") or not UUID.fullmatch(wanted):
            raise LookupError("Not found")
        if request.path == "keep":
            self._keep(request.user, wanted, bool(request.body.get("on")))
        else:
            self._played(wanted)
        return {}

    def _keep(self, user, wanted, on):
        with self.lock:
            kept = [s for s in self.kept.get(user.lower(), []) if s["id"] != wanted]
            if on and len(kept) >= MOST:
                raise ValueError(f"You can keep {MOST} stations")
            self.kept[user.lower()] = kept + ([{"id": wanted}] if on else [])
            write_json(self.file, self.kept)

    def _played(self, wanted):
        # the directory asks for this, it is how it knows what is popular. Its answer has the name
        for server in SERVERS:
            address = f"https://{server}/json/url/{wanted}"
            request = urllib.request.Request(address, headers={"User-Agent": AGENT})
            try:
                with urllib.request.urlopen(request, timeout=8) as response:
                    name = json.loads(response.read(100_000)).get("name")
                break
            except (OSError, ValueError):
                continue
        else:
            return
        if len(self.names) > 5000:
            self.names.clear()
        self.names[wanted] = re.sub(r"\s+", " ", str(name or "a radio station")).strip()[:100]

    def playing(self, wanted, user):
        kind, _, station = wanted.partition(":")
        name = self.names.get(station) if kind == "radio" else None
        return ("listening to", name) if name else None

    def account_removed(self, user):
        with self.lock:
            if self.kept.pop(user.lower(), None) is not None:
                write_json(self.file, self.kept)

    def account_renamed(self, old, new):
        with self.lock:
            if old.lower() in self.kept:
                self.kept[new.lower()] = self.kept.pop(old.lower())
                write_json(self.file, self.kept)
