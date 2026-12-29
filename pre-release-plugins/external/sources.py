import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AGENT = "Awoovie (personal media library)"
WANTED = 24

cache, lock = {}, threading.Lock()


def fetch(url, params=None, timeout=12):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with lock:
        saved = cache.get(url)
    if saved and saved[0] > time.time():
        return saved[1]
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(20_000_000)
    try:
        data = json.loads(raw)
    except ValueError:
        raise OSError("unexpected answer from " + urllib.parse.urlparse(url).netloc) from None
    with lock:
        if len(cache) > 200:
            cache.clear()
        cache[url] = (time.time() + 3600, data)
    return data


def as_list(value):
    return value if isinstance(value, list) else [value] if value else []


def first(value):
    return str((as_list(value) or [""])[0])


def plain(text, limit=500):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))).strip()[:limit]


def find_year(*values):
    for value in values:
        m = re.search(r"\b(1[89]|20)\d\d\b", first(value))
        if m:
            return m[0]
    return ""


def https(url):
    url = "https:" + url if url.startswith("//") else url
    return re.sub(r"^http://", "https://", url)


def natural(text):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", text)]


def words(text):
    return [w for w in re.findall(r"\w+", text)[:8] if w not in ("AND", "OR", "NOT", "TO")]


def seconds(value):
    total = 0.0
    try:
        for part in str(value or 0).split(":"):
            total = total * 60 + float(part)
    except ValueError:
        return 0
    return int(total)


class Archive:
    name, site = "Internet Archive", "archive.org"
    groups = {
        "movies": ["feature_films"],
        "scifi": ["SciFi_Horror"],
        "noir": ["Film_Noir"],
        "comedy": ["Comedy_Films"],
        "silent": ["silent_films"],
        "cartoons": ["classic_cartoons", "vintage_cartoons", "more_animation"],
        "tv": ["classic_tv"],
        "documentary": ["prelinger", "academic_films", "avgeeks", "cinemocracy"],
        "news": ["universal_newsreels"],
    }
    kinds = set(groups)
    collections = [c for group in groups.values() for c in group]
    # curated collections that often have no license field
    curated = {"silent_films", "prelinger", "universal_newsreels"}
    formats = ["h.264", "h.264 ia", "mpeg4", "512kb mpeg4"]
    rows = 100

    def is_free(self, doc):
        found = set(as_list(doc.get("collection")))
        if not found & set(self.collections):
            return False
        license_url = first(doc.get("licenseurl")).lower()
        return (
            bool(found & self.curated)
            or "publicdomain" in license_url
            or "creativecommons.org" in license_url
        )

    def query(self, text, kind):
        inside = "collection:(" + " OR ".join(self.groups.get(kind, self.collections)) + ")"
        if kind == "tv":
            inside = (
                f"({inside} OR (collection:(feature_films OR SciFi_Horror) AND "
                "(subject:(serial OR serials) OR title:(serial OR chapter OR episode))))"
            )
        query = "mediatype:movies AND " + inside
        if words(text):
            query += " AND (" + " AND ".join(words(text)) + ")"
        return query

    def search(self, text, kind, cursor):
        found, page = [], cursor if isinstance(cursor, int) and cursor > 0 else 1
        for _ in range(3):
            params = [
                ("q", self.query(text, kind)),
                ("rows", self.rows),
                ("page", page),
                ("output", "json"),
                ("sort[]", "downloads desc"),
            ]
            params += [
                ("fl[]", f) for f in ("identifier", "title", "year", "date", "collection", "licenseurl")
            ]
            response = fetch("https://archive.org/advancedsearch.php", params)["response"]
            for doc in response["docs"]:
                if self.is_free(doc):
                    name = doc["identifier"]
                    found.append(
                        {
                            "id": name,
                            "title": first(doc.get("title")) or name,
                            "year": find_year(doc.get("year"), doc.get("date")),
                            "poster": "https://archive.org/services/img/" + urllib.parse.quote(name),
                        }
                    )
            page = page + 1 if page * self.rows < response["numFound"] else None
            if not page or len(found) >= WANTED:
                break
        return found, page

    def item(self, name):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", name):
            raise ValueError("Unknown item")
        data = fetch("https://archive.org/metadata/" + name)
        info = data.get("metadata")
        if not info or not self.is_free(info):
            raise ValueError("This item is not available here")
        best = {}
        for f in data.get("files", []):
            file, kind = f.get("name", ""), f.get("format", "").lower()
            if not file.lower().endswith(".mp4") or f.get("private") == "true":
                continue
            base = re.sub(r"(_512kb|\.ia)?\.mp4$", "", file, flags=re.I)
            rank = self.formats.index(kind) if kind in self.formats else len(self.formats)
            if base not in best or rank < best[base][0]:
                size = str(f.get("size", ""))
                best[base] = (
                    rank,
                    {
                        "name": file,
                        "size": int(size) if size.isdigit() else 0,
                        "length": seconds(f.get("length")),
                        "url": f"https://archive.org/download/{name}/{urllib.parse.quote(file)}",
                    },
                )
        return {
            "title": first(info.get("title")) or name,
            "year": find_year(info.get("year"), info.get("date")),
            "about": plain(first(info.get("description"))),
            "license": first(info.get("licenseurl")),
            "rights": "",
            "page": "https://archive.org/details/" + name,
            "files": [best[b][1] for b in sorted(best, key=natural)],
        }


