import json
import math
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path

from video import downloads as downloading
from website import hosting
from video import media
from video.converter import EXTERNAL_SUBS, Converter, external_subs, find_gpu
from video.intros import Intros
from core.pluginhost import host
from video.posters import Posters
from core.settings import DATA, SITE, config, log

changed = threading.Event()
lookup = threading.Event()
refresh_lock = threading.RLock()
origins = media.Origins(DATA / "originals.json")
converter = Converter(
    lambda: dict(config), log, lambda: conversion_done(), origins, lambda cfg, path: for_file(cfg, path)
)
posters = Posters(DATA, SITE, lambda: config, log)
intros = Intros(DATA / "intros.json", lambda: config, log)
skipped = set(media.read_json(DATA / "skipped.json", []))  # deleted by user, don't auto convert again
opened = media.read_json(DATA / "opened.json", {})  # when each converted file was last watched
opened_lock = threading.Lock()
downloads = downloading.Downloads(DATA / "complete.json")


scanned = {"time": 0, "files": []}
scan_lock = threading.Lock()


def scan(age=5):
    # reading every folder takes a while on a slow disk, so several askers share one round
    with scan_lock:
        if time.time() - scanned["time"] > age:
            scanned.update(files=media.list_sources(config, origins, downloads), time=time.time())
        return [dict(f) for f in scanned["files"]]


def title_info(path, name=None):
    path = Path(path)
    info = media.describe(
        Path(name or path.name).stem, str(path.with_name(name or path.name)), config["source_dir"]
    )
    return {
        "title": info["title"],
        "year": info["year"],
        "season": info["season"],
        "episode": info["episode"],
        "poster": posters.url(info),
    }


def mark_opened(name):
    # returns True when it was not opened for a while
    if not media.find_file(config["media_dir"], name):
        return False
    with opened_lock:
        if time.time() - opened.get(name, 0) > 600:
            opened[name] = int(time.time())
            media.write_json(DATA / "opened.json", opened)
            return True
    return False


def days_left(item):
    # None means it stays. Files without an original can't be made again, so they always do.
    limit = int(config["delete_days"])
    if limit <= 0 or not os.path.isfile(origins.get(item["file"]) or "-"):
        return None
    last = max(opened.get(item["file"], time.time()), item["added"])
    return limit - (time.time() - last) / 86400


def is_old(item):
    left = days_left(item)
    return left is not None and left <= 0


def delete_unopened(items):
    with opened_lock:
        names = {i["file"] for i in items}
        # files seen for the first time start counting now
        fresh = {n: opened.get(n, int(time.time())) for n in names}
        if fresh != opened:
            opened.clear()
            opened.update(fresh)
            media.write_json(DATA / "opened.json", opened)
    busy = {j["path"] for j in list(converter.jobs) if j["state"] in ("queued", "running")}
    old = [i["file"] for i in items if is_old(i) and origins.get(i["file"]) not in busy]
    if old:
        log(f"{len(old)} file(s) not opened for {config['delete_days']} days", "warning", ", ".join(old))
        delete_files(old)


latest = {"text": "", "time": 0, "lists": None}
own_audio = {}  # the paths of files with a setting of their own for the audio, and which one
captioned = set()  # the paths of files that the website has subtitles for
SUBTITLES = "en"  # for those with audio of their own, when the owner did not choose a language
subs_beside = {}  # folder -> when it changed, whether it has subtitles, and their languages for each video
file_key = str  # web.py gives the real one


def with_key(url):
    return f"{url}?key={file_key(urllib.parse.unquote(url))}"


def for_website(item):
    if not item["converted"]:
        return item
    subs = [{**s, "url": with_key(s["url"])} for s in item["subs"]]
    return {**item, "play": with_key(item["url"]), "subs": subs}


def shown(item):
    # the plugins for movies, series and anime decide what people see
    return bool(host.ask("shows_item", item))


def refresh():
    with refresh_lock:
        sources = scan(age=0)
        items = media.build_library(config, posters, origins)
        for item in items:
            left = days_left(item)
            item["days"] = None if left is None else max(1, math.ceil(left))
        pending = media.pending_items(config, sources, items, posters, origins)
        paths = {media.file_id(f["path"]): f["path"] for f in sources}
        files = media.media_files(config["media_dir"])
        find_intros, found = host.value("series", "find_intros", False), []
        for item in items + pending:
            path = origins.get(item["file"]) if item["converted"] else paths[item["url"]]
            item["anime"] = False
            found.append((item, path))
            if item["episode"] is not None and find_intros:
                item["intro"] = intros.of(path, str(files.get(item["file"], "")))
        host.tell("mark", found)
        special, has_subs = {}, set()
        for item, path in found:
            both = {p for p in (path, str(files.get(item["file"], ""))) if p}
            kind = audio_setting(item, path)
            item["korean"] = kind == "korean_audio"
            if kind:
                special.update(dict.fromkeys(both, kind))
            if item["subs"]:
                has_subs |= both
        own_audio.clear()
        own_audio.update(special)
        captioned.clear()
        captioned.update(has_subs)
        for item, path in found:
            item.update(languages(item, str(files[item["file"]]) if item["converted"] else path))
        listed = items + (pending if config["show_pending"] else [])
        public = [for_website(i) for i in listed if shown(i)]
        text = json.dumps(public)
        if text != latest["text"]:
            media.write_json(SITE / "library.json", public)
            hosting.library_changed.set()
        latest.update(text=text, time=time.time(), lists=(items, pending))
        return items, pending


