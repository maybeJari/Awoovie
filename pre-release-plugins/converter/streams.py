# converts videos with FFmpeg while they play, in pieces of a few seconds
import math
import os
import struct
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from core.plugin_api import Busy, Moved, app_setting, gpu_encoder, play_settings, probe

from .drawn import language

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
SECONDS = 4  # length of one piece
AHEAD, KEEP = 8, 20  # pieces to make in advance, and to keep in memory
IDLE = 60  # a stream nobody asks anything from ends after this
QUIET = 120  # the log says a video stopped after this, a player often comes back for more
# some players load minutes at once and are silent while they show them, but not longer than this
LOADED = 600
MAX_MBPS = 8
TS_VIDEO, TS_TABLES = 0x100, (0, 0x1000)
CONTAINERS = (b"moov", b"trak", b"mdia", b"moof", b"traf")


def boxes(data, start=0, end=None):
    # walks the mp4 structure, yields (type, where the content starts)
    end = len(data) if end is None else end
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        if size < 8:
            return
        yield kind, start + 8
        if kind in CONTAINERS:
            yield from boxes(data, start + 8, start + size)
        start += size


def timescales(moov):
    scales, track = {}, 0
    for kind, at in boxes(moov):
        if kind == b"tkhd":
            track = struct.unpack_from(">I", moov, at + (20 if moov[at] else 12))[0]
        elif kind == b"mdhd":
            scales[track] = struct.unpack_from(">I", moov, at + (20 if moov[at] else 12))[0]
    return scales


def move(moof, scales, seconds):
    # ffmpeg counts from zero after a skip, so add the real position. Returns the video time.
    moof, track, shown = bytearray(moof), 0, None
    for kind, at in boxes(moof):
        if kind == b"tfhd":
            track = struct.unpack_from(">I", moof, at + 4)[0]
        elif kind == b"tfdt":
            form = ">Q" if moof[at] else ">I"
            value = struct.unpack_from(form, moof, at + 4)[0] + seconds * scales[track]
            struct.pack_into(form, moof, at + 4, value)
            if shown is None:
                shown = value / scales[track]
    return bytes(moof), shown or 0


def read_box(pipe):
    head = pipe.read(8)
    if len(head) < 8:
        return b"", b""
    size, kind = struct.unpack(">I4s", head)
    body = pipe.read(size - 8)
    return (kind, head + body) if len(body) == size - 8 else (b"", b"")


def ts_time(packet):
    # the time of a ts packet that starts a keyframe, otherwise None
    if not packet[1] & 0x40 or not packet[3] & 0x20 or not packet[4] or not packet[5] & 0x40:
        return None
    b = packet[5 + packet[4] + 9 :]
    return ((b[0] & 14) << 29 | b[1] << 22 | (b[2] & 254) << 14 | b[3] << 7 | b[4] >> 1) / 90000


def length(info):
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    tag = next((v for k, v in video.get("tags", {}).items() if k.upper().startswith("DURATION")), "")
    try:
        if video.get("duration"):
            return float(video["duration"])
        h, m, s = tag.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return float(info.get("format", {}).get("duration") or 0)


def wanted_audio(audio_language, info):
    # the number of the audio track to use, and the track itself
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    known = [language(s) for s in audio]
    number = known.index(audio_language) if audio_language != "und" and audio_language in known else 0
    return number, audio[number] if audio else {}


def spent(since, until):
    minutes = round((until - since) / 60)
    return "less than a minute" if minutes < 1 else f"{minutes} minute{'' if minutes == 1 else 's'}"


def title(path):
    return "a shared video" if path.startswith("http://") else os.path.basename(path)