class Commons:
    name, site = "Wikimedia Commons", "commons.wikimedia.org"
    kinds = {"movies", "silent", "modern", "cartoons", "anime", "tv", "documentary"}
    api = "https://commons.wikimedia.org/w/api.php"
    films = "|".join(
        "Videos of films of " + c
        for c in ("the United States", "the United Kingdom", "Germany", "France", "Italy")
    )
    silent = "|".join(f"Videos of films from {y}" for y in range(1920, 1928))
    info = {
        "action": "query",
        "format": "json",
        "prop": "videoinfo",
        "viprop": "url|size|mime|extmetadata|derivatives",
        "viurlwidth": 400,
    }

    # wikidata knows which files on commons are complete films
    films_and_shorts = "wd:Q11424 wd:Q24869 wd:Q24862 wd:Q202866 wd:Q17517379 wd:Q506240"
    catalogue = {
        "modern": (films_and_shorts, 'FILTER(?day >= "2000-01-01T00:00:00Z"^^xsd:dateTime)'),
        "cartoons": ("wd:Q202866 wd:Q17517379 wd:Q581714", ""),
        "tv": ("wd:Q5398426 wd:Q21191270 wd:Q526877 wd:Q581714", ""),
        "documentary": (films_and_shorts + " wd:Q93204", "?film wdt:P31|wdt:P136 wd:Q93204."),
    }

    # picked by hand, many files that say they are free are not. The number is the page of the file
    anime = {
        "170417474": ("Sol Levante", "2020"),
        "64681324": ("Kujira (The Whale)", "1952"),
        "119648039": ("The Lazy Fox", "1941"),
        "119648021": ("My Big Emergency", "1936"),
        "119723844": ("Kamishibai Kintaro", "1934"),
        "64675570": ("The Three Fearless Frogs", "1933"),
        "119723827": ("Rascal Raccoon", "1933"),
        "64681708": ("The Ugly Duckling", "1932"),
        "119723812": ("Momotaro under the Sea", "1932"),
        "119648000": ("The Bear Brothers", "1932"),
        "119723817": ("Tonpei and Sarukichi", "1932"),
        "119723791": ("Sports Day", "1932"),
        "119723785": ("The Cat Purr Dance", "1932"),
        "119723801": ("The Development of the Train", "1932"),
        "119723755": ("Momotaro in the Sky", "1931"),
        "119723747": ("A Wolf Is a Wolf", "1931"),
        "103241061": ("Spring Song", "1931"),
        "64675560": ("Will Power", "1931"),
        "64681170": ("At the Circus", "1931"),
        "119647986": ("Old Man Goichi", "1931"),
        "119723763": ("Animated Revue: Spring", "1931"),
        "119723694": ("The Candy Man's Raccoon Dog Dance", "1931"),
        "119723733": ("My Ski Trip", "1930"),
        "119723740": ("The Donkey", "1930"),
        "64675869": ("The Golden Flower", "1929"),
        "119723727": ("Two Worlds", "1929"),
        "38914840": ("Taro's Train", "1929"),
        "38914699": ("The Stolen Lump", "1929"),
        "64681436": ("The Animal Olympics", "1928"),
        "119723720": ("The Blossom Man", "1928"),
        "119647970": ("Momotaro, Japan's No. 1", "1928"),
        "64675554": ("A Ship of Oranges", "1927"),
        "64681142": ("Monkey and the Crabs", "1927"),
        "64674969": ("Burglars of Baghdad Castle", "1926"),
        "64675543": ("The Story of the Monkey King", "1926"),
        "64674539": ("A Story of Tobacco", "1926"),
        "119647958": ("Diseases Spread", "1926"),
        "119647941": ("Ubasuteyama", "1925"),
        "119647922": ("The Pot", "1925"),
        "119647900": ("The Hare and the Tortoise", "1924"),
        "103225013": ("Namakura Gatana (The Dull Sword)", "1917"),
        "31127097": ("Katsudo Shashin", "1907"),
    }

    def from_anime(self, text):
        names = [
            n for n, (title, _) in self.anime.items() if all(w.lower() in title.lower() for w in words(text))
        ]
        if not names:
            return []
        data = fetch(self.api, {**self.info, "pageids": "|".join(names)})
        pages = data.get("query", {}).get("pages", {})
        return [
            {
                "id": name,
                "title": self.anime[name][0],
                "year": self.anime[name][1],
                "poster": pages[name]["videoinfo"][0].get("thumburl", ""),
            }
            for name in names
            if pages.get(name, {}).get("videoinfo")
        ]

    def from_catalogue(self, text, kind, start):
        types, extra = self.catalogue[kind]
        query = f"""
            SELECT ?film ?filmLabel ?video (MIN(?day) AS ?date) WHERE {{
              VALUES ?type {{ {types} }}
              ?film wdt:P31 ?type; wdt:P10 ?video.
              OPTIONAL {{ ?film wdt:P577 ?day }}
              {extra}
              SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,mul,fi,sv,de,fr,es" }}
            }}
            GROUP BY ?film ?filmLabel ?video
            ORDER BY DESC(?date)
            LIMIT 1000
        """
        params = {"format": "json", "query": query}
        rows = fetch("https://query.wikidata.org/sparql", params, timeout=30)["results"]["bindings"]
        films = {}
        for row in rows:
            label = row.get("filmLabel", {}).get("value", "")
            file = "File:" + urllib.parse.unquote(row["video"]["value"].rsplit("/", 1)[-1]).replace("_", " ")
            if all(w.lower() in label.lower() for w in words(text)):
                films.setdefault(file, (label, find_year(row.get("date", {}).get("value"))))
        names = list(films)[start : start + 30]
        found = []
        if names:
            pages = (
                fetch(self.api, {**self.info, "titles": "|".join(names)})
                .get("query", {})
                .get("pages", {})
                .values()
            )
            pages = {p["title"]: p for p in pages if p.get("videoinfo")}
            for name in names:
                page = pages.get(name)
                if page and page["videoinfo"][0].get("duration", 0) >= 100:
                    label, year = films[name]
                    if re.fullmatch(r"Q\d+", label):
                        label = self.title(name)[0]
                    found.append(
                        {
                            "id": str(page["pageid"]),
                            "title": label,
                            "year": year,
                            "poster": page["videoinfo"][0].get("thumburl", ""),
                        }
                    )
        return found, start + 30 if start + 30 < len(films) else None

    def search(self, text, kind, cursor):
        if kind == "anime":
            return self.from_anime(text), None
        if kind in self.catalogue:
            return self.from_catalogue(text, kind, cursor if isinstance(cursor, int) and cursor > 0 else 0)
        query = f'filetype:video incategory:"{self.silent if kind == "silent" else self.films}" ' + " ".join(
            words(text)
        )
        start = cursor if isinstance(cursor, int) and cursor > 0 else 0
        data = fetch(
            self.api,
            {
                **self.info,
                "generator": "search",
                "gsrnamespace": 6,
                "gsrlimit": 30,
                "gsroffset": start,
                "gsrsearch": query.strip(),
            },
        )
        pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
        found = []
        for p in pages:
            info = (p.get("videoinfo") or [{}])[0]
            # skip clips and trailers
            if info.get("duration", 0) < 300:
                continue
            title, year = self.title(p["title"])
            found.append(
                {"id": str(p["pageid"]), "title": title, "year": year, "poster": info.get("thumburl", "")}
            )
        return found, data.get("continue", {}).get("gsroffset")

    @staticmethod
    def title(name):
        name = re.sub(r"^File:|\.\w{3,4}$", "", name).replace("_", " ")
        year = find_year(name)
        short = re.sub(r"\s*[(\[,]?\s*\b(1[89]|20)\d\d\b.*$", "", name).strip(" -")
        return short or name, year

    def item(self, name):
        if not re.fullmatch(r"\d{1,12}", name):
            raise ValueError("Unknown item")
        page = fetch(self.api, {**self.info, "pageids": name}).get("query", {}).get("pages", {}).get(name, {})
        info = (page.get("videoinfo") or [{}])[0]
        if not info.get("url"):
            raise ValueError("This item is not available here")
        extra = {k: plain(v.get("value")) for k, v in info.get("extmetadata", {}).items()}
        title, year = self.anime.get(name) or self.title(page["title"])
        length = int(info.get("duration", 0))
        files = []
        for d in info.get("derivatives", []):
            height = int(d.get("height") or 0)
            if d.get("src") and "webm" in d.get("type", "") and 240 <= height <= 1080:
                files.append(
                    (
                        height,
                        {
                            "name": f"{height}p.webm",
                            "url": https(d["src"]),
                            "length": length,
                            "size": int(float(d.get("bandwidth") or 0) * length / 8),
                        },
                    )
                )
        best = {h: f for h, f in sorted(files, key=lambda x: x[1]["size"], reverse=True)}
        chosen = [best[h] for h in sorted(best, reverse=True)[:3]]
        if not chosen:
            chosen = [
                {
                    "name": page["title"][5:],
                    "url": https(info["url"]),
                    "length": length,
                    "size": info.get("size", 0),
                }
            ]
        return {
            "title": title,
            "year": year or find_year(extra.get("DateTimeOriginal")),
            "about": extra.get("ImageDescription", ""),
            "license": extra.get("LicenseUrl", ""),
            "rights": extra.get("LicenseShortName", ""),
            "versions": True,
            "page": https(info.get("descriptionurl", "")),
            "files": chosen,
        }


