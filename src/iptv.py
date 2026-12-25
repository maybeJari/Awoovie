import re
import time
import urllib.parse

import media
from jellyfin import plays_directly
from library import recent
from settings import config


def number(text):
    # iptv apps want whole numbers as ids
    return int(media.file_id(text)[:7], 16) + 1


def local_items():
    items, pending = recent()
    if config["show_pending"] and config["transcode"]:
        items = items + [i for i in pending if i["source"]]
    return [{**i, "ending": "mp4" if i["converted"] else "m3u8"} for i in items]


def for_hosting():
    # what the hosted website has to know to list our own files
    keys = ("title", "year", "season", "episode", "file", "url", "added", "poster", "key", "ending")
    return [{k: i[k] for k in keys} for i in local_items()]


def catalog(jellyfins):
    groups = [("1", "", local_items())]
    for server, shared in jellyfins:
        found = []
        for item in shared:
            direct = plays_directly(item)
            if direct or config["transcode"] or server["convert"] != "host":
                poster = f"jellyfin/{item['url']}.jpg"
                found.append({**item, "poster": poster, "ending": "mp4" if direct else "m3u8"})
        groups.append((str(number(server["id"])), server["name"], found))
    movies, shows, categories = [], [], []
    for category, owner, found in groups:
        some_movies, some_shows = arrange(found, category)
        movies += some_movies
        shows += some_shows
        categories.append((category, owner, bool(some_movies), bool(some_shows)))
    return movies, shows, categories


def arrange(items, category):
    movies, shows = [], {}
    for item in items:
        entry = {**item, "id": number(item["url"]), "category": category}
        if item["season"] is None:
            movies.append(entry)
            continue
        new = {"id": number(item["key"]), "title": item["title"], "category": category}
        show = shows.setdefault(item["key"], {**new, "poster": None, "added": 0, "files": []})
        show["poster"] = show["poster"] or item["poster"]
        show["added"] = max(show["added"], item["added"])
        show["files"].append(entry)
    titles = [(m["title"], m["year"]) for m in movies]
    for movie in movies:
        movie["name"] = movie["title"] + (f" ({movie['year']})" if movie["year"] else "")
        if titles.count((movie["title"], movie["year"])) > 1:
            movie["name"] += f" - {movie['source']['label'] if movie.get('server') else movie['file']}"
    for show in shows.values():
        show["files"].sort(key=lambda f: (f["season"], f["episode"] or 0, f["file"]))
        for f in show["files"]:
            code = f"S{f['season']:02}" + (f"E{f['episode']:02}" if f["episode"] is not None else "")
            f["name"] = f"{f['title']} {code}"
    movies.sort(key=lambda m: m["name"].lower())
    return movies, sorted(shows.values(), key=lambda s: s["title"].lower())


