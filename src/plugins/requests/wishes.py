import re
import secrets
import threading
import time

from video import media
from video.posters import plain

MOST = 30  # waiting requests per account
# only pictures from our own search, another address could be there to see who looks at it
POSTERS = re.compile(
    r"https://(image\.tmdb\.org|static\.tvmaze\.com|upload\.wikimedia\.org|[\w.-]+\.mzstatic\.com)/[^\s\"<>]+"
)


class Wishes:
    # movies and series people would like to have here
    def __init__(self, file, here):
        self.file, self.here, self.lock = file, here, threading.Lock()
        self.items = media.read_json(file, [])

    def _save(self, items):
        self.items = items
        media.write_json(self.file, items)

    @staticmethod
    def _same(wish, title, year, kind):
        years = wish["year"] == year or not wish["year"] or not year
        return wish["kind"] == kind and plain(wish["title"]) == plain(title) and years

    def add(self, user, title, year, kind, poster):
        title = " ".join(title.split())[:120]
        year = int(year) if str(year).isdigit() and 1880 < int(year) < 2100 else 0
        if not title or kind not in ("movie", "tv"):
            raise ValueError("Type a title first")
        if self.here(title, year, kind):
            raise ValueError("This is here already")
        with self.lock:
            old = next((w for w in self.items if self._same(w, title, year, kind)), None)
            if old and user in old["people"]:
                raise ValueError("You have requested this already")
            if old:
                # everyone who wants it is on the same request
                new = {**old, "people": [*old["people"], user]}
                return self._save([new if w is old else w for w in self.items])
            mine = [w for w in self.items if user in w["people"] and w["state"] == "waiting"]
            if len(mine) >= MOST:
                raise ValueError("You have many requests waiting already")
            wish = {
                "id": secrets.token_hex(6),
                "title": title,
                "year": year,
                "kind": kind,
                "poster": poster if len(poster) < 500 and POSTERS.fullmatch(poster) else "",
                "people": [user],
                "at": int(time.time()),
                "state": "waiting",
            }
            self._save([*self.items, wish])

    def _shown(self, wish):
        here = self.here(wish["title"], wish["year"], wish["kind"])
        return {**wish, "state": "here" if here else wish["state"]}

    def of(self, user):
        mine = [self._shown(w) for w in self.items if user in w["people"]]
        return [{k: v for k, v in w.items() if k != "people"} for w in mine[::-1]]

    def overview(self):
        order = {"waiting": 0, "approved": 1, "here": 2, "declined": 3}
        return sorted((self._shown(w) for w in self.items[::-1]), key=lambda w: order[w["state"]])

    def waiting(self):
        return sum(w["state"] == "waiting" for w in self.items)

    def decide(self, wanted, approved):
        with self.lock:
            wish = next((w for w in self.items if w["id"] == wanted), None)
            if not wish:
                raise ValueError("That request is not there anymore")
            new = {**wish, "state": "approved" if approved else "declined"}
            self._save([new if w is wish else w for w in self.items])
            return wish["title"]

    def remove(self, wanted, user=None):
        # a user only takes back their own part, the admin removes it for everyone
        with self.lock:
            left = []
            for w in self.items:
                if w["id"] == wanted or not wanted:
                    w = {**w, "people": [p for p in w["people"] if user and p != user]}
                left += [w] if w["people"] else []
            self._save(left)
