import hashlib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import urllib.parse
from functools import lru_cache
from pathlib import Path

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GENTLE = 0x00004000 if os.name == "nt" else 0  # below normal priority
WRITE_LOCK = threading.Lock()
PARTIAL = (".!qb", ".!ut", ".!bt", ".part", ".crdownload")
LANGS = {
    "eng": "en",
    "english": "en",
    "fin": "fi",
    "finnish": "fi",
    "swe": "sv",
    "swedish": "sv",
    "nor": "no",
    "dan": "da",
    "ger": "de",
    "deu": "de",
    "german": "de",
    "fre": "fr",
    "fra": "fr",
    "french": "fr",
    "spa": "es",
    "spanish": "es",
    "ita": "it",
    "italian": "it",
    "jpn": "ja",
    "japanese": "ja",
    "rus": "ru",
    "russian": "ru",
    "est": "et",
    "por": "pt",
    "dut": "nl",
    "nld": "nl",
    "pol": "pl",
    "kor": "ko",
    "korean": "ko",
    "chi": "zh",
    "zho": "zh",
    "chinese": "zh",
}


def lang_code(value):
    value = (value or "").lower()
    return LANGS.get(value, value if re.fullmatch(r"[a-z]{2,3}", value) and value != "und" else "und")


def language(stream):
    return lang_code(stream.get("tags", {}).get("language"))


@lru_cache(50_000)
def safe_name(stem):
    stem = "".join(c for c in unicodedata.normalize("NFKD", stem) if not unicodedata.combining(c))
    name = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9._-]", "_", stem)).strip("_.")
    return name or "video"


TAGS = (
    r"2160p|1080[pi]|720p|576p|480p|4K|UHD|HDR\d*|WEB|WEB-?Rip|WEB-?DL|Blu-?Ray|BDRip|BRRip|BDRemux|REMUX|HDTV|DVD|DVDRip|"
    r"HDRip|REPACK|PROPER|[xh] ?26[45]|HEVC|AVC|XviD|DivX|AAC\d*|DDP?\d*|AC3|DTS|10-?bit|8-?bit|AMZN|DSNP|NF|HMAX|"
    r"MULTI|NORDIC|FiNNiSH|SWEDiSH|EXTENDED|UNRATED|REMASTERED|UNCUT|COMPLETE|INTERNAL|LIMITED|iNTERNAL"
)


EPISODES = (
    r"\bS(\d{1,2}) ?-? ?E[Pp]?(\d{1,3})",
    r"\b(\d{1,2})x(\d{2,3})\b",
    r"\bSeason (\d{1,2}),? ?-? ?Episode (\d{1,3})\b",
    r"\bS(\d{1,2}) - (\d{1,3})\b",
    r"\bS(\d{1,2})()\b",
    r"\bSeason (\d{1,2})()\b",
    r"()\b(?:Episode|EP|E) ?(\d{1,3})\b",
    r"() - (\d{2,3})(?:v\d)?(?= |$|[\[(])",
)


def parse_title(stem):
    # Show.Name.S01E02.1080p -> title, year, season, episode
    text = re.sub(r"[._\s]+", " ", stem).strip()
    text = re.sub(r"^\[? ?www [\w-]+ \w{2,5} ?\]?[ -]*", "", text, flags=re.I)
    text = re.sub(r"^(\s*\[[^\]]*\]\s*)+", "", text)
    season = episode = year = None
    cut = len(text)
    for pattern in EPISODES:
        m = re.search(pattern, text, re.I)
        if m:
            season, episode, cut = int(m[1] or 1), int(m[2]) if m[2] else None, m.start()
            break
    years = [
        y
        for y in re.finditer(r"\b(19\d\d|20\d\d)\b", text[:cut])
        if y.start() > 0 and int(y[1]) <= time.localtime().tm_year + 1
    ]
    if years:
        year, cut = int(years[-1][1]), years[-1].start()
    elif season is None:
        tag = next((t for t in re.finditer(rf"\b(?:{TAGS})\b", text, re.I) if t.start() > 0), None)
        cut = tag.start() if tag else cut
    title = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text[:cut])
    title = re.sub(r"\s+", " ", title).strip(" -([{,")
    return {"title": title, "year": year, "season": season, "episode": episode}