class Blender:
    name, site = "Blender Studio", "video.blender.org"
    kinds = {"modern", "cartoons"}
    api = "https://video.blender.org/api/v1/"
    licenses = range(1, 8)  # creative commons and public domain

    @staticmethod
    def title(name):
        return (
            re.sub(
                r"\s*[-|:]\s*(a )?(funny )?(3d )?(blender|animated|open movie|cgi).*$", "", name, flags=re.I
            )
            or name
        )

    def search(self, text, kind, cursor):
        data = fetch(
            self.api + "video-channels/blender_open_movies/videos",
            {"start": 0, "count": 100, "sort": "-publishedAt"},
        )
        found = []
        for v in data.get("data", []):
            if (v.get("licence") or {}).get("id") not in self.licenses or v.get("duration", 0) < 90:
                continue
            if all(w.lower() in v["name"].lower() for w in words(text)):
                picture = v.get("previewPath") or v.get("thumbnailPath") or ""
                found.append(
                    {
                        "id": v["uuid"],
                        "title": self.title(v["name"]),
                        "year": find_year(v.get("originallyPublishedAt")),
                        "poster": "https://video.blender.org" + picture if picture else "",
                    }
                )
        return found, None

    def item(self, name):
        if not re.fullmatch(r"[0-9a-f-]{36}", name):
            raise ValueError("Unknown item")
        v = fetch(self.api + "videos/" + name)
        license_ = v.get("licence") or {}
        if license_.get("id") not in self.licenses:
            raise ValueError("This item is not available here")
        files = v.get("files") or [f for p in v.get("streamingPlaylists") or [] for f in p.get("files", [])]
        files = sorted(files, key=lambda f: -((f.get("resolution") or {}).get("id") or 0))
        files = [f for f in files if 480 <= ((f.get("resolution") or {}).get("id") or 0) <= 1080][
            :3
        ] or files[:1]
        return {
            "title": self.title(v["name"]),
            "year": find_year(v.get("originallyPublishedAt")),
            "about": plain(v.get("description")),
            "license": "",
            "rights": "Creative Commons " + license_.get("label", ""),
            "versions": True,
            "page": "https://video.blender.org/w/" + name,
            "files": [
                {
                    "name": (f.get("resolution") or {}).get("label", "video") + ".mp4",
                    "size": f.get("size") or 0,
                    "length": v.get("duration", 0),
                    "url": https(f["fileUrl"]),
                }
                for f in files
                if f.get("fileUrl")
            ],
        }


