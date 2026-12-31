import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from video.media import (
    LANGS,
    NO_WINDOW,
    accurate_name,
    describe,
    free_name,
    lang_code,
    media_files,
    place_for,
    probe,
    run,
)

LOW_PRIORITY = 0x00004000 if os.name == "nt" else 0
TEXT_SUBS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}
IMAGE_SUBS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}
EXTERNAL_SUBS = {".srt", ".ass", ".ssa", ".vtt"}
# tracks that don't have everything people say
PARTLY = re.compile(r"\b(signs?|songs?|forced|karaoke|commentary)\b", re.I)


def decode_text(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def clean_srt(path):
    text = decode_text(Path(path).read_bytes())
    text = re.sub(r"</?font[^>]*>|\{\\[^}]*\}", "", text)
    Path(path).write_text(text, "utf-8")


def external_subs(source):
    source = Path(source)
    stem = source.stem.lower()
    videos = [
        p
        for p in source.parent.iterdir()
        if p.suffix.lower() in {".mkv", ".mp4", ".avi"} and "sample" not in p.stem.lower()
    ]
    found = []
    for p in source.parent.iterdir():
        if p.suffix.lower() in EXTERNAL_SUBS and (
            p.stem.lower() == stem or p.stem.lower().startswith(stem + ".")
        ):
            found.append((p, p.stem[len(stem) :]))
        elif p.name.lower() in {"subs", "subtitles"} and p.is_dir():
            folder = p / source.stem
            if not folder.is_dir():
                if len(videos) != 1:
                    continue
                folder = p
            found += [(s, s.stem) for s in folder.iterdir() if s.suffix.lower() in EXTERNAL_SUBS]
    result = []
    for path, hint in sorted(found):
        codes = [lang_code(w) for w in re.split(r"[^A-Za-z]+", hint) if w.lower() in LANGS or len(w) == 2]
        result.append((path, codes[0] if codes else "und"))
    return result


class Cancelled(Exception):
    pass


class FfmpegError(RuntimeError):
    pass


def wanted_audio(cfg, streams):
    audio = [s for s in streams["streams"] if s["codec_type"] == "audio"]
    wanted = lang_code(cfg["audio_language"])
    languages = [lang_code(s.get("tags", {}).get("language")) for s in audio]
    number = languages.index(wanted) if wanted != "und" and wanted in languages else 0
    return number, audio[number] if audio else {}


GPU_ENCODERS = {
    "h264_nvenc": lambda q: [
        "-preset",
        "p4",
        "-rc",
        "vbr",
        "-cq",
        str(q + 4),
        "-b:v",
        "0",
        "-forced-idr",
        "1",
    ],
    "h264_qsv": lambda q: ["-preset", "faster", "-global_quality", str(q + 3), "-forced_idr", "1"],
    "h264_amf": lambda q: ["-rc", "cqp", "-qp_i", str(q + 2), "-qp_p", str(q + 4), "-forced_idr", "1"],
}


def find_gpu(ffmpeg):
    # listed encoders don't always work, so try them
    for name in GPU_ENCODERS:
        test = ["-f", "lavfi", "-i", "color=s=1280x720:d=0.2", "-pix_fmt", "yuv420p", "-c:v", name]
        try:
            if not run(
                [ffmpeg, "-loglevel", "error", *test, *GPU_ENCODERS[name](20), "-f", "null", "-"]
            ).returncode:
                return name
        except OSError:
            break
    return ""


gpus = {}


def gpu_encoder(ffmpeg, quality):
    # what FFmpeg needs to use the graphics card, ("", []) when there is none that works
    if ffmpeg not in gpus:
        gpus[ffmpeg] = find_gpu(ffmpeg)
    return gpus[ffmpeg], GPU_ENCODERS[gpus[ffmpeg]](quality) if gpus[ffmpeg] else []


class Converter:
    def __init__(self, get_cfg, log, on_change, origins, for_file=lambda cfg, path: cfg):
        self.origins, self.for_file = origins, for_file
        self.get_cfg, self.log, self.on_change = get_cfg, log, on_change
        self.jobs = []
        self.lock = threading.Condition()
        self.processes = {}
        self.names = set()
        self.next_id = 1
        for _ in range(4):
            threading.Thread(target=self._worker, daemon=True).start()

    def add(self, path, burn=""):
        with self.lock:
            if any(
                j["path"] == path and j["burn"] == burn and j["state"] in ("queued", "running")
                for j in self.jobs
            ):
                return
            self.jobs = [j for j in self.jobs if j["path"] != path or j["burn"] != burn]
            self.jobs.append(
                {
                    "id": self.next_id,
                    "path": path,
                    "name": Path(path).name,
                    "burn": burn,
                    "state": "queued",
                    "stage": "",
                    "progress": 0,
                    "message": "",
                }
            )
            self.next_id += 1
            self.lock.notify()

    def cancel(self, job_id):
        with self.lock:
            for job in self.jobs:
                if job["id"] == job_id and job["state"] in ("queued", "running"):
                    if job["id"] in self.processes:
                        self.processes[job["id"]].kill()
                    job["state"] = "cancelled"
                    self.log(f"Cancelled {job['name']}", "warning")

    def cancel_all(self):
        for job in list(self.jobs):
            self.cancel(job["id"])

    def clear(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if j["state"] in ("queued", "running")]

    def busy(self):
        return any(j["state"] in ("queued", "running") for j in list(self.jobs))

    def state_of(self, path):
        for job in reversed(self.jobs):
            if job["path"] == path:
                return job["state"]
        return None

    def _worker(self):
        while True:
            with self.lock:
                job = next((j for j in self.jobs if j["state"] == "queued"), None)
                running = sum(j["state"] == "running" for j in self.jobs)
                if not job or running >= max(1, int(self.get_cfg()["parallel"])):
                    self.lock.wait(1)
                    continue
                job["state"] = "running"
            self.log(f"Converting {job['name']}", "work")
            try:
                self._convert(job)
                if job["state"] == "running":
                    job.update(state="done", progress=100)
                    self.log(f"Converted {job['name']}", "done")
            except Exception as error:
                if job["state"] != "cancelled":
                    job.update(state="error", message=str(error))
                    self.log(f"Could not convert {job['name']}", "error", error)
            self.on_change()

    def _ffmpeg(self, job, stage, args, work, duration):
        job.update(stage=stage, progress=0)
        errors = work / "ffmpeg.log"
        with open(errors, "wb") as err:
            with self.lock:
                if job["state"] == "cancelled":
                    raise Cancelled()
                process = self.processes[job["id"]] = subprocess.Popen(
                    [
                        self.get_cfg()["ffmpeg"],
                        "-y",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-nostats",
                        "-progress",
                        "pipe:1",
                        *args,
                    ],
                    cwd=work,
                    stdout=subprocess.PIPE,
                    stderr=err,
                    creationflags=NO_WINDOW | LOW_PRIORITY,
                )
            try:
                for line in process.stdout:
                    key, _, value = line.decode(errors="replace").strip().partition("=")
                    if key == "out_time_us" and duration and value.isdigit():
                        job["progress"] = min(99, int(int(value) / 10_000 / duration))
                code = process.wait()
            finally:
                process.stdout.close()
                self.processes.pop(job["id"], None)
        if job["state"] == "cancelled":
            raise Cancelled()
        if code:
            raise FfmpegError(errors.read_text("utf-8", "replace")[-400:] or f"ffmpeg exit code {code}")

    def _convert(self, job):
        cfg = self.for_file(self.get_cfg(), job["path"])
        source = Path(job["path"])
        streams = probe(cfg, source)
        video = next((s for s in streams["streams"] if s["codec_type"] == "video"), None)
        if not video:
            raise RuntimeError("No video stream found")
        has_audio = any(s["codec_type"] == "audio" for s in streams["streams"])
        info = describe(source.stem, str(source), cfg["source_dir"])
        ending = "_subbed" if job["burn"] else ""
        files = media_files(cfg["media_dir"])
        done = [
            n for n in self.origins.files_of(str(source), files) if n.endswith("_subbed.mp4") == bool(ending)
        ]
        with self.lock:
            name = accurate_name(info, source.stem, video, "h264", "aac" if has_audio else "")
            base = done[0][:-4] if done else free_name(files, name, ending, taken=self.names)
            self.names.add(base)
        try:
            output = files.get(base + ".mp4") or place_for(cfg["media_dir"], base + ".mp4", info["season"])
            self._make(cfg, job, source, streams, video, output)
        finally:
            self.names.discard(base)

    def _make(self, cfg, job, source, streams, video, output):
        tracks = [s for s in streams["streams"] if s["codec_type"] == "subtitle"]
        text = [n for n, s in enumerate(tracks) if s.get("codec_name") in TEXT_SUBS]
        duration = float(streams.get("format", {}).get("duration") or 0)
        with tempfile.TemporaryDirectory() as folder:
            work, burn = Path(folder), None
            if output.exists():
                job["message"] = "Already Converted, Subtitles Updated"
            if job["burn"] or output.exists():
                if text:
                    self._extract(job, source, text, work, duration)
            else:
                # saves reading the whole file twice
                together = self._encode(cfg, job, source, streams, video, None, output, work, text)
                if text and not together:
                    self._extract(job, source, text, work, duration)
            subs = self._subtitles(cfg, source, tracks, work)
            if job["burn"]:
                matches = [s for s in subs if s["lang"] == lang_code(job["burn"])]
                matches.sort(key=lambda s: (s["forced"], s["file"] is None))
                if not matches:
                    raise RuntimeError(f"No '{job['burn']}' subtitle found to burn in")
                burn = matches[0]
                if not output.exists():
                    self._encode(cfg, job, source, streams, video, burn, output, work, [])
            used = {}
            # the first of a language is the one people see
            for sub in sorted(subs, key=lambda s: s.get("partly", False)):
                if sub["file"] and not burn:
                    tag = sub["lang"] + (".forced" if sub["forced"] else "")
                    used[tag] = used.get(tag, 0) + 1
                    extra = f".{used[tag]}" if used[tag] > 1 else ""
                    name = f"{output.stem}.{tag}{extra}.srt"
                    shutil.copyfile(sub["file"], place_for(cfg["media_dir"], name))

    @staticmethod
    def _track_outputs(numbers, work):
        outputs = []
        for n in numbers:
            outputs += ["-map", f"0:s:{n}", "-c:s", "srt", str(work / f"embedded{n}.srt")]
        return outputs

    def _extract(self, job, source, numbers, work, duration):
        outputs = self._track_outputs(numbers, work)
        try:
            self._ffmpeg(job, "Reading Subtitles", ["-i", str(source.resolve()), *outputs], work, duration)
        except FfmpegError as error:
            if len(numbers) == 1:
                self.log(f"Skipped a subtitle track in {job['name']}", "warning", error, simple=False)
                (work / f"embedded{numbers[0]}.srt").unlink(missing_ok=True)
                return
            half = len(numbers) // 2
            self._extract(job, source, numbers[:half], work, duration)
            self._extract(job, source, numbers[half:], work, duration)

    def _subtitles(self, cfg, source, tracks, work):
        found = []
        for number, stream in enumerate(tracks):
            codec = stream.get("codec_name")
            item = {
                "lang": lang_code(stream.get("tags", {}).get("language")),
                "file": None,
                "forced": bool(stream.get("disposition", {}).get("forced")),
                "number": number,
                "partly": bool(PARTLY.search(stream.get("tags", {}).get("title", ""))),
            }
            if codec in TEXT_SUBS:
                target = work / f"embedded{number}.srt"
                if not target.exists():
                    continue
                clean_srt(target)
                item["file"] = target
            elif codec not in IMAGE_SUBS:
                continue
            found.append(item)
        for number, (path, lang) in enumerate(external_subs(source)):
            prepared = work / f"external{number}{path.suffix.lower()}"
            prepared.write_text(decode_text(path.read_bytes()), "utf-8")
            target = prepared
            if prepared.suffix != ".srt":
                target = work / f"external{number}.converted.srt"
                if run(
                    [cfg["ffmpeg"], "-y", "-nostdin", "-loglevel", "error", "-i", str(prepared), str(target)]
                ).returncode:
                    continue
            clean_srt(target)
            found.append(
                {"lang": lang, "file": target, "forced": "forced" in path.name.lower(), "number": None}
            )
        return found

    def _encode(self, cfg, job, source, streams, video, burn, output, work, text):
        # returns True if the subtitle tracks in text were saved too
        copy = (
            not burn
            and video.get("codec_name") == "h264"
            and video.get("pix_fmt") == "yuv420p"
            and not self._too_heavy(cfg, streams)
        )
        gpu = find_gpu(cfg["ffmpeg"]) if cfg["use_gpu"] and not copy else ""
        if burn and burn["file"]:
            shutil.copyfile(burn["file"], work / "burn.srt")  # avoids escaping the path in the filter
        temp = output.with_name(output.stem + ".converting.tmp.mp4")
        duration = float(streams.get("format", {}).get("duration") or 0)
        try:
            while True:
                args = self._arguments(cfg, source, streams, video, burn, temp, copy, gpu)
                try:
                    stage = "Converting" if copy else "Re-encoding"
                    self._ffmpeg(job, stage, args + self._track_outputs(text, work), work, duration)
                    break
                except FfmpegError as error:
                    if gpu:
                        self.log(
                            f"The graphics card could not convert {job['name']}, using the processor",
                            "warning",
                            error,
                        )
                        gpu = ""
                    elif text:
                        text = []
                    else:
                        raise
            job.update(stage="Checking", progress=99)
            made = float(probe(cfg, temp).get("format", {}).get("duration") or 0)
            if duration and made < duration * 0.95 and duration - made > 10:
                raise RuntimeError(
                    f"The result is only {made / 60:.0f} of {duration / 60:.0f} minutes. "
                    "The original is probably damaged or still downloading."
                )
            os.replace(temp, output)
            self.origins.change({output.name: str(source)})
            return bool(text)
        finally:
            temp.unlink(missing_ok=True)

    @staticmethod
    def _too_heavy(cfg, streams):
        rate = float(streams.get("format", {}).get("bit_rate") or 0) / 1e6
        return 0 < float(cfg["max_mbps"]) < rate

    @staticmethod
    def _audio(cfg, streams, video):
        number, track = wanted_audio(cfg, streams)
        late = abs(float(track.get("start_time") or 0) - float(video.get("start_time") or 0))
        select = ["-map", f"0:a:{number}?"]
        if (
            track.get("codec_name") == "aac"
            and track.get("profile") == "LC"
            and track.get("channels", 9) <= 2
            and late < 0.1
        ):
            return select + ["-c:a", "copy"]
        fix_gaps = ["-af", "aresample=async=1:first_pts=0"]
        return select + ["-c:a", "aac", "-aac_coder", "fast", *fix_gaps, "-b:a", "192k", "-ac", "2"]

    def _arguments(self, cfg, source, streams, video, burn, temp, copy, gpu):
        args = ["-hwaccel", "auto"] if gpu else []
        args += ["-fflags", "+genpts", "-i", str(source.resolve())]
        if burn and not burn["file"]:
            overlay = f"[0:{video['index']}][0:s:{burn['number']}]overlay[v]"
            args += ["-filter_complex", overlay, "-map", "[v]"]
        else:
            args += ["-map", f"0:{video['index']}"]
            if burn:
                args += ["-vf", "subtitles=burn.srt"]
        if copy:
            args += ["-c:v", "copy"]
        else:
            quality, limit = int(cfg["crf"]), float(cfg["max_mbps"])
            if gpu:
                args += ["-c:v", gpu, *GPU_ENCODERS[gpu](quality)]
            else:
                args += ["-c:v", "libx264", "-preset", cfg["preset"], "-crf", str(quality)]
            if limit > 0 and gpu in ("", "h264_nvenc"):
                args += ["-maxrate", f"{limit}M", "-bufsize", f"{limit * 2}M"]
            # keyframe every 2s so seeking is fast
            args += [
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
                "-force_key_frames",
                "expr:gte(t,n_forced*2)",
            ]
        args += self._audio(cfg, streams, video)
        return args + ["-sn", "-dn", "-movflags", "+faststart", "-f", "mp4", str(temp.resolve())]