KOREAN = re.compile(r"korean( (movies|films|series|shows|dramas|tv))?|k-?dramas?", re.I)


def audio_setting(item, path):
    # anime and Korean titles are heard in their own language
    if item["anime"]:
        return "anime_audio"
    folders = Path(path).parent.parts[len(Path(config["source_dir"]).parts) :]
    if any(KOREAN.fullmatch(n) for n in folders):
        return "korean_audio"
    spoken = origins.languages(path)[0]
    made_in = posters.language(item) or (spoken[0] if spoken else "")
    return "korean_audio" if made_in == "ko" else ""


def audio_of(cfg, path):
    return cfg.get(own_audio.get(path)) or cfg["audio_language"]


def preferred_subtitles():
    return media.lang_code(config["subtitle_language"].strip()).replace("und", "")


def subtitles_of(path):
    return preferred_subtitles() or (SUBTITLES if path in own_audio else "")


def beside(path):
    # the languages of the subtitle files next to a video. Folders are only read again when they changed.
    folder = os.path.dirname(path)
    try:
        stamp = os.stat(folder).st_mtime_ns
        known = subs_beside.get(folder)
        if not known or known[0] != stamp:
            names = [n.lower() for n in os.listdir(folder)]
            some = any(n in ("subs", "subtitles") or Path(n).suffix in EXTERNAL_SUBS for n in names)
            known = subs_beside[folder] = stamp, some, {}
        if known[1] and path not in known[2]:
            known[2][path] = [language for _, language in external_subs(path)]
        return known[2].get(path, [])
    except OSError:
        return []


def languages(item, path):
    # what people get when they choose nothing. spoken is the audio, captions the subtitles on the website and
    # drawn the ones in the picture where a player can't show them. "und" is an unknown one.
    audio, written = origins.languages(path)
    as_it_is = item["converted"] or (item["source"] and media.plays_directly(item))
    wanted = media.lang_code(audio_of(config, path))
    spoken = wanted if wanted in audio and not as_it_is else audio[0] if audio else ""
    subtitles, drawn = subtitles_of(path), ""
    if subtitles and subtitles != spoken and not item["burned"]:
        if item["converted"]:
            labels = [s["label"].lower() for s in item["subs"] if "forced" not in s["label"]]
            written = [n.split()[0].replace("sub", "und") for n in labels]
        elif subtitles not in written:
            written = written + beside(path)
        drawn = next((n for n in (subtitles, "und") if n in written), "")
    if item["converted"]:
        # these have files with subtitles, the page picks one
        captions = preferred_subtitles()
    else:
        captions = "" if as_it_is else drawn
    return {"spoken": spoken, "captions": captions, "drawn": drawn}


def languages_for(anime=False, korean=False):
    # what the settings say about a title that a plugin brings along, empty when they leave it open
    kind = "anime_audio" if anime else "korean_audio" if korean else "audio_language"
    audio = media.lang_code(config[kind] or config["audio_language"]).replace("und", "")
    own = SUBTITLES if anime or korean else ""
    return {"audio": audio, "subtitles": preferred_subtitles() or own}


hosting.languages_for = languages_for


def for_file(cfg, path):
    if latest["lists"] is None:
        refresh()
    return {**cfg, "audio_language": audio_of(cfg, path)}


def look_of(cfg, path, kind):
    # the settings for playing it live, and the language of subtitles to draw into the picture. The website
    # shows the ones of converted files by itself.
    if path.startswith("http://"):
        # from the server of someone, the plugin that has it knows more. Those have files with subtitles too
        found = host.ask("look_of", path) or {"audio": "", "subtitles": ""}
        audio = found["audio"] or cfg["audio_language"]
        return {**cfg, "audio_language": audio}, "" if kind == "m4s" else found["subtitles"]
    cfg = for_file(cfg, path)
    return cfg, "" if kind == "m4s" and path in captioned else subtitles_of(path)


def recent():
    return latest["lists"] if latest["lists"] and time.time() - latest["time"] < 45 else refresh()


def conversion_done():
    try:
        refresh()
    except Exception as error:
        log("Could not update the web page", "error", error)
    changed.set()


