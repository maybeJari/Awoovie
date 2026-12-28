import json
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

from core.plugin_api import DATA, Plugin, app_setting, posters, read_json, refresh_library, write_json

ANILIST = """
query ($search: String) {
  Page(perPage: 10) {
    media(search: $search, type: ANIME) {
      format
      startDate { year }
      title { romaji english }
      synonyms
    }
  }
}
"""


@lru_cache(20_000)
def in_anime_folder(folder, root):
    names = Path(folder).parts[len(Path(root).parts) :]
    return any(re.search(r"\banime\b", n, re.I) for n in names)


class Anime(Plugin):
    # tells anime from other films and series: what the owner said, the folder it is in, or a lookup
    def setup(self):
        self.file, self.posters = DATA / "anime.json", posters
        saved = read_json(self.file, {})
        self.chosen, self.found = saved.get("chosen", {}), saved.get("found", {})
        self.lock, self.later = threading.Lock(), {}

    def _save(self):
        write_json(self.file, {"chosen": self.chosen, "found": self.found})

    def choose(self, key, answer):
        # None goes back to finding it out
        with self.lock:
            self.chosen = {k: v for k, v in self.chosen.items() if k != key}
            if answer is not None:
                self.chosen[key] = bool(answer)
            self._save()

    def choice(self, key):
        return self.chosen.get(key)

    def app(self, do, data):
        if do != "choose":
            raise ValueError("Unknown action")
        # true, false, or null to find it out again
        self.choose(str(data["key"]), data["anime"])
        refresh_library()

    def shows_item(self, item):
        return item["anime"]

    def mark(self, found):
        root = app_setting("source_dir")
        for item, path in found:
            item["anime"] = bool(self.check(item["key"], path, root))

    def learn(self, items):
        return self.find_missing(items)

    def check(self, key, path, root):
        if key in self.chosen:
            return self.chosen[key]
        if in_anime_folder(os.path.dirname(path), root):
            return True
        return self.setting("look_up") and self.found.get(key, False)

    def find_missing(self, items, limit=20):
        # returns True when it learned something, a few at a time so posters don't have to wait
        learned = False
        if not self.setting("look_up"):
            return learned
        for key, info in {i["key"]: i for i in items}.items():
            if key in self.found or key in self.chosen or self.later.get(key, 0) > time.time():
                continue
            answer = self._look_up(info)
            if answer is None:
                self.later[key] = time.time() + 900
            else:
                with self.lock:
                    self.found[key] = answer
                    self._save()
                learned = True
            limit -= 1
            if not limit:
                break
            time.sleep(2.1)  # anilist allows 30 questions a minute
        return learned

    def _look_up(self, info):
        title, year = info["title"], info["year"]
        kind = "tv" if info["season"] is not None else "movie"
        complete = True
        for source in (self.posters.tmdb, self.posters.tvmaze):
            results = self.posters.ask(source, title, kind, year)
            complete = complete and results is not None
            scored = [(self.posters.score(r, title, year), -n, r) for n, r in enumerate(results or [])]
            best = max(scored, default=None, key=lambda s: s[:2])
            if best and best[0] >= 0.8:
                return best[2]["anime"]
        results = self.posters.ask(self.anilist, title, kind, year)
        if results:
            return True
        return False if complete and results is not None else None

    def anilist(self, title, kind, year):
        question = {"query": ANILIST, "variables": {"search": title}}
        answer = json.loads(self.posters.fetch("https://graphql.anilist.co", data=question)[0])
        same = []
        for show in answer["data"]["Page"]["media"]:
            names = [show["title"]["romaji"], show["title"]["english"], *show["synonyms"]]
            made = (show.get("startDate") or {}).get("year")
            near = not year or not made or abs(made - year) <= 1
            if (show["format"] == "MOVIE") != (kind == "movie") and show["format"] not in ("OVA", "SPECIAL"):
                continue
            if near and any(self.posters.same(n, title) for n in names if n):
                same.append(show)
        return same
