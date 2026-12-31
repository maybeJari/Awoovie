# The library of a server that is too big to read every file of. Only its titles are read, the episodes of a
# series and the details of a movie when someone opens it.
import json
import os
import shutil
import threading
import time

from core.plugin_api import DATA, file_id, read_json, write_json

BIG = 8000  # movies and episodes, a server with more only gets its titles read
MOST_TITLES = 400_000
FULL, NEWEST = 6 * 3600, 3600  # seconds between reading all titles, and only the newest ones
OPENED = 10_000  # videos of opened titles that are remembered
FRESH = 3600  # an opened title is read again after this
FORMAT = 5  # raised when the titles have to be read again after an update
FOLDER = DATA / "big-libraries"


def is_korean(raw):
    # some servers know the language it was made in, others only the countries
    language = raw.get("OriginalLanguage")
    if language:
        return language.lower() in ("ko", "kor")
    places = raw.get("ProductionLocations") or [""]
    return places[0] == "KR" or "korea" in places[0].lower() and "north" not in places[0].lower()


def title_row(raw, anime, added, watched):
    # what the cards and filters of the website need, as short as possible
    genres, series = raw.get("Genres") or [], raw["Type"] == "Series"
    seasons = raw.get("SeasonCount") or raw.get("ChildCount") or 0
    episodes = raw.get("RecursiveItemCount") or 0
    if raw.get("SeasonCount"):
        # a Silo has the seasons there as well, but it says how many episodes this account has not seen
        left = (raw.get("UserData") or {}).get("UnplayedItemCount") or 0
        episodes = left + watched.get(raw["Id"], 0)
    return [
        raw["Id"],
        raw.get("Name") or "Untitled",
        raw.get("ProductionYear") or 0,
        1 if series else 0,
        genres,
        1 if raw["Id"] in anime or "Anime" in genres else 0,
        added,
        episodes if series else 1,
        seasons if series else 0,
        1 if is_korean(raw) else 0,
    ]


class BigLibrary:
    def __init__(self, server_id):
        self.folder = FOLDER / server_id
        self.lock = threading.Lock()
        self.rows, self.text, self.version = {}, b"", ""
        self.done = False  # whether all titles were read once
        self.read = self.looked = 0  # when it read all of them, and the newest
        self.items, self.titles = {}, {}  # the videos of opened titles, and [when, codes] of each title
        self.hosted = None  # (when, text) as the hosted website has it

    def load(self):
        # what is left from before a restart
        about = read_json(self.folder / "about.json", {})
        try:
            self.text = (self.folder / "titles.txt").read_bytes()
            self.rows = {row[0]: row for row in map(json.loads, self.text.splitlines())}
        except (OSError, ValueError, IndexError, TypeError):
            self.text, self.rows, about = b"", {}, {}
        self.done, self.read = bool(about.get("done")), about.get("read", 0)
        if about.get("format") != FORMAT:
            self.done, self.read = False, 0
        self.looked, self.version = self.read, about.get("version", "")
        for file in self.folder.glob("t-*.json"):
            found = read_json(file, {})
            if found.get("items"):
                self._remember(found["title"], found["items"], file.stat().st_mtime)
        return self

    def publish(self, rows, done, read=0):
        # one title on every line, the website and the hosted one get it as it is
        lines = [json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows.values()]
        text = "\n".join(lines).encode()
        self.folder.mkdir(parents=True, exist_ok=True)
        if text != self.text:
            temp = self.folder / "titles.tmp"
            temp.write_bytes(text)
            os.replace(temp, self.folder / "titles.txt")
            self.version = file_id(f"{time.time_ns()}")
        self.rows, self.text, self.done = dict(rows), text, done
        self.read = read or self.read
        write_json(
            self.folder / "about.json",
            {"done": done, "read": self.read, "version": self.version, "format": FORMAT},
        )

    def for_hosting(self):
        # it is a big file to upload, once a day is enough
        if self.done and (not self.hosted or time.time() - self.hosted[0] > 86400):
            self.hosted = (time.time(), self.text)
        return self.hosted[1] if self.hosted else None

    def _file(self, title):
        return self.folder / f"t-{file_id(title)}.json"

    def _remember(self, title, items, when):
        with self.lock:
            for code in self.titles.get(title, (0, ()))[1]:
                self.items.pop(code, None)
            self.items.update({item["url"]: item for item in items})
            self.titles[title] = [when, [item["url"] for item in items]]

    def keep(self, title, items):
        self._remember(title, items, time.time())
        self.folder.mkdir(parents=True, exist_ok=True)
        write_json(self._file(title), {"title": title, "items": items})
        # the ones that were opened longest ago make room
        with self.lock:
            for old, (_, codes) in sorted(self.titles.items(), key=lambda t: t[1][0]):
                if len(self.items) <= OPENED or old == title:
                    break
                for code in codes:
                    self.items.pop(code, None)
                del self.titles[old]
                self._file(old).unlink(missing_ok=True)

    def opened(self, title):
        # its videos and whether they were read lately, None when nobody has opened it yet
        with self.lock:
            when, codes = self.titles.get(title, (0, None))
            if codes is None:
                return None, False
            return [self.items[c] for c in codes], time.time() - when < FRESH

    def with_codes(self, codes):
        # every video of the titles that have one of these
        with self.lock:
            titles = {self.items[c]["remote"]["image"] for c in codes if c in self.items}
            return [self.items[c] for t in titles for c in self.titles[t][1]]

    def latest(self, most):
        # the videos of the titles that were opened last
        found = {}
        with self.lock:
            for _, codes in sorted(self.titles.values(), key=lambda t: -t[0]):
                if len(found) + len(codes) <= most:
                    found.update({c: self.items[c] for c in codes})
        return found

    def forget(self):
        shutil.rmtree(self.folder, ignore_errors=True)