def report_gpu():
    names = {"h264_nvenc": "NVIDIA", "h264_qsv": "Intel", "h264_amf": "AMD"}
    found = find_gpu(config["ffmpeg"]) if config["use_gpu"] else ""
    log(f"Re-encoding uses the {names[found]} graphics card" if found else "Re-encoding uses the processor")


def tidy():
    try:
        moved = media.tidy(config, origins)
        if moved:
            log(f"Sorted {moved} file(s) into {', '.join(media.FOLDERS)}", "done")
    except OSError as error:
        log("Could not sort the converted files into folders", "warning", error)


def background():
    sizes, cleaned = {}, 0
    while True:
        try:
            items, _ = refresh()
            if time.time() - cleaned > 1800:
                cleaned = time.time()
                tidy()
                delete_unopened(items)
            if config["auto_convert"]:
                for f in scan():
                    settled = time.time() - f["mtime"] >= float(config["settle_minutes"]) * 60
                    if (
                        not f["converted"]
                        and f["path"] not in skipped
                        and settled
                        and downloads.ready(f)
                        and sizes.get(f["path"]) == f["size"]
                        and converter.state_of(f["path"]) is None
                    ):
                        converter.add(f["path"])
                    sizes[f["path"]] = f["size"]
        except Exception as error:
            log("Could not look for new files", "error", error)
        changed.wait(30)
        changed.clear()


def details():
    while True:
        try:
            converted = [
                str(path)
                for name, path in media.media_files(config["media_dir"]).items()
                if name.lower().endswith(".mp4") and not name.lower().endswith(".tmp.mp4")
            ]
            origins.probe_new(config, [f["path"] for f in scan() if not f["download"]] + converted)
            items, pending = refresh()
            posters.shrink_old()
            posters.fetch_missing(items + pending)
            refresh()
            while host.ask("learn", items + pending) and not lookup.is_set():
                refresh()
            while posters.find_details(items + pending) and not lookup.is_set():
                refresh()
        except Exception as error:
            log("Could not read file details", "warning", error, simple=False)
        lookup.wait(30)
        lookup.clear()


def watch_downloads():
    while True:
        try:
            if downloads.check(scan()):
                changed.set()
                lookup.set()
        except Exception as error:
            log("Could not check downloads", "warning", error, simple=False)
        time.sleep(6 if downloads.almost() else 15)


def start_converting(paths, burn=""):
    allowed = {f["path"] for f in scan()}
    for path in paths:
        if path in allowed:
            skipped.discard(path)
            converter.add(path, burn)
    media.write_json(DATA / "skipped.json", sorted(skipped))


def convert_next(path, playing):
    # gets the next episodes ready while someone watches this one
    try:
        items, pending = recent()
        current = next((i for i in items if origins.get(i["file"]) == path), None) or next(
            (i for i in pending if i["url"] == media.file_id(path)), None
        )
        if not current or current["season"] is None or current["episode"] is None:
            return
        place, episodes = (current["season"], current["episode"]), {}
        for item in items + pending:
            if item["key"] == current["key"] and item["episode"] is not None:
                episodes.setdefault((item["season"], item["episode"]), []).append(item)
        following = sorted(e for e in episodes if e > place)[: host.value("series", "convert_ahead", 0)]
        paths = {media.file_id(f["path"]): f["path"] for f in scan() if not f["download"]}
        for episode in following:
            files = episodes[episode]
            if any(f["converted"] for f in files):
                continue
            found = paths.get(files[0]["url"])
            if found and not playing(found) and converter.state_of(found) in (None, "done"):
                log(f"Next episode up: {files[0]['file']}", "work")
                start_converting([found])
    except Exception as error:
        log("Could not convert the next episodes", "warning", error)


def seasons():
    # one file of every episode, season by season, to compare how they start
    items, pending = recent()
    files = media.media_files(config["media_dir"])
    sources = {media.file_id(f["path"]): f["path"] for f in scan() if not f["download"]}
    found = {}
    for item in items + pending:
        if item["episode"] is None:
            continue
        path = origins.get(item["file"]) if item["converted"] else sources.get(item["url"])
        if item["converted"] and not os.path.isfile(path or "-"):
            path = str(files.get(item["file"], ""))
        if path:
            found.setdefault((item["key"], item["season"]), {}).setdefault(item["episode"], path)
    return [[episodes[n] for n in sorted(episodes)] for episodes in found.values()]


def delete_files(names):
    items = [i for i in refresh()[0] if i["file"] in set(names)]
    deleted, errors = media.delete_converted(config, items)
    skipped.update(filter(None, map(origins.get, deleted)))
    origins.change(remove=set(deleted))
    media.write_json(DATA / "skipped.json", sorted(skipped))
    refresh()
    log(f"Deleted {len(deleted)} converted file(s)", "warning", ", ".join(deleted))
    if errors:
        raise RuntimeError(" ".join(errors))