class Nasa:
    name, site = "NASA", "images.nasa.gov"
    kinds = {"space"}

    def search(self, text, kind, cursor):
        page = cursor if isinstance(cursor, int) and cursor > 0 else 1
        data = fetch(
            "https://images-api.nasa.gov/search",
            {
                "media_type": "video",
                "q": " ".join(words(text)) or "documentary",
                "page": page,
                "page_size": WANTED,
            },
        )["collection"]
        found = []
        for entry in data.get("items", []):
            info = (entry.get("data") or [{}])[0]
            picture = next(
                (link["href"] for link in entry.get("links", []) if link.get("render") == "image"), ""
            )
            if info.get("nasa_id"):
                found.append(
                    {
                        "id": info["nasa_id"],
                        "title": plain(info.get("title"), 150),
                        "year": find_year(info.get("date_created")),
                        "poster": https(picture).replace(" ", "%20"),
                    }
                )
        more = page * WANTED < data.get("metadata", {}).get("total_hits", 0)
        return found, page + 1 if more else None

    def item(self, name):
        if len(name) > 200 or not name.isprintable() or "/" in name:
            raise ValueError("Unknown item")
        quoted = urllib.parse.quote(name, safe="")
        entries = fetch("https://images-api.nasa.gov/search", {"nasa_id": name, "media_type": "video"})[
            "collection"
        ]["items"]
        if not entries:
            raise ValueError("This item is not available here")
        info = entries[0]["data"][0]
        links = [
            https(i["href"])
            for i in fetch("https://images-api.nasa.gov/asset/" + quoted)["collection"]["items"]
        ]
        videos = [u for u in links if u.lower().endswith(".mp4")]
        files = []
        for size in ("large", "medium", "orig", "mobile"):
            url = next((u for u in videos if u.lower().endswith(f"~{size}.mp4")), None)
            if url and len(files) < 2:
                files.append(
                    {
                        "name": f"{size}.mp4",
                        "size": 0,
                        "length": 0,
                        "url": urllib.parse.quote(url, safe=":/%~"),
                    }
                )
        return {
            "title": plain(info.get("title"), 150),
            "year": find_year(info.get("date_created")),
            "about": plain(info.get("description")),
            "license": "https://www.nasa.gov/nasa-brand-center/images-and-media/",
            "rights": "",
            "versions": True,
            "page": "https://images.nasa.gov/details/" + quoted,
            "files": files,
        }


