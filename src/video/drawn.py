# Subtitles that are drawn into the picture while a video is converted live, for players that can't show any.
# Text is taken out of the file once, or FFmpeg would read all of it again after every skip.
import os
import shutil
import threading
import time
from pathlib import Path

from video import media
from video.converter import IMAGE_SUBS, PARTLY, TEXT_SUBS, decode_text, external_subs

DAYS = 3  # how long they are kept after the last time
PATIENCE = 6  # a video starts without them after this, reading a big file can take minutes
FONTS = (".ttf", ".otf", ".ttc")


def language(stream):
    return media.lang_code(stream.get("tags", {}).get("language"))


def best_track(tracks, wanted):
    # from (number, stream). One without a language is only used when nothing says it is the right one
    def order(found):
        number, stream = found
        shown = stream.get("disposition", {})
        partly = bool(shown.get("forced")) or bool(PARTLY.search(stream.get("tags", {}).get("title", "")))
        return language(stream) != wanted, partly, stream["codec_name"] in IMAGE_SUBS, number

    known = [t for t in tracks if t[1].get("codec_name") in TEXT_SUBS | IMAGE_SUBS]
    return min((t for t in known if language(t[1]) in (wanted, "und")), key=order, default=None)


class Job:
    def __init__(self):
        self.started, self.done, self.found = time.time(), threading.Event(), None


class Drawn:
    def __init__(self, folder, get_cfg, log):
        self.folder, self.get_cfg, self.log = Path(folder), get_cfg, log
        self.lock, self.jobs = threading.Lock(), {}

    def of(self, path, info, wanted):
        # {"picture": track} for pictures, {"folder": ...} with subs.ass and fonts for text.
        # None without any, and while they are not ready yet
        if not wanted or path.startswith("http://"):
            return None
        key = media.file_id(f"{path}|{os.path.getmtime(path)}|{wanted}")
        job = self._job(key, path, info, wanted)
        job.done.wait(max(0, job.started + PATIENCE - time.time()))
        found = job.found
        if found and "folder" in found:
            try:
                os.utime(found["folder"] / "subs.ass")
                os.utime(found["folder"])
            except OSError:
                # someone deleted them, the next one who asks gets them made again
                with self.lock:
                    self.jobs.pop(key, None)
                return None
        return found

    def soon(self, path, info, wanted):
        if wanted and not path.startswith("http://"):
            self._job(media.file_id(f"{path}|{os.path.getmtime(path)}|{wanted}"), path, info, wanted)

    def _job(self, key, path, info, wanted):
        with self.lock:
            if key not in self.jobs:
                self.jobs[key] = job = Job()
                threading.Thread(target=self._work, args=(job, key, path, info, wanted), daemon=True).start()
            return self.jobs[key]

    def _work(self, job, key, path, info, wanted):
        try:
            job.found = self._find(Path(path), info, wanted, self.folder / key)
        except (OSError, RuntimeError) as error:
            self.log(f"Could not get the subtitles of {os.path.basename(path)}", "warning", error)
        finally:
            job.done.set()

    def _find(self, path, info, wanted, folder):
        tracks = [s for s in info["streams"] if s["codec_type"] == "subtitle"]
        found = best_track(list(enumerate(tracks)), wanted)
        beside = None
        if not found or language(found[1]) != wanted:
            beside = self._beside(path, wanted)
        if beside:
            return self._keep(folder, lambda new: self._read(beside, new))
        if not found:
            return None
        number, stream = found
        if stream["codec_name"] in IMAGE_SUBS:
            return {"picture": number}
        return self._keep(folder, lambda new: self._take_out(path, info, number, stream, new))

    def _beside(self, path, wanted):
        # a file with subtitles next to the video, those of converted ones are in a folder of their own
        files = [f for f in (*external_subs(path), *self._ours(path)) if f[1] in (wanted, "und")]
        files.sort(key=lambda f: (f[1] != wanted, bool(PARTLY.search(f[0].stem.replace("_", " ")))))
        return files[0][0] if files else None

    def _ours(self, path):
        folder = Path(self.get_cfg()["media_dir"]) / "Captions"
        found = []
        for file in folder.iterdir() if folder.is_dir() else []:
            name = file.name.lower()
            if name.startswith(path.stem.lower() + ".") and name.endswith(".srt") and ".forced" not in name:
                found.append((file, media.lang_code(name[len(path.stem) + 1 :].split(".")[0])))
        # Film.en.srt before Film.en.2.srt
        return sorted(found, key=lambda f: (len(f[0].name), f[0].name))

    def languages(self, path, info):
        # what people can choose from, in the order of the file
        audio = [language(s) for s in info["streams"] if s["codec_type"] == "audio"]
        known = TEXT_SUBS | IMAGE_SUBS
        tracks = [
            s for s in info["streams"] if s["codec_type"] == "subtitle" and s.get("codec_name") in known
        ]
        beside = [f[1] for f in (*external_subs(path), *self._ours(Path(path)))]
        return {
            "audio": list(dict.fromkeys(audio)),
            "subtitles": list(dict.fromkeys([language(s) for s in tracks] + beside)),
        }

    def _keep(self, folder, make):
        if (folder / "subs.ass").is_file():
            return {"folder": folder}
        self._clean()
        new = folder.with_suffix(".new")
        shutil.rmtree(new, ignore_errors=True)
        (new / "fonts").mkdir(parents=True)
        make(new)
        if not (new / "subs.ass").is_file():
            shutil.rmtree(new, ignore_errors=True)
            raise RuntimeError("FFmpeg could not read them")
        shutil.rmtree(folder, ignore_errors=True)
        new.replace(folder)
        return {"folder": folder}

    def _clean(self):
        for old in self.folder.glob("*") if self.folder.is_dir() else []:
            if time.time() - old.stat().st_mtime > DAYS * 86400:
                shutil.rmtree(old, ignore_errors=True)

    def _ffmpeg(self, args, new):
        start = [self.get_cfg()["ffmpeg"], "-y", "-nostdin", "-loglevel", "error"]
        result = media.run([*start, *args], cwd=new)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", "replace")[-300:])

    def _read(self, file, new):
        copy = new / f"given{file.suffix.lower()}"
        copy.write_text(decode_text(file.read_bytes()), "utf-8")
        self._ffmpeg(["-i", copy.name, "subs.ass"], new)

    def _take_out(self, path, info, number, stream, new):
        # the fonts get names of our own, those in the file can be anything
        fonts = []
        for s in info["streams"]:
            ending = os.path.splitext(s.get("tags", {}).get("filename", ""))[1].lower()
            if s["codec_type"] == "attachment" and ending in FONTS:
                fonts += [f"-dump_attachment:{s['index']}", f"fonts/{s['index']}{ending}"]
        kept = ["-c:s", "copy"] if stream["codec_name"] in ("ass", "ssa") else []
        self._ffmpeg([*fonts, "-i", os.path.abspath(path), "-map", f"0:s:{number}", *kept, "subs.ass"], new)
