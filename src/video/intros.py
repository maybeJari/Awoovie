import json
import os
import re
import struct
from collections import Counter

from video import media

LISTEN = 600  # seconds from the start of an episode
STEP = 0.1238  # seconds between two numbers of a fingerprint
SHORTEST, LONGEST = 15, 150
PARTNERS = 4  # how many other episodes one is compared with
NAMES = re.compile(r"\s*(intro|opening|op|opening credits|opening theme|title sequence|main title)s?\b", re.I)


def alike(a, b):
    return bin(a ^ b).count("1") <= 6


def common_part(one, two):
    # the longest sound that is in both, as (start in one, start in two, length)
    places = {}
    for i, value in enumerate(two):
        places.setdefault(value, []).append(i)
    shifts = Counter()
    for i, value in enumerate(one):
        found = places.get(value, ())
        if len(found) < 20:  # silence is everywhere
            shifts.update(j - i for j in found)
    best, gap = (0, 0, 0), int(3 / STEP)
    for shift, _ in shifts.most_common(12):
        start = last = None
        for i in range(max(0, -shift), min(len(one), len(two) - shift)):
            if not alike(one[i], two[i + shift]):
                continue
            if last is None or i - last > gap:
                start = i
            last = i
            if last - start > best[2]:
                best = (start, start + shift, last - start)
    return tuple(n * STEP for n in best)


class Intros:
    def __init__(self, file, get_cfg, log):
        self.file, self.get_cfg, self.log = file, get_cfg, log
        self.known = media.read_json(file, {})
        self.heard = {}  # fingerprints of the season that is looked at
        self.works = None

    def of(self, *paths):
        return next((k["intro"] for p in paths if (k := self.known.get(p)) and k["intro"]), None)

    @staticmethod
    def _stamp(path):
        try:
            stat = os.stat(path)
            return [stat.st_size, int(stat.st_mtime)]
        except OSError:
            return None

    def _save(self, path, stamp, intro, partners=0):
        intro = [round(n, 1) for n in intro] if intro else None
        self.known = {**self.known, path: {"stamp": stamp, "intro": intro, "partners": partners}}
        media.write_json(self.file, self.known)

    def find_next(self, seasons):
        # looks at one season, returns False when there is nothing left to do
        for paths in seasons:
            stamps = {p: s for p in paths if (s := self._stamp(p))}
            if len(stamps) < 2:
                continue
            todo = [p for p in stamps if self._needs(p, stamps)]
            if todo:
                self._look_at(todo, stamps)
                return True
        return False

    def _needs(self, path, stamps):
        known = self.known.get(path)
        if not known or known["stamp"] != stamps[path]:
            return True
        # more episodes have arrived to compare it with
        return not known["intro"] and known["partners"] < min(PARTNERS, len(stamps) - 1)

    def _look_at(self, todo, stamps):
        self.heard, paths, found = {}, list(stamps), 0
        for path in todo:
            place, others = paths.index(path), min(PARTNERS, len(stamps) - 1)
            intro = self._from_chapters(path)
            # the ones next to it have the same intro more likely than the ones far away
            near = sorted((p for p in paths if p != path), key=lambda p: abs(paths.index(p) - place))
            for other in near[:others] if not intro and self._can_listen() else ():
                start, _, length = common_part(self._listen(path), self._listen(other))
                # the last numbers of a part already hear a bit of what follows
                if SHORTEST <= length + 1.5 <= LONGEST:
                    intro = (start if start > 1 else 0, start + length + 1.5)
                    break
            self._save(path, stamps[path], intro, others)
            found += bool(intro)
        self.heard = {}
        if found:
            self.log(f"Found the intro of {found} episode(s)", "done", todo[0], simple=False)

    def _from_chapters(self, path):
        args = ["-v", "error", "-show_chapters", "-of", "json", path]
        try:
            chapters = json.loads(media.run([self.get_cfg()["ffprobe"], *args]).stdout).get("chapters", [])
        except (OSError, ValueError):
            return None
        for c in chapters:
            start, end = float(c.get("start_time") or 0), float(c.get("end_time") or 0)
            if NAMES.match(c.get("tags", {}).get("title", "")) and 5 <= end - start <= LONGEST * 2:
                return start, end
        return None

    def _can_listen(self):
        if self.works is None:
            answer = media.run([self.get_cfg()["ffmpeg"], "-hide_banner", "-muxers"]).stdout
            self.works = b"chromaprint" in answer
            if not self.works:
                self.log("This FFmpeg can't compare sound, so only marked intros are found", simple=False)
        return self.works

    def _listen(self, path):
        if path not in self.heard:
            args = ["-nostdin", "-loglevel", "error", "-t", str(LISTEN), "-i", path, "-map", "0:a:0"]
            sound = [
                "-ac",
                "1",
                "-ar",
                "11025",
                "-threads",
                "1",
                "-f",
                "chromaprint",
                "-fp_format",
                "raw",
                "-",
            ]
            data = media.run([self.get_cfg()["ffmpeg"], *args, *sound], gentle=True).stdout
            self.heard[path] = struct.unpack(f"<{len(data) // 4}I", data[: len(data) // 4 * 4])
        return self.heard[path]