class Playlist:
    # everything one account sees, with addresses that work without the website login
    def __init__(self, base, user, key, jellyfins):
        self.base, self.user, self.key = base, user, key
        self.movies, self.shows, self.categories = catalog(jellyfins)

    def find(self, wanted):
        files = self.movies + [f for show in self.shows for f in show["files"]]
        return next((f for f in files if f["id"] == wanted), None)

    def _poster(self, poster):
        return f"{self.base}/iptv/{self.user}/{self.key}/{poster}" if poster else ""

    def _address(self, kind, item):
        return f"{self.base}/{kind}/{self.user}/{self.key}/{item['id']}.{item['ending']}"

    def m3u(self):
        def line(item, kind, group, poster):
            name, group = (re.sub(r'[",\r\n]+', " ", text) for text in (item["name"], group))
            info = f'tvg-id="" tvg-name="{name}" tvg-logo="{self._poster(poster)}" group-title="{group}"'
            return f"#EXTINF:-1 {info},{name}\n{self._address(kind, item)}\n"

        owners = {category: owner for category, owner, _, _ in self.categories}
        lines = []
        for m in self.movies:
            lines.append(line(m, "movie", f"{owners[m['category']]} Movies".strip(), m["poster"]))
        for show in self.shows:
            owner = owners[show["category"]]
            group = f"{show['title']} ({owner})" if owner else show["title"]
            lines += [line(f, "series", group, show["poster"]) for f in show["files"]]
        return "#EXTM3U\n" + "".join(lines)

    def account(self):
        address = urllib.parse.urlsplit(self.base)
        port = str(address.port or (443 if address.scheme == "https" else 80))
        now = int(time.time())
        return {
            "user_info": {
                "username": self.user,
                "password": self.key,
                "message": config["site_name"],
                "auth": 1,
                "status": "Active",
                "exp_date": None,
                "is_trial": "0",
                "active_cons": "0",
                "created_at": "0",
                "max_connections": "10",
                "allowed_output_formats": ["m3u8", "ts"],
            },
            "server_info": {
                "url": address.hostname,
                "port": port if address.scheme == "http" else "80",
                "https_port": port if address.scheme == "https" else "443",
                "server_protocol": address.scheme,
                "rtmp_port": "0",
                "timezone": "UTC",
                "timestamp_now": now,
                "time_now": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now)),
            },
        }

    def _movie(self, order, m):
        return {
            "num": order,
            "name": m["name"],
            "stream_type": "movie",
            "stream_id": m["id"],
            "stream_icon": self._poster(m["poster"]),
            "rating": "",
            "rating_5based": 0,
            "added": str(m["added"]),
            "category_id": m["category"],
            "container_extension": m["ending"],
            "custom_sid": "",
            "direct_source": "",
        }

    def _show(self, order, show):
        return {
            "num": order,
            "name": show["title"],
            "series_id": show["id"],
            "cover": self._poster(show["poster"]),
            "plot": "",
            "cast": "",
            "director": "",
            "genre": "",
            "releaseDate": "",
            "last_modified": str(show["added"]),
            "rating": "",
            "rating_5based": 0,
            "backdrop_path": [],
            "youtube_trailer": "",
            "episode_run_time": "",
            "category_id": show["category"],
        }

    def _episodes(self, show):
        seasons = {}
        for f in show["files"]:
            season = seasons.setdefault(str(f["season"]), [])
            season.append(
                {
                    "id": str(f["id"]),
                    "episode_num": len(season) + 1 if f["episode"] is None else f["episode"],
                    "title": f["name"],
                    "container_extension": f["ending"],
                    "info": {"movie_image": self._poster(show["poster"])},
                    "custom_sid": "",
                    "added": str(f["added"]),
                    "season": f["season"],
                    "direct_source": "",
                }
            )
        return seasons

    @staticmethod
    def _wanted(item, query):
        return query.get("category_id") in (None, "", "0", item["category"])

    def answer(self, query):
        # the "xtream codes" api most iptv apps speak
        action = query.get("action", "")
        if not action:
            return self.account()
        movies, shows = self.movies, self.shows
        if action in ("get_vod_categories", "get_series_categories"):
            vod = "vod" in action
            return [
                {
                    "category_id": category,
                    "category_name": f"{owner} {'Movies' if vod else 'Series'}".strip(),
                    "parent_id": 0,
                }
                for category, owner, has_movies, has_shows in self.categories
                if not owner or (has_movies if vod else has_shows)
            ]
        if action == "get_vod_streams":
            return [self._movie(n, m) for n, m in enumerate(movies, 1) if self._wanted(m, query)]
        if action == "get_series":
            return [self._show(n, s) for n, s in enumerate(shows, 1) if self._wanted(s, query)]
        if action == "get_vod_info":
            movie = next((m for m in movies if str(m["id"]) == query.get("vod_id")), None)
            if not movie:
                return {"info": [], "movie_data": []}
            info = {"name": movie["name"], "movie_image": self._poster(movie["poster"])}
            return {"info": info, "movie_data": self._movie(1, movie)}
        if action == "get_series_info":
            show = next((s for s in shows if str(s["id"]) == query.get("series_id")), None)
            if not show:
                return {"seasons": [], "info": [], "episodes": []}
            episodes = self._episodes(show)
            seasons = [
                {
                    "season_number": int(n),
                    "name": f"Season {n}",
                    "episode_count": len(e),
                    "id": int(n),
                    "cover": self._poster(show["poster"]),
                }
                for n, e in episodes.items()
            ]
            return {"seasons": seasons, "info": self._show(1, show), "episodes": episodes}
        return {"epg_listings": []} if "epg" in action else []
