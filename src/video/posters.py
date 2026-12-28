import difflib
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from functools import lru_cache
from pathlib import Path

from video.media import read_json, run, write_json


@lru_cache(20_000)
def plain(title):
    title = re.sub(r"\(.*?\)", "", title.lower()).replace("&", " and ")
    title = "".join(c for c in unicodedata.normalize("NFKD", title) if not unicodedata.combining(c))
    return re.sub(r"^(the|a|an) ", "", " ".join(re.findall(r"\w+", re.sub(r"['\u2019]", "", title))))


class Posters:
    TMDB_IMAGE = "https://image.tmdb.org/t/p/w500"
    VERSION = 2  # bump to retry old misses
    RETRY_MISS = 3 * 86400

    def __init__(self, data_dir, site_dir, get_cfg, log):
        self.file = Path(data_dir) / "posters.json"
        self.folder = Path(site_dir) / "posters"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.get_cfg, self.log = get_cfg, log
        self.cache = read_json(self.file, {})
        self.lock = threading.Lock()
        self.paused = {}
        self.later = {}

    @staticmethod
    def key(info):
        kind = "tv" if info["season"] is not None else "movie"
        title = info["title"].lower().replace("|", " ")
        return f"{kind}|{title}|{'' if kind == 'tv' else info['year'] or ''}"

    def fetch(self, url, headers=None, data=None):
        agent = "Awoovie (personal media library; Python urllib)"
        headers = {"User-Agent": agent, **(headers or {})}
        if data is not None:
            data = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data, headers)
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read(10_000_000), response.headers.get("Content-Type", "")

    def _json(self, url, params, headers=None):
        return json.loads(self.fetch(url + "?" + urllib.parse.urlencode(params), headers)[0])

    def tmdb(self, query, kind, year):
        key = self.get_cfg()["tmdb_key"].strip()
        if not key:
            return []
        params, headers = {"query": query}, {}
        if len(key) > 40:
            headers["Authorization"] = "Bearer " + key  # v4 token
        else:
            params["api_key"] = key
        url = f"https://api.themoviedb.org/3/search/{kind}"
        found = []
        if year:
            found = self._json(
                url, {**params, "year" if kind == "movie" else "first_air_date_year": year}, headers
            ).get("results", [])
        found = found or self._json(url, params, headers).get("results", [])
        return [
            {
                "title": r.get("title") or r.get("name") or "",
                "aka": r.get("original_title") or r.get("original_name") or "",
                "year": (r.get("release_date") or r.get("first_air_date") or "")[:4],
                "image": self.TMDB_IMAGE + r["poster_path"],
                "anime": 16 in r.get("genre_ids", []) and r.get("original_language") == "ja",
            }
            for r in found
            if r.get("poster_path")
        ]

    def tvmaze(self, query, kind, year):
        if kind != "tv":
            return []
        found = [r["show"] for r in self._json("https://api.tvmaze.com/search/shows", {"q": query})]
        return [
            {
                "title": s["name"],
                "year": (s.get("premiered") or "")[:4],
                "image": s["image"].get("original") or s["image"]["medium"],
                "anime": "Anime" in s.get("genres", []),
            }
            for s in found
            if s.get("image")
        ]

    def wikipedia(self, query, kind, year):
        words = f"{query} {year or ''} film" if kind == "movie" else f"{query} television series"
        data = self._json(
            "https://en.wikipedia.org/w/api.php",
            {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": words,
                "gsrlimit": 8,
                "prop": "pageimages|description",
                "piprop": "thumbnail",
                "pithumbsize": 500,
                "pilicense": "any",
                "pilimit": 8,
            },
        )
        pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        subject = (
            r"\b(film|movie)\b"
            if kind == "movie"
            else r"\b(series|television|anime|sitcom|show|miniseries)\b"
        )
        found = []
        for p in pages:
            thumb, about = p.get("thumbnail"), p["title"] + " " + p.get("description", "")
            # skip photos and logos
            if thumb and thumb["height"] > thumb["width"] * 1.2 and re.search(subject, about, re.I):
                y = re.search(r"\b(19|20)\d\d\b", about.replace(re.sub(r" \(.*", "", p["title"]), "", 1))
                found.append(
                    {
                        "title": re.sub(r" \([^)]*\)$", "", p["title"]),
                        "year": y[0] if y else "",
                        "image": thumb["source"],
                    }
                )
        return found

    def itunes(self, query, kind, year):
        if kind != "movie":
            return []
        data = self._json(
            "https://itunes.apple.com/search",
            {"term": query, "media": "movie", "entity": "movie", "limit": 10},
        )
        return [
            {
                "title": r["trackName"],
                "year": (r.get("releaseDate") or "")[:4],
                "image": r["artworkUrl100"].replace("100x100", "600x900"),
            }
            for r in data.get("results", [])
            if r.get("artworkUrl100") and r.get("trackName")
        ]

    def ask(self, source, query, kind, year):
        name = source.__name__
        if self.paused.get(name, 0) > time.time():
            return None
        try:
            return source(query, kind, year)
        except Exception as error:
            self.paused[name] = time.time() + 300
            code = getattr(error, "code", None)
            hint = " (check the TMDB key in Settings)" if name == "tmdb" and code == 401 else ""
            self.log(f"Poster source {name} did not answer{hint}", "warning", error, simple=False)
            return None

    def sources(self):
        return [self.tmdb, self.tvmaze, self.wikipedia, self.itunes]

    def search(self, query, kind):
        found = []
        for k in (kind, "movie" if kind == "tv" else "tv"):
            for source in self.sources():
                found += (self.ask(source, query, k, None) or [])[:6]
        return list({r["image"]: r for r in found}.values())[:24]

    def suggest(self, query, kind):
        # for requests, a few titles of one kind
        found = {}
        for source in self.sources():
            for r in self.ask(source, query, kind, None) or []:
                found.setdefault((plain(r["title"]), r["year"]), r)
            if len(found) >= 6:
                break
        return [{k: r[k] for k in ("title", "year", "image")} for r in list(found.values())[:10]]

    @staticmethod
    def same(name, title):
        return difflib.SequenceMatcher(None, plain(name), plain(title)).ratio() > 0.92

    @staticmethod
    def score(result, title, year):
        wanted = plain(title)
        names = [plain(n) for n in (result["title"], result.get("aka", "")) if n]
        value = max((difflib.SequenceMatcher(None, wanted, n).ratio() for n in names), default=0)
        if year and result["year"].isdigit():
            gap = abs(int(result["year"]) - year)
            value += 0.1 if gap <= 1 else -0.3
        return value

    def candidates(self, info):
        title, year = info["title"], info["year"]
        kind = "tv" if info["season"] is not None else "movie"
        queries = [title]
        for shorter in (
            re.split(r" a ?k ?a | - ", title, flags=re.I)[0],
            re.sub(r" (US|UK|AU|NZ)$", "", title),
        ):
            if shorter and shorter not in queries:
                queries.append(shorter)
        complete = True
        for k in (kind, "movie" if kind == "tv" else "tv"):
            for query in queries:
                for source in self.sources():
                    results = self.ask(source, query, k, year)
                    if results is None:
                        complete = False
                        continue
                    ranked = sorted(results, key=lambda r: -self.score(r, query, year))
                    good = [r["image"] for r in ranked if self.score(r, query, year) >= 0.8]
                    # these two handle translated titles, so trust the first hit
                    if not good and k == kind and results and source in (self.tmdb, self.tvmaze):
                        first = results[0]
                        if not (year and first["year"].isdigit() and abs(int(first["year"]) - year) > 1):
                            good = [first["image"]]
                    if good:
                        return good[:3], complete
        return [], complete

    def set_image(self, key, url):
        if urllib.parse.urlparse(url).scheme != "https":
            raise ValueError("Poster address must start with https://")
        data, content_type = self.fetch(url)
        if not content_type.startswith("image/"):
            raise ValueError("That address is not an image")
        suffix = ".png" if "png" in content_type else ".webp" if "webp" in content_type else ".jpg"
        name = hashlib.sha1((key + url).encode()).hexdigest()[:16] + suffix
        (self.folder / name).write_bytes(data)
        self._store(key, {"file": self.shrink(name), "small": True})

    def shrink(self, name):
        path = self.folder / name
        small = path.with_suffix(".small.jpg")
        r = run(
            [
                self.get_cfg()["ffmpeg"],
                "-y",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-vf",
                "scale='min(420,iw)':-2",
                "-frames:v",
                "1",
                "-q:v",
                "4",
                str(small),
            ]
        )
        if r.returncode or not small.exists() or small.stat().st_size >= path.stat().st_size:
            small.unlink(missing_ok=True)
            return name
        target = path.with_suffix(".jpg")
        os.replace(small, target)
        if target != path:
            path.unlink(missing_ok=True)
        return target.name

    def shrink_old(self):
        for key, value in list(self.cache.items()):
            path = self.folder / (value.get("file") or "-")
            if value.get("file") and not value.get("small") and path.is_file():
                name = self.shrink(path.name) if path.stat().st_size > 90_000 else path.name
                self._store(key, {"file": name, "small": True})

    def _store(self, key, value):
        with self.lock:
            self.cache[key] = value
            write_json(self.file, self.cache)

    def forget_misses(self):
        with self.lock:
            self.paused, self.later = {}, {}
            self.cache = {k: v for k, v in self.cache.items() if v.get("file")}
            write_json(self.file, self.cache)

    def _needed(self, key):
        known = self.cache.get(key)
        return (
            not known
            or not known.get("file")
            and (known.get("version") != self.VERSION or time.time() - known.get("time", 0) > self.RETRY_MISS)
        )

    def fetch_missing(self, items):
        for info in {self.key(i): i for i in items}.values():
            key = self.key(info)
            if not self._needed(key) or self.later.get(key, 0) > time.time():
                continue
            images, complete = self.candidates(info)
            for image in images:
                try:
                    self.set_image(key, image)
                    break
                except Exception as error:
                    self.log(
                        f"Could not download a poster for {info['title']}", "warning", error, simple=False
                    )
                    complete = False
            else:
                self.later[key] = time.time() + 900
                if complete:
                    self.log(f"No poster found for {info['title']}", "warning", simple=False)
                    self._store(key, {"file": None, "time": time.time(), "version": self.VERSION})
            time.sleep(0.5)

    def url(self, info):
        name = self.cache.get(self.key(info), {}).get("file")
        return f"posters/{name}" if name else None