def describe(name, original="", root=""):
    return dict(_describe(name, original, root))


@lru_cache(20_000)
def _describe(name, original, root):
    info = parse_title(re.sub(r"_subbed$", "", name))
    if original:
        path = Path(original)
        info = parse_title(path.stem)
        for folder in list(path.parents)[:2]:
            if folder == Path(root) or not folder.name:
                break
            up = parse_title(folder.name)
            if up["title"] and (
                not info["title"] or info["year"] is None and info["season"] is None and up["year"]
            ):
                info.update(title=up["title"], year=up["year"])
                break
    if not info["title"]:
        info["title"] = re.sub(r"[._]+", " ", name).strip()
    return info


CODEC_NAMES = {
    "h264": "H264",
    "hevc": "H265",
    "av1": "AV1",
    "vp9": "VP9",
    "mpeg4": "MPEG4",
    "aac": "AAC",
    "ac3": "AC3",
    "eac3": "EAC3",
    "opus": "Opus",
    "mp3": "MP3",
    "dts": "DTS",
    "flac": "FLAC",
}


def resolution(video):
    w, h = int(video.get("width") or 0), int(video.get("height") or 0)
    for label, width, height in (
        ("2160p", 3800, 2100),
        ("1440p", 2500, 1400),
        ("1080p", 1900, 1060),
        ("720p", 1260, 700),
    ):
        if w >= width or h >= height:
            return label
    return "576p" if h >= 570 else "480p" if h >= 470 else f"{h}p"


def accurate_name(info, stem, video, video_codec, audio_codec):
    title = safe_name(info["title"])
    if title == "video":
        title = safe_name(stem)
    parts = [title]
    if info["year"]:
        parts.append(str(info["year"]))
    if info["season"] is not None:
        many = re.search(r"S\d{1,2}E\d{1,3}(?:-?E\d{1,3})+", stem, re.I)
        single = f"S{info['season']:02}" + (f"E{info['episode']:02}" if info["episode"] is not None else "")
        parts.append(many[0].upper() if many else single)
    edition = re.search(
        r"\b(extended|unrated|uncut|remastered|theatrical|imax|directors? cut)\b",
        re.sub(r"[\W_]+", " ", stem),
        re.I,
    )
    if edition and edition[0].lower() not in info["title"].lower():
        parts.append(edition[0].title().replace(" ", ""))
    parts += [
        resolution(video),
        CODEC_NAMES.get(video_codec, video_codec),
        CODEC_NAMES.get(audio_codec, audio_codec),
    ]
    return safe_name("_".join(p for p in parts if p))


FOLDERS = ("Movies", "Series", "Captions")


def media_files(folder):
    # name -> path of everything converted. Links only have the name in them, so files can change folders.
    found = {}
    for place in (folder, *(Path(folder) / f for f in FOLDERS)):
        try:
            for entry in os.scandir(place):
                if entry.name.lower().endswith((".mp4", ".srt")) and entry.is_file():
                    found[entry.name] = Path(entry.path)
        except OSError:
            pass  # not made yet
    return found


def find_file(folder, name):
    places = (Path(folder), *(Path(folder) / f for f in FOLDERS))
    return next((p / name for p in places if (p / name).is_file()), None)


def place_for(folder, name, season=None):
    if name.lower().endswith(".srt"):
        kind = "Captions"
    else:
        kind = "Movies" if season is None else "Series"
    path = Path(folder) / kind
    path.mkdir(parents=True, exist_ok=True)
    return path / name