class Wellcome:
    name, site = "Wellcome Collection", "wellcomecollection.org"
    kinds = {"documentary"}
    api = "https://api.wellcomecollection.org/catalogue/v2/works"
    licenses = {"pdm", "cc-0", "cc-by", "cc-by-sa", "cc-by-nd", "cc-by-nc", "cc-by-nc-sa", "cc-by-nc-nd"}

    def search(self, text, kind, cursor):
        page = cursor if isinstance(cursor, int) and cursor > 0 else 1
        params = {
            "workType": "f,g,n",  # e-videos, videos and film
            "items.locations.locationType": "iiif-presentation",
            "items.locations.accessConditions.status": "open",
            "items.locations.license": ",".join(sorted(self.licenses)),
            "include": "production",
            "pageSize": WANTED,
            "page": page,
        }
        if words(text):
            params["query"] = " ".join(words(text))
        data = fetch(self.api, params)
        found = [
            {
                "id": work["id"],
                "title": plain(work.get("title"), 150),
                "year": self.year(work),
                "poster": https((work.get("thumbnail") or {}).get("url") or ""),
            }
            for work in data.get("results", [])
        ]
        return found, page + 1 if data.get("nextPage") else None

    @staticmethod
    def year(work):
        return find_year(*(p.get("label") for p in work.get("production", [])))

    def item(self, name):
        if not re.fullmatch(r"[a-z0-9]{8}", name):
            raise ValueError("Unknown item")
        work = fetch(f"{self.api}/{name}", {"include": "items,production"})
        place = self.digital(work)
        manifest = re.search(r"/presentation/(?:v\d/)?([\w.-]+)$", (place or {}).get("url", ""))
        if not manifest:
            raise ValueError("This item is not available here")
        data = fetch("https://iiif.wellcomecollection.org/presentation/v3/" + manifest[1])
        files = [f for f in map(self.video, data.get("items", [])) if f]
        for number, file in enumerate(files, 1):
            file["name"] = f"Part {number}.mp4" if len(files) > 1 else "Film.mp4"
        return {
            "title": plain(work.get("title"), 150),
            "year": self.year(work),
            "about": plain(work.get("description")),
            "license": place["license"].get("url", ""),
            "rights": place["license"].get("label", ""),
            "page": "https://wellcomecollection.org/works/" + name,
            "files": files,
        }

    def digital(self, work):
        for item in work.get("items", []):
            for place in item.get("locations", []):
                status = [(c.get("status") or {}).get("id") for c in place.get("accessConditions", [])]
                if (
                    (place.get("locationType") or {}).get("id") == "iiif-presentation"
                    and (place.get("license") or {}).get("id") in self.licenses
                    and all(s in (None, "open") for s in status)
                ):
                    return place

    @staticmethod
    def video(canvas):
        for page in canvas.get("items", []):
            for note in page.get("items", []):
                body = note.get("body") or {}
                # the smaller copy comes first when there are several
                for choice in body.get("items") or [body]:
                    if choice.get("format") == "video/mp4" and not choice.get("service"):
                        length = canvas.get("duration") or 0
                        return {
                            "url": https(choice["id"]),
                            "size": 0,
                            "length": 0 if length == 999.99 else int(length),  # 999.99 means unknown
                        }


