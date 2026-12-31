import os
import threading
import time

from core.plugin_api import (
    ffmpeg,
    file_id,
    library_items,
    mark_opened,
    original_of,
    path_of,
    playlist_of,
    shown,
    stream_piece,
)

AHEAD = 3  # pieces that are ready before they are shown, players wait for that many
KEEP = 4  # older ones that stay in the list, for players that are a bit behind
DRIFT = 3  # seconds it may be off before it jumps
STILLS = 6  # pictures to keep
NO_LOOK = ("", "")  # the languages for audio and subtitles, when nobody chose any
FIT = "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
# the sign for a pause
BARS = ",".join(
    f"drawbox=x=iw/2{side}:y=ih*0.42:w=ih*0.03:h=ih*0.16:color=white@0.8:t=fill"
    for side in ("-ih*0.05", "+ih*0.02")
)


def place_of(i):
    # what a room calls the video it is watching, the same as placeKey() on the page
    number = i["file"] if i["episode"] is None else i["episode"]
    return i["key"] if i["season"] is None else f"{i['key']}|{i['season']}|{number}"


def file_of(place):
    # the best file for it
    items, pending = library_items()
    ready = items + [i for i in pending if i["source"] and not i["download"]]
    return next((i for i in ready if place_of(i) == place and shown(i)), None)


def chosen(look):
    # an app from before can't do this, and doesn't offer it
    return dict(zip(("audio", "subtitles"), look)) if any(look) else {}


def source_of(item, look=NO_LOOK):
    # a converted file only has one language, and its subtitles are not in it. Anime and what is in another
    # language than the preferred subtitles need those as well.
    needs = item.get("drawn") or item.get("anime") or any(look)
    original = original_of(item) if item["converted"] and needs else ""
    return original if original and os.path.isfile(original) else path_of(item)