def tidy(cfg, origins):
    # older versions kept everything in one folder
    folder, moved = Path(cfg["media_dir"]), 0
    files = media_files(folder)
    loose = {n for n, p in files.items() if p.parent == folder and not n.lower().endswith(".tmp.mp4")}
    for name in sorted(n for n in files if n.lower().endswith(".mp4")):
        stem = name[:-4]
        season = describe(stem, origins.get(name), cfg["source_dir"])["season"]
        for n in [name, *(s[0] for s in subtitle_files(files, stem))]:
            if n in loose:
                try:
                    files[n].rename(place_for(folder, n, season))
                    moved += 1
                except OSError:
                    pass  # being watched, next time then
    return moved


def free_name(files, base, ending="", own=None, taken=()):
    # adds _2, _3... if the name is taken
    used = {n.lower() for n in files}
    number, name = 1, base + ending
    while name in taken or name.lower() + ".mp4" in used and name != own:
        number += 1
        name = f"{base}_{number}{ending}"
    return name


SUBTITLE = re.compile(r"(?:\.([a-z]{2,3})(\.forced)?(?:\.(\d+))?)?\.srt$", re.I)


def subtitle_files(names, stem):
    if not names:
        return []
    others = {n[:-4].lower() for n in names if n.lower().endswith(".mp4")} - {stem.lower()}
    found = []
    for n in names:
        m = SUBTITLE.match(n[len(stem) :]) if n.lower().startswith(stem.lower()) else None
        if m and n[:-4].lower() not in others:
            found.append((n, n[len(stem) :], m))
    return found


class Origins:
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.data = read_json(file, {})
        self.probe_file = Path(file).with_name("probes.json")
        self.probes = read_json(self.probe_file, {})
        self.damaged = {}  # files that could not be read: their stamp, and when to try again

    def probe_new(self, cfg, paths):
        found = {}
        for path in set(self.data.values()) | set(paths):
            try:
                stat = os.stat(path)
                stamp = [stat.st_size, int(stat.st_mtime)]
                known = self.probes.get(path, {})
                if known.get("stamp") == stamp and "spoken" in known:
                    continue
                failed, again = self.damaged.get(path, (None, 0))
                if failed == stamp and time.time() < again:
                    continue
                details = probe(cfg, path)
                streams, length = details["streams"], float(details["format"].get("duration") or 0)
            except OSError:
                continue
            except (RuntimeError, ValueError):
                self.damaged[path] = stamp, time.time() + 3600
                continue
            video = next((s for s in streams if s["codec_type"] == "video"), {})
            audio = [s for s in streams if s["codec_type"] == "audio"]
            texts = [
                s
                for s in streams
                if s["codec_type"] == "subtitle" and not s.get("disposition", {}).get("forced")
            ]
            found[path] = {
                "stamp": stamp,
                "video": video.get("codec_name", ""),
                "pixels": video.get("pix_fmt", ""),
                "audio": audio[0].get("codec_name", "") if audio else "",
                "size": resolution(video),
                "length": int(length),
                "spoken": [language(s) for s in audio],
                "written": [language(s) for s in texts],
            }
            if len(found) >= 25:
                self._save_probes(found)
                found = {}
        if found:
            self._save_probes(found)

    def _save_probes(self, found):
        self.probes = {**self.probes, **found}
        write_json(self.probe_file, self.probes)

    def length(self, *paths):
        # in seconds, 0 when it is not known yet
        return next((n for p in paths if (n := self.probes.get(p, {}).get("length"))), 0)

    def languages(self, path):
        # of the audio and the subtitles in the file, empty when they are not known yet
        known = self.probes.get(path, {})
        return known.get("spoken", []), known.get("written", [])

    def web_source(self, path, root):
        info = self.probes.get(path)
        if not info or not os.path.isfile(path):
            return None
        base = str(Path(root)).rstrip("/\\") + os.sep
        if not path.startswith(base):
            return None
        parts = path[len(base) :].split(os.sep)
        return {
            "id": file_id(path),
            "url": "original/" + "/".join(urllib.parse.quote(p) for p in parts),
            "type": Path(path).suffix.lower(),
            "video": info["video"],
            "tenbit": "10" in info["pixels"],
            "audio": info["audio"],
            "label": " ".join(
                x
                for x in (
                    info["size"],
                    CODEC_NAMES.get(info["video"], info["video"]),
                    CODEC_NAMES.get(info["audio"], info["audio"]),
                )
                if x
            ),
            "bytes": info["stamp"][0],
        }

    def by_id(self, wanted, root):
        path = next((p for p in list(self.probes) if file_id(p) == wanted), "")
        return path if path and self.web_source(path, root) else ""

    def get(self, name):
        return self.data.get(name, "")

    def change(self, add=None, remove=()):
        with self.lock:
            data = {k: v for k, v in self.data.items() if k not in remove}
            data.update(add or {})
            if data != self.data:
                self.data = data
                write_json(self.file, data)

    def files_of(self, path, files):
        return [n for n, p in list(self.data.items()) if p == path and n in files]