class Stream:
    def __init__(self, audio, path, kind, info, gpu, log, drawn=None, choice=("", "")):
        self.kind = kind  # m4s for browsers, ts for everything else
        self.drawn = drawn  # subtitles for in the picture
        self.late = None  # those that were ready after it began, for the next piece
        self.choice = choice  # the languages someone picked for audio and subtitles
        self.viewers = {}
        # gpu has the name of the encoder and its settings
        self.audio, self.path, self.info, self.gpu, self.log = audio, path, info, gpu, log
        self.changed = threading.Condition()
        self.process = None
        self.run = 0
        self.first = self.next = self.wanted = 0
        self.ended = self.failed = self.closed = False
        self.header, self.parts = b"", {}
        self.used = self.started = time.time()

    def arguments(self, start):
        gpu, settings = self.gpu
        video = next(s for s in self.info["streams"] if s["codec_type"] == "video")
        limit = min(float(app_setting("max_mbps")) or MAX_MBPS, MAX_MBPS)
        args = [app_setting("ffmpeg"), "-nostdin", "-loglevel", "error"]
        args += ["-hwaccel", "auto"] if gpu else []
        if self.path.startswith("http://"):
            args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        args += ["-ss", str(start), "-i", self.path]
        if gpu:
            args += ["-c:v", gpu, *settings]
        else:
            args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-sc_threshold", "0"]
        if gpu in ("", "h264_nvenc"):
            args += ["-maxrate", f"{limit}M", "-bufsize", f"{limit * 2}M"]
        size = "scale='min(1920,iw)':'min(1080,ih)'"
        look = f"{size}:force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p"
        if self.drawn and "picture" in self.drawn:
            both = f"[0:{video['index']}][0:s:{self.drawn['picture']}]overlay,{look}[v]"
            args += ["-filter_complex", both, "-map", "[v]"]
        else:
            # they go by the time in the whole video, after a skip it counts from zero
            text = f",setpts=PTS+{start}/TB,subtitles=subs.ass:fontsdir=fonts,setpts=PTS-{start}/TB"
            args += ["-map", f"0:{video['index']}", "-vf", look + (text if self.drawn else "")]
        args += ["-profile:v", "high", "-bf", "0", "-g", "600"]
        args += ["-force_key_frames", f"expr:gte(t,n_forced*{SECONDS})"]
        number, track = wanted_audio(self.audio, self.info)
        if track:
            args += ["-map", f"0:a:{number}", "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000"]
            args += ["-af", "aresample=async=1:first_pts=0"]
        args += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
        if self.kind == "ts":
            args += ["-output_ts_offset", str(start), "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts"]
        else:
            args += ["-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-f", "mp4"]
        return args + ["pipe:1"]

    def _start(self, number):
        self._kill()
        self.run += 1
        self.first = self.next = number
        self.ended = self.failed = False
        self.process = subprocess.Popen(
            self.arguments(number * SECONDS),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.drawn.get("folder") if self.drawn else None,
            creationflags=NO_WINDOW,
        )
        threading.Thread(target=self._read, args=(self.process, self.run, number), daemon=True).start()

    def _kill(self):
        if self.process and self.process.poll() is None:
            self.process.kill()

    def _read(self, process, run, first):
        errors = []
        reader = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
        reader.start()
        (self._read_ts if self.kind == "ts" else self._read_mp4)(process.stdout, run, first)
        process.kill()
        process.stdout.close()
        process.wait()
        reader.join(2)
        with self.changed:
            if run != self.run or self.closed:
                return
            if self.next == first:
                text = b"".join(errors).decode("utf-8", "replace").strip()[-300:]
                if self.gpu[0]:
                    self.log(
                        f"The graphics card could not play {title(self.path)}, using the processor",
                        "warning",
                        text,
                    )
                    self.gpu = "", []
                    return self._start(first)
                if text:
                    self.log(f"Could not play {title(self.path)}", "error", text)
                self.failed = True
            self.ended = True
            self.changed.notify_all()

    def _read_mp4(self, pipe, run, first):
        header, scales, moof, shown = b"", {}, b"", 0
        while True:
            kind, box = read_box(pipe)
            if not kind:
                return
            if kind in (b"ftyp", b"moov"):
                header += box
                if kind == b"moov":
                    scales = timescales(box)
                    with self.changed:
                        if run == self.run:
                            self.header = header
                            self.changed.notify_all()
            elif kind == b"moof":
                moof, shown = move(box, scales, first * SECONDS)
            elif kind == b"mdat" and not self._keep(run, int((shown + 0.1) // SECONDS), moof + box):
                return

    def _read_ts(self, pipe, run, first):
        tables, piece, number = {}, [], first
        while True:
            packet = pipe.read(188)
            if len(packet) < 188:
                break
            pid = (packet[1] & 31) << 8 | packet[2]
            if pid in TS_TABLES:
                tables[pid] = packet
            shown = ts_time(packet) if pid == TS_VIDEO else None
            if shown is not None and int((shown + 0.1) // SECONDS) > number:
                if not self._keep(run, number, b"".join(piece)):
                    return
                number = int((shown + 0.1) // SECONDS)
                piece = [tables[pid] for pid in TS_TABLES if pid in tables]
            piece.append(packet)
        if piece:
            self._keep(run, number, b"".join(piece))

    def _keep(self, run, number, data):
        # returns False when the viewer has moved somewhere else
        with self.changed:
            if run != self.run:
                return False
            self.parts[number] = self.parts.get(number, b"") + data if number < self.next else data
            self.next = max(self.next, number + 1)
            self.changed.notify_all()
            # not reading makes ffmpeg wait, so it never runs far ahead of the viewer
            while run == self.run and self.next > self.wanted + AHEAD:
                self.changed.wait(5)
            return run == self.run

    def _wait(self, ready, seconds=45):
        end = time.time() + seconds
        while not ready() and not self.failed and not self.closed and time.time() < end:
            self.changed.wait(1)

    def covers(self, number):
        return number in self.parts or bool(self.process) and self.next <= number <= self.next + 2

    def watching(self):
        return {v for v, seen in self.viewers.items() if time.time() - seen < 60}

    def init(self):
        with self.changed:
            self.used = time.time()
            if not self.header and not self.process:
                self._start(self.wanted)
            self._wait(lambda: self.header)
            return self.header

    def part(self, number):
        with self.changed:
            self.used, self.wanted = time.time(), number
            if self.late:
                self.drawn, self.late = self.late, None
                self.parts = {n: part for n, part in self.parts.items() if n < number}
                self._start(number)
            while len(self.parts) > KEEP:
                del self.parts[max(self.parts, key=lambda n: abs(n - number))]
            self.changed.notify_all()
            if number not in self.parts:
                if not self.covers(number):
                    self._start(number)
                run = self.run
                # it can also start again for this same piece
                here = lambda: self.run == run or self.covers(number)
                self._wait(lambda: number in self.parts or self.ended or not here())
                if number not in self.parts and not (self.ended and here() and number >= self.next):
                    raise Moved()
            self.used = time.time()
            return self.parts.get(number, b"")

    def close(self):
        with self.changed:
            self.closed = True
            self.run += 1
            self._kill()
            self.changed.notify_all()


class Streams:
    def __init__(self, get_limit, log, drawn):
        self.get_limit, self.log, self.drawn = get_limit, log, drawn
        self.ended = threading.Event()
        self.following = {}  # which video comes after this one
        self.items, self.lock = [], threading.Lock()
        self.logged = {}  # what the log says is playing, one video can have several streams after each other
        self.probes = {}
        threading.Thread(target=self._clean, daemon=True).start()

    def _clean(self):
        while not self.ended.wait(5):
            with self.lock:
                for stream in [s for s in self.items if time.time() - s.used > IDLE]:
                    self._end(stream)
                self._log_stopped()

    def info(self, path):
        stamp = 0 if path.startswith("http://") else os.path.getmtime(path)
        if self.probes.get(path, (None,))[0] != stamp:
            found = probe(path)
            if not any(s["codec_type"] == "video" for s in found["streams"]) or not length(found):
                raise RuntimeError("This file has no video that can be played")
            self.probes[path] = (stamp, found)
        return self.probes[path][1]

    def _look(self, path, kind, info, choice, soon=False):
        # the language of the audio, and the subtitles to draw. Without a choice only when what people hear is another
        # language. Not every episode has what someone chose for a series.
        look = play_settings(path, kind)
        spoken, wanted = look["audio"], look["subtitles"]
        audio, subtitles = choice
        if audio in [language(s) for s in info["streams"] if s["codec_type"] == "audio"]:
            spoken = audio
        if subtitles:
            wanted = "" if subtitles == "off" else subtitles
        elif language(wanted_audio(spoken, info)[1]) == wanted:
            wanted = ""
        if not wanted:
            return spoken, None
        return spoken, (self.drawn.soon if soon else self.drawn.of)(path, info, wanted)

    def prepare(self, path, kind, choice=("", "")):
        # reading subtitles out of a big file takes a while, so that begins before someone needs them
        try:
            self._look(path, kind, self.info(path), choice, soon=True)
        except (OSError, RuntimeError, ValueError):
            pass  # it is said when it plays

    def languages(self, path):
        return self.drawn.languages(path, self.info(path))

    def details(self, path):
        info = self.info(path)
        self.prepare(path, "m4s")
        audio = any(s["codec_type"] == "audio" for s in info["streams"])
        return {"duration": length(info), "seconds": SECONDS, "audio": audio}

    def playlist(self, path, viewer):
        self.prepare(path, "ts")
        return self._playlist([(length(self.info(path)), "")], viewer)

    def playlist_of(self, files, viewer, choice=("", "")):
        # several videos after each other, from (path, what their pieces start with)
        def measure(file):
            try:
                # a tiny last piece may have no picture in it, players would stop there
                return max(1, length(self.info(file[0])) - 0.5), file[1]
            except (OSError, RuntimeError, ValueError) as error:
                self.log(f"Left out {title(file[0])}", "warning", error)

        with ThreadPoolExecutor(4) as pool:
            found = [f for f in pool.map(measure, files) if f]
        if not found:
            raise RuntimeError("None of these files can be played")
        self.following.update({a[0]: b[0] for a, b in zip(files, files[1:])})
        self.prepare(files[0][0], "ts", choice)
        return self._playlist(found, viewer)

    def _playlist(self, videos, viewer):
        lines = ["#EXTM3U", "#EXT-X-VERSION:6", f"#EXT-X-TARGETDURATION:{SECONDS + 1}"]
        lines += ["#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-INDEPENDENT-SEGMENTS"]
        for i, (total, start) in enumerate(videos):
            lines += ["#EXT-X-DISCONTINUITY"] if i else []
            for n in range(math.ceil(total / SECONDS)):
                lines += [f"#EXTINF:{min(SECONDS, total - n * SECONDS):.3f},", f"{start}{n}.ts?v={viewer}"]
        return "\n".join(lines + ["#EXT-X-ENDLIST", ""])

    def get(self, path, kind, viewer, number, choice=("", "")):
        info = self.info(path)
        spoken, drawn = self._look(path, kind, info, choice)
        gpu = gpu_encoder(22)
        with self.lock:
            same = [
                s for s in self.items if (s.path, s.kind, s.choice) == (path, kind, choice) and not s.closed
            ]
            mine = next((s for s in same if viewer in s.viewers), None)
            same.sort(key=lambda s: s is not mine)
            # people watching the same part share one stream
            stream = next((s for s in same if s.covers(number)), None)
            if not stream and mine and mine.watching() <= {viewer}:
                stream = mine
            if mine and stream is not mine:
                self._leave(mine, viewer)
            if not stream:
                # someone who went on to the next video doesn't need the one before
                for old in [s for s in self.items if s.path != path and viewer in s.viewers]:
                    if time.time() - old.used > 3:
                        self._leave(old, viewer)
                self._make_room(self.get_limit())
                stream = Stream(spoken, path, kind, info, gpu, self.log, drawn, choice)
                self.items.append(stream)
                if path in self.following:
                    threading.Thread(
                        target=self.prepare, args=(self.following[path], kind, choice), daemon=True
                    ).start()
                self._log_playing(path, kind, gpu[0])
            if drawn and not stream.drawn:
                stream.late = drawn
            stream.viewers[viewer] = time.time()
            self._note(self.logged[path, kind]["players"], viewer, number)
            return stream

    def piece(self, path, kind, viewer, number, choice=("", "")):
        stream = self.get(path, kind, viewer, number or 0, choice)
        data = stream.init() if number is None else stream.part(number)
        if stream.failed:
            raise RuntimeError("This video could not be played")
        return data

    @staticmethod
    def _note(players, viewer, number):
        # until when a player has something to show, if it began when it asked for its first piece
        now = time.time()
        first, last, lasts = players.get(viewer, (0, -9, 0))
        if lasts < now or abs(number - last) > 2:  # it ran out, or skipped
            first, last = now - number * SECONDS, number
        last = max(last, number)
        players[viewer] = first, last, first + (last + 1) * SECONDS

    def _end(self, stream):
        stream.close()
        self.items.remove(stream)
        said = self.logged[stream.path, stream.kind]
        said["until"] = max(said["until"], stream.used)

    # the website reports its own viewers, so theirs only show in the detailed log
    def _log_playing(self, path, kind, gpu):
        if (path, kind) in self.logged:
            return
        self.logged[path, kind] = {"since": time.time(), "until": 0, "players": {}}
        using = gpu or "the processor"
        self.log(f"Playing {title(path)}", "watch", f"Converting it live with {using}", simple=kind == "ts")

    def _log_stopped(self):
        still = {(s.path, s.kind) for s in self.items}
        for path, kind in self.logged.keys() - still:
            said = self.logged[path, kind]
            loaded = max((lasts for _, _, lasts in said["players"].values()), default=0)
            if time.time() - max(said["until"], min(loaded, said["until"] + LOADED)) < QUIET:
                continue
            del self.logged[path, kind]
            time_open = f"Was open for {spent(said['since'], said['until'])}"
            self.log(f"Stopped playing {title(path)}", "watch", time_open, simple=kind == "ts")

    def stay(self, viewer):
        # someone paused, keep their stream
        with self.lock:
            for stream in self.items:
                if viewer in stream.viewers:
                    stream.used = stream.viewers[viewer] = time.time()

    def _leave(self, stream, viewer):
        stream.viewers.pop(viewer, None)
        if not stream.watching():
            self._end(stream)

    def _make_room(self, limit):
        while len(self.items) >= limit:
            oldest = min(self.items, key=lambda s: s.used)
            if time.time() - oldest.used < 20:
                raise Busy()
            self._end(oldest)

    def has_room(self, path=""):
        with self.lock:
            idle = any(time.time() - s.used > 20 for s in self.items)
            return len(self.items) < self.get_limit() or idle or any(s.path == path for s in self.items)

    def busy(self):
        return bool(self.items)

    def playing(self, path):
        return any(s.path == path for s in list(self.items))

    def stop(self, path, viewer):
        with self.lock:
            for stream in [s for s in self.items if s.path == path and viewer in s.viewers]:
                self.logged[stream.path, stream.kind]["players"].pop(viewer, None)
                self._leave(stream, viewer)

    def track(self, path):
        # for a browser that converts it by itself: which audio, and whether subtitles would be drawn
        info = self.info(path)
        look = play_settings(path, "m4s")
        number, audio = wanted_audio(look["audio"], info)
        return {"audio": number, "drawn": bool(look["subtitles"]) and language(audio) != look["subtitles"]}

    def end(self):
        self.ended.set()
        self.close_all()

    def close_all(self):
        with self.lock:
            for stream in self.items:
                stream.close()
            self.items, self.logged = [], {}