class Party:
    # A watch party as a live video, for players that can't be told to pause or skip. Time is cut in slots as
    # long as one piece, and what each will show is decided a little ahead. While the party is paused that is
    # a picture of where it is.
    def __init__(self, room, find, folder, look=lambda: NO_LOOK):
        self.room, self.find, self.folder, self.look = room, find, folder, look
        self.lock, self.drawing = threading.Lock(), threading.Lock()
        self.slots, self.cuts = [], 0
        self.files, self.stills, self.lost = {}, {}, set()
        self.seconds = 4

    # ---- for when the app starts again, players ask for what was in their list

    SAVED = ("room", "slots", "cuts", "files", "stills")

    def saved(self):
        with self.lock:
            return {name: getattr(self, name) for name in self.SAVED}

    def restore(self, saved):
        for name in self.SAVED:
            setattr(self, name, saved[name])

    # ---- the list of pieces

    def playlist(self):
        with self.lock:
            state = self.find()
            if state:
                self._go_on(state, time.monotonic())
            elif not self.slots:
                raise LookupError("This watch party has ended")
            lines = ["#EXTM3U", "#EXT-X-VERSION:6", f"#EXT-X-TARGETDURATION:{self.seconds + 1}"]
            lines += [f"#EXT-X-MEDIA-SEQUENCE:{self.slots[0]['slot']}"]
            lines += [f"#EXT-X-DISCONTINUITY-SEQUENCE:{self.cuts}", "#EXT-X-INDEPENDENT-SEGMENTS"]
            for slot in self.slots:
                lines += ["#EXT-X-DISCONTINUITY"] if slot["cut"] else []
                lines += [f"#EXTINF:{slot['seconds']:.3f},", f"{slot['code']}.{slot['number']}.ts"]
            return "\n".join(lines + ([""] if state else ["#EXT-X-ENDLIST", ""]))

    def planned(self):
        # for how many seconds from now it is decided what they will show
        with self.lock:
            until = (self.slots[-1]["slot"] + 1) * self.seconds if self.slots else 0
        return max(0, until - time.monotonic())

    def over(self, state):
        # whether the rest of the video in this room is on its way already
        code = self._file(state["file"])
        length = sum(self.files[code]["pieces"]) if code else 0
        return bool(code) and state["playing"] and state["at"] + self.planned() >= length - 0.5

    def _go_on(self, state, now):
        current = int(now // self.seconds)
        if self.slots and self.slots[-1]["slot"] < current - 1:
            self._drop(len(self.slots))  # nobody has watched for a while
        start = self.slots[-1]["slot"] + 1 if self.slots else current
        for slot in range(start, current + AHEAD + 1):
            self.slots.append({"slot": slot, **self._choose(state, slot * self.seconds - now)})
        self._drop(sum(s["slot"] < current - KEEP for s in self.slots))

    def _drop(self, count):
        self.cuts += sum(s["cut"] for s in self.slots[:count])
        del self.slots[:count]

    def _choose(self, state, later):
        # what is on in so many seconds, when nobody presses anything
        last = self.slots[-1] if self.slots else {"code": "", "number": -1}
        code = self._file(state["file"])
        # waiting for someone who is loading is over soon
        at = state["at"] + (max(0, later) if state["playing"] else 0)
        pieces = self.files[code]["pieces"] if code else []
        if state["playing"] and pieces:
            number = last["number"] + 1
            follows = last["code"] == code and abs(number * self.seconds - at) <= DRIFT
            if not follows:
                number = round(at / self.seconds)
            if number < len(pieces):
                return {"code": code, "number": number, "seconds": pieces[number], "cut": not follows}
        still = "s" + file_id(f"{code}|{at:.0f}|{state['playing']}" if code else "nothing")
        if code and state["playing"]:
            still = "s" + file_id(f"{code}|end")
        self.stills[still] = {"code": code, "at": at, "bars": not state["playing"]}
        while len(self.stills) > STILLS:
            del self.stills[next(iter(self.stills))]
        same = last["code"] == still
        number = last["number"] + 1 if same else 0
        return {"code": still, "number": number, "seconds": self.seconds, "cut": not same}

    def _file(self, place):
        item = file_of(place)
        look = self.look()
        path = source_of(item, look) if item else ""
        if not path or path in self.lost:
            return ""
        code = file_id(path + "|".join(look))
        if code not in self.files:
            try:
                listed = playlist_of([(path, "")], "", **chosen(look)).splitlines()
            except RuntimeError:
                self.lost.add(path)
                return ""
            pieces = [float(line[8:].rstrip(",")) for line in listed if line.startswith("#EXTINF:")]
            about = {"path": path, "original": original_of(item) or "", "look": look}
            self.files[code] = {**about, "pieces": pieces}
            mark_opened(item)
        return code

    # ---- the pieces themselves

    def piece(self, code, number):
        if code in self.files:
            file = self.files[code]
            # everyone sees the same, so they count as one viewer
            viewer = f"party-{self.room}"
            return stream_piece(file["path"], viewer, number, file["original"], **chosen(file["look"]))
        with self.lock:
            still = self.stills.get(code)
        if not still:
            raise LookupError("This part is not there anymore")
        file = self._draw(code, still)
        # each goes on where the one before it stopped
        moved = ["-output_ts_offset", str(number * self.seconds), "-muxdelay", "0", "-muxpreload", "0"]
        return self._run(["-i", str(file), "-c", "copy", *moved, "-f", "mpegts", "pipe:1"])

    @staticmethod
    def _run(args):
        return ffmpeg(["-nostdin", "-loglevel", "error", *args]).stdout

    def _draw(self, code, still):
        with self.drawing:
            file = self.folder / f"{code}.ts"
            if file.is_file():
                return file
            self.folder.mkdir(parents=True, exist_ok=True)
            for old in self.folder.glob("*.ts"):
                if time.time() - old.stat().st_mtime > 3600:
                    old.unlink(missing_ok=True)
            picture, source = file.with_suffix(".png"), []
            if still["code"]:
                path = self.files[still["code"]]["path"]
                look = f"{FIT},{BARS}" if still["bars"] else FIT
                take = ["-ss", f"{still['at']:.2f}", "-i", path, "-frames:v", "1", "-vf", look]
                self._run([*take, "-update", "1", "-y", str(picture)])
                if picture.is_file():
                    source = ["-loop", "1", "-framerate", "25", "-i", str(picture)]
            source = source or ["-f", "lavfi", "-i", "color=black:s=1280x720:r=25"]
            args = [*source, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(self.seconds)]
            args += ["-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-profile:v", "high"]
            args += ["-bf", "0", "-g", "600", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
            part = file.with_suffix(".part")
            self._run([*args, "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", "-y", str(part)])
            picture.unlink(missing_ok=True)
            part.replace(file)
            return file