def run(args, gentle=False, **kw):
    flags = NO_WINDOW | (GENTLE if gentle else 0)
    return subprocess.run(args, capture_output=True, creationflags=flags, **kw)


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with WRITE_LOCK:
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # windows: someone is reading the old file
                if attempt == 5:
                    raise
                time.sleep(0.2)


def final_name(name):
    for ending in PARTIAL:
        if name.lower().endswith(ending):
            return name[: -len(ending)]
    return name


def list_sources(cfg, origins, downloads):
    root = Path(cfg["source_dir"])
    extensions = {e.strip().lower() for e in cfg["extensions"].split(",") if e.strip()}
    found = []
    if not root.is_dir():
        return found
    start = os.path.join(root, "")
    existing = media_files(cfg["media_dir"])
    done = {p for n, p in list(origins.data.items()) if n in existing and not n.endswith("_subbed.mp4")}
    for folder, _, files in os.walk(root):
        for filename in files:
            path = Path(folder) / filename
            name = final_name(filename)
            if Path(name).suffix.lower() not in extensions:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if "sample" in path.stem.lower() and stat.st_size < 200_000_000:
                continue
            old_name = safe_name(path.stem) + ".mp4"
            if old_name in existing and not origins.get(old_name):
                origins.change({old_name: str(path)})
                done.add(str(path))
            found.append(
                {
                    "path": str(path),
                    "rel": os.path.join(folder, filename)[len(start) :],
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                    "name": name,
                    "converted": str(path) in done,
                    "download": (
                        None if str(path) in done else downloads.info(str(path), stat.st_size, stat.st_mtime)
                    ),
                }
            )
    return sorted(found, key=lambda f: f["rel"].lower())


