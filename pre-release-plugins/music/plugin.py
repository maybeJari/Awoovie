import json
import os
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.plugin_api import DATA, SITE, Plugin, ffmpeg, file_id, probe, read_json, write_json

# what browsers can play as it is
TYPES = (".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav")
COVERS = ("cover", "folder", "front", "album", "albumart")
TRY_AGAIN = 600  # seconds, for songs that could not be read


def from_names(path, root):
    # Artist/Album/03 - Song.mp3, for files without tags
    folders = Path(path).parent.parts[len(Path(root).parts) :]
    m = re.match(r"(?:(\d)-)?(\d{1,3})[ ._-]+(.+)", Path(path).stem)
    return {
        "title": m[3] if m else Path(path).stem,
        "track": int(m[2]) if m else 0,
        "disc": int(m[1] or 1) if m else 1,
        "album": folders[-1] if folders else "",
        "artist": folders[0] if len(folders) > 1 else "",
    }


def number(text):
    m = re.match(r"\d+", str(text or ""))
    return int(m[0]) if m else 0


class Music(Plugin):
    paths = ("/music/", "/music.json")

    def setup(self):
        self.file, self.list_file = DATA / "music.json", SITE / "music.json"
        self.covers = SITE / "covers"
        self.covers.mkdir(exist_ok=True)
        self.known = read_json(self.file, {})
        self.songs, self.text = [], ""
        self.failed = {}  # song: its stamp, and when to try again

    def start(self):
        self.loop(self.refresh, 60, "Could not read the music folder")

    def tab(self, user):
        # people can share the music of their Jellyfin without a folder here
        return bool(self.setting("folder") or self.host.ask("has_music", user))

    def routes(self):
        return [{"at": "music", "folder": self.setting("folder"), "types": TYPES}]

    def playing(self, wanted, user):
        name = self.name_of(wanted)
        return ("listening to", name) if name else None

    def refresh(self):
        root = self.setting("folder")
        files = self._files(root) if root else {}
        self._publish(files, root)
        new = [p for p, stamp in files.items() if self._unread(p, stamp)]
        # songs that are read once more for something an older version did not save are not new
        again = bool(new) and all(self.known.get(p, {}).get("stamp") == files[p] for p in new)
        found, problem = 0, ""
        for start in range(0, len(new), 100):
            part = new[start : start + 100]
            with ThreadPoolExecutor(4) as pool:
                tags = list(pool.map(self._tags, part))
            read = {p: {**t, "stamp": files[p]} for p, t in zip(part, tags) if isinstance(t, dict)}
            for p, t in zip(part, tags):
                if p not in read:
                    self.failed[p], problem = (files[p], time.time() + TRY_AGAIN), t
            if read:
                found += len(read)
                self.known = {**self.known, **read}
                write_json(self.file, self.known)
                self._publish(files, root)
        if found and not again:
            self.log(f"Found {found} new song(s)", "done")
        if len(new) > found:
            self.log(f"Could not read {len(new) - found} song(s), trying again later", "warning", problem)
        gone = [p for p in self.known if p not in files] if files or not root else []
        if gone:
            self.known = {p: t for p, t in self.known.items() if p in files}
            write_json(self.file, self.known)
        if self._make_covers():
            self._publish(files, root)

    def _unread(self, path, stamp):
        known = self.known.get(path, {})
        # 1.2.0-pre_release.1 and older also saved songs they could not read, those have no title
        # 1.3.0-pre_release.1 and older did not save the genre
        if known.get("stamp") == stamp and "title" in known and "genre" in known:
            return False
        failed, again = self.failed.get(path, (None, 0))
        return failed != stamp or time.time() >= again

    @staticmethod
    def _files(root):
        found = {}
        for folder, _, names in os.walk(root):
            for name in names:
                if name.lower().endswith(TYPES) and not name.startswith("."):
                    path = os.path.join(folder, name)
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue
                    found[path] = [stat.st_size, int(stat.st_mtime)]
        return found

    def _tags(self, path):
        try:
            found = probe(path)
        except (OSError, RuntimeError, ValueError) as error:
            return error
        audio = next((s for s in found["streams"] if s["codec_type"] == "audio"), {})
        # ogg files keep their tags on the stream
        tags = {**audio.get("tags", {}), **found["format"].get("tags", {})}
        tags = {k.lower(): str(v).strip() for k, v in tags.items()}
        return {
            "title": tags.get("title", ""),
            "artist": tags.get("artist", ""),
            "album": tags.get("album", ""),
            "band": tags.get("album_artist") or tags.get("albumartist", ""),
            "track": number(tags.get("track") or tags.get("tracknumber")),
            "disc": number(tags.get("disc") or tags.get("discnumber")),
            "year": number(tags.get("date") or tags.get("year")),
            "length": int(float(found["format"].get("duration") or 0)),
            "genre": tags.get("genre", ""),
            "picture": any(s["codec_type"] == "video" for s in found["streams"]),
        }

    def _publish(self, files, root):
        start, songs = os.path.join(root, ""), []
        for path, stamp in files.items():
            known = {k: v for k, v in self.known.get(path, {}).items() if v}
            empty = {"band": "", "year": 0, "length": 0, "picture": False, "genre": ""}
            song = {**empty, **from_names(path, root), **known}
            song["genres"] = [song.pop("genre")] if song["genre"] else []
            song["band"] = song["band"] or song["artist"] or "Unknown Artist"
            song["album"] = song["album"] or "Unknown Album"
            song["cover"] = file_id(f"{song['band']}|{song['album']}".lower())
            parts = path[len(start) :].split(os.sep)
            song.update(
                id=file_id(path),
                url="music/" + "/".join(urllib.parse.quote(p) for p in parts),
                added=stamp[1],
                path=path,
            )
            songs.append(song)
        songs.sort(key=lambda s: (s["band"].lower(), s["album"].lower(), s["disc"], s["track"], s["path"]))
        self.songs = songs
        hidden = ("path", "stamp", "picture")
        ready = {f.stem for f in self.covers.glob("*.jpg")}
        public = [
            {k: v for k, v in s.items() if k not in hidden}
            | {"cover": f"covers/{s['cover']}.jpg" if s["cover"] in ready else None}
            for s in songs
        ]
        text = json.dumps(public)
        if text != self.text:
            write_json(self.list_file, public)
            self.text = text

    def _make_covers(self):
        # one small picture for each album, from the folder or from inside a song
        albums, made = {}, 0
        for song in self.songs:
            albums.setdefault(song["cover"], []).append(song)
        for name, songs in albums.items():
            target, none = self.covers / f"{name}.jpg", self.covers / f"{name}.none"
            if target.exists() or none.exists() and time.time() - none.stat().st_mtime < 86400:
                continue
            source = self._picture_in(Path(songs[0]["path"]).parent)
            source = source or next((s["path"] for s in songs if s["picture"]), "")
            if source and self._shrink(source, target):
                none.unlink(missing_ok=True)
                made += 1
            else:
                none.touch()
        return made

    @staticmethod
    def _picture_in(folder):
        try:
            pictures = [p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
        except OSError:
            return ""
        return next((str(p) for name in COVERS for p in pictures if p.stem.lower() == name), "")

    def _shrink(self, source, target):
        args = ["-y", "-nostdin", "-loglevel", "error", "-i", source, "-map", "0:v:0", "-frames:v", "1"]
        size = ["-vf", "scale='min(420,iw)':-2", "-q:v", "4", str(target)]
        return not ffmpeg([*args, *size]).returncode and target.exists()

    def name_of(self, wanted):
        song = next((s for s in self.songs if s["id"] == wanted), None)
        return f"{song['title']} by {song['artist'] or song['band']}" if song else ""