SOURCES = {
    "blender": Blender(),
    "archive": Archive(),
    "commons": Commons(),
    "wellcome": Wellcome(),
    "nasa": Nasa(),
}


def search(text="", kind="", source="", cursor=""):
    try:
        cursors = json.loads(cursor) if cursor else {}
    except ValueError:
        cursors = {}
    cursors = cursors if isinstance(cursors, dict) else {}
    chosen = [
        k
        for k, s in SOURCES.items()
        if source in ("", k) and (not kind or kind in s.kinds) and (not cursors or k in cursors)
    ]

    def ask(key):
        try:
            return SOURCES[key].search(text, kind, cursors.get(key))
        except Exception as error:
            return error

    with ThreadPoolExecutor(5) as pool:
        answers = dict(zip(chosen, pool.map(ask, chosen)))
    failed = {k: a for k, a in answers.items() if isinstance(a, Exception)}
    if failed and len(failed) == len(answers):
        raise OSError("; ".join(f"{SOURCES[k].name}: {e}" for k, e in failed.items()))
    following, lists = {k: cursors.get(k) for k in failed}, []
    for key, answer in answers.items():
        if key not in failed:
            lists.append([{**i, "source": key, "site": SOURCES[key].site} for i in answer[0]])
            if answer[1]:
                following[key] = answer[1]
    items = [group[i] for i in range(max(map(len, lists), default=0)) for group in lists if i < len(group)]
    return {
        "items": items,
        "next": json.dumps(following) if following else "",
        "failed": [SOURCES[k].name for k in failed],
        "errors": [f"{SOURCES[k].name}: {e}" for k, e in failed.items()],
    }


def item(source, name):
    if source not in SOURCES:
        raise ValueError("Unknown source")
    return {
        "versions": False,
        **SOURCES[source].item(name),
        "id": name,
        "source": source,
        "site": SOURCES[source].site,
        "sourceName": SOURCES[source].name,
    }