def probe(cfg, path):
    r = run([cfg["ffprobe"], "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    if r.returncode:
        raise RuntimeError("ffprobe could not read the file: " + r.stderr.decode(errors="replace")[-300:])
    return json.loads(r.stdout.decode("utf-8", errors="replace"))


def delete_converted(cfg, items):
    files = media_files(cfg["media_dir"])
    deleted, errors = [], []
    for item in items:
        try:
            if item["file"] in files:
                files[item["file"]].unlink(missing_ok=True)
        except OSError:
            errors.append(f"{item['file']} is in use. Stop playing it and try again.")
            continue
        deleted.append(item["file"])
        for sub in item["subs"]:
            name = urllib.parse.unquote(sub["url"])
            try:
                if name in files:
                    files[name].unlink(missing_ok=True)
            except OSError:
                errors.append(f"Could not delete {name}")
    return deleted, errors


def rename_converted(cfg, items, origins):
    folder, count, errors = cfg["media_dir"], 0, []
    for item in items:
        files = media_files(folder)
        old = item["file"][:-4]
        ending = "_subbed" if item["burned"] else ""
        try:
            streams = probe(cfg, files[item["file"]])["streams"]
            video = next(s for s in streams if s["codec_type"] == "video")
            audio = next((s["codec_name"] for s in streams if s["codec_type"] == "audio"), "")
            stem = Path(origins.get(item["file"])).stem or old
            new = free_name(
                files, accurate_name(item, stem, video, video["codec_name"], audio), ending, own=old
            )
            if new == old:
                continue
            subs = subtitle_files(files, old)
            files[item["file"]].rename(place_for(folder, new + ".mp4", item["season"]))
        except (OSError, RuntimeError, StopIteration, KeyError) as error:
            in_use = isinstance(error, PermissionError)
            errors.append(
                f"{item['file']}: "
                + ("in use, stop playing it and try again." if in_use else f"could not rename. {error}")
            )
            continue
        for name, rest, _ in subs:
            try:
                os.replace(files[name], place_for(folder, new + rest))
            except OSError:
                errors.append(f"Could not rename {name}")
        source = origins.get(item["file"])
        origins.change({new + ".mp4": source} if source else {}, remove={item["file"]})
        count += 1
    return count, errors


@lru_cache(50_000)
def file_id(path):
    return hashlib.sha1(path.encode("utf-8", "replace")).hexdigest()[:16]


def pending_items(cfg, sources, items, posters, origins):
    have = {origins.get(i["file"]) for i in items}
    found = []
    for f in sources:
        if f["path"] in have:
            continue
        name, busy = f["name"], f["download"]
        info = describe(Path(name).stem, str(Path(f["path"]).with_name(name)), cfg["source_dir"])
        found.append(
            {
                **info,
                "file": name,
                "url": file_id(f["path"]),
                "converted": False,
                "subs": [],
                "burned": False,
                "size": f["size"],
                "length": 0 if busy else origins.length(f["path"]),
                "added": int(f["mtime"]),
                "source": None if busy else origins.web_source(f["path"], cfg["source_dir"]),
                "download": busy,
                "poster": posters.url(info),
                "genres": posters.genres(info),
                "key": posters.key(info),
            }
        )
    return found


def build_library(cfg, posters, origins):
    files = media_files(cfg["media_dir"])
    names = sorted(files)
    items = []
    subtitles = {n[:-4].lower(): [] for n in names if n.lower().endswith(".mp4")}
    for n in names:
        if n.lower().endswith(".srt"):
            # Film.en.forced.2.srt -> Film
            stem = n[:-4].lower()
            for _ in range(4):
                if stem in subtitles:
                    subtitles[stem].append(n)
                    break
                stem = stem.rpartition(".")[0]
    for name in names:
        if not name.lower().endswith(".mp4") or name.lower().endswith(".tmp.mp4"):
            continue
        stem = name[:-4]
        subs = []
        for other, _, m in subtitle_files(subtitles[stem.lower()], stem):
            label = (m[1] or "sub").upper() + (" forced" if m[2] else "") + (f" {m[3]}" if m[3] else "")
            subs.append({"label": label, "url": urllib.parse.quote(other)})
        subs.sort(key=lambda s: s["label"])
        info = describe(stem, origins.get(name), cfg["source_dir"])
        try:
            stat = files[name].stat()
        except OSError:
            continue
        items.append(
            {
                **info,
                "file": name,
                "url": urllib.parse.quote(name),
                "converted": True,
                "subs": subs,
                "burned": stem.endswith("_subbed"),
                "size": stat.st_size,
                "length": origins.length(str(files[name]), origins.get(name)),
                "added": int(stat.st_mtime),
                "source": origins.web_source(origins.get(name), cfg["source_dir"]),
                "poster": posters.url(info),
                "genres": posters.genres(info),
                "key": posters.key(info),
            }
        )
    return items


def plays_directly(item):
    # every player can show it, nothing has to be converted
    s = item["source"]
    return (
        s["type"] == ".mp4" and s["video"] == "h264" and not s["tenbit"] and s["audio"] in ("aac", "mp3", "")
    )
