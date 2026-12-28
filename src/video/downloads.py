import os
import random
import struct
import threading
import time

from video import media

BLOCK, SAMPLES = 65536, 64
SPARSE = 0x200  # the file attribute of windows


def allocated(path, size):
    # Windows knows which parts of a sparse file were never written, qBittorrent makes those.
    # None for other files and systems.
    if os.name != "nt" or not os.stat(path).st_file_attributes & SPARSE:
        return None
    import ctypes
    import msvcrt
    from ctypes import wintypes

    control = ctypes.WinDLL("kernel32", use_last_error=True).DeviceIoControl
    control.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    answer, got = ctypes.create_string_buffer(16 * 4096), wintypes.DWORD()
    start = total = 0
    with open(path, "rb") as f:
        handle = msvcrt.get_osfhandle(f.fileno())
        while start < size:
            asked = struct.pack("<qq", start, size - start)
            # FSCTL_QUERY_ALLOCATED_RANGES
            done = control(handle, 0x940CF, asked, 16, answer, len(answer), ctypes.byref(got), None)
            if not done and ctypes.get_last_error() != 234:  # there is more than fits in the answer
                return None  # not every disk can tell
            ranges = list(struct.iter_unpack("<qq", answer.raw[: got.value]))
            total += sum(length for _, length in ranges)
            if done or not ranges:
                break
            start = sum(ranges[-1])
    return min(total, size)


def filled(path, size, samples=SAMPLES, shift=0.5):
    # parts that haven't been downloaded yet are all zeros
    positions = {int(size * (i + shift) / samples) // BLOCK * BLOCK for i in range(samples)} | {
        max(0, size - BLOCK)
    }
    positions = [p for p in positions if p >= 1_000_000] or [0]
    good = 0
    with open(path, "rb") as f:
        for p in sorted(positions):
            f.seek(p)
            good += any(f.read(BLOCK))
    return 100 if good == len(positions) else min(99, good * 100 // len(positions))


def progress(path, size, sure=False):
    # percent, how many times in a row it has to be 100 before the file counts as complete, and whether
    # Windows has told about missing parts. Sure is when it did that before, or the file was complete already.
    if not size:
        return 0, 1, False
    known = allocated(path, size)
    if known is not None and known < size:
        return min(99, known * 100 // size), 2, True
    percent = filled(path, size)
    if sure:
        # nothing is missing anymore. A few empty places are just how the video was made
        return (100 if percent >= 90 else percent), 2, True
    # looks at other places every time, so a gap between them is found too
    if percent == 100:
        percent = filled(path, size, SAMPLES * 4, random.random())
    return percent, 4, False


class Downloads:
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.complete = media.read_json(file, {})
        self.live = {}

    def _whole(self, path, size):
        # the time of the file does not matter, clients still touch it when they are done
        return self.complete.get(path, [None])[0] == size

    def info(self, path, size, mtime):
        # None means the file is complete
        live = self.live.get(path)
        if live:
            return {"percent": live["percent"], "active": time.time() - live["changed"] < 600}
        if self._whole(path, size):
            return None
        if path.lower().endswith(media.PARTIAL) or time.time() - mtime < 3600:
            return {"percent": None, "active": True}
        return None

    def ready(self, f):
        return self._whole(f["path"], f["size"]) and not f["download"]

    def almost(self):
        # something looks complete and only has to be looked at again
        return any(d["full"] for d in list(self.live.values()))

    def check(self, sources):
        with self.lock:
            complete, live = dict(self.complete), {}
            for f in sources:
                path, stamp = f["path"], [f["size"], int(f["mtime"])]
                if f["converted"] or complete.get(path) == stamp:
                    continue
                old, partial = self.live.get(path), path.lower().endswith(media.PARTIAL)
                again = old and old["stamp"][0] == f["size"]
                whole = self._whole(path, f["size"])
                try:
                    percent, times, holes = progress(path, f["size"], again and old["holes"] or whole)
                except OSError:
                    continue
                full = (old["full"] if again else 0) + 1 if percent == 100 and not partial else 0
                # one that was complete before only has a new time
                if full and (full >= times or whole):
                    complete[path] = stamp
                    continue
                complete.pop(path, None)
                same = old and old["filled"] == percent and old["stamp"] == stamp
                live[path] = {
                    "filled": percent,
                    "percent": None if old and not again or percent == 100 else percent,
                    "stamp": stamp,
                    "full": full,
                    "holes": holes,
                    "changed": old["changed"] if same else time.time(),
                }
            moved = live != self.live
            self.live = live
            if complete != self.complete:
                self.complete, moved = complete, True
                media.write_json(self.file, complete)
            return moved
