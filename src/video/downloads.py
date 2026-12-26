import threading
import time

from video import media

BLOCK, SAMPLES = 4096, 64


def filled(path, size):
    # parts that haven't been downloaded yet are all zeros
    positions = {int(size * (i + 0.5) / SAMPLES) // BLOCK * BLOCK for i in range(SAMPLES)} | {
        max(0, size - BLOCK)
    }
    positions = [p for p in positions if p >= 1_000_000] or [0]
    good = 0
    with open(path, "rb") as f:
        for p in sorted(positions):
            f.seek(p)
            good += any(f.read(BLOCK))
    return 100 if good == len(positions) else min(99, good * 100 // len(positions))


class Downloads:
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.complete = media.read_json(file, {})
        self.live = {}

    def info(self, path, size, mtime):
        # None means the file is complete
        live = self.live.get(path)
        if live:
            return {"percent": live["percent"], "active": time.time() - live["changed"] < 600}
        age = time.time() - mtime
        if self.complete.get(path) == [size, int(mtime)]:
            return {"percent": None, "active": True} if age < 120 else None
        if path.lower().endswith(media.PARTIAL) or age < 3600:
            return {"percent": None, "active": True}
        return None

    def ready(self, f):
        return self.complete.get(f["path"]) == [f["size"], int(f["mtime"])] and not f["download"]

    def check(self, sources):
        with self.lock:
            complete, live = dict(self.complete), {}
            for f in sources:
                path, stamp = f["path"], [f["size"], int(f["mtime"])]
                if f["converted"] or complete.get(path) == stamp:
                    continue
                try:
                    percent = filled(path, f["size"]) if f["size"] else 0
                except OSError:
                    continue
                if percent == 100 and not path.lower().endswith(media.PARTIAL):
                    complete[path] = stamp
                    continue
                old = self.live.get(path)
                same = old and old["filled"] == percent and old["stamp"] == stamp
                growing = old and old["stamp"][0] != f["size"]
                live[path] = {
                    "filled": percent,
                    "percent": None if growing or percent == 100 else percent,
                    "stamp": stamp,
                    "changed": old["changed"] if same else time.time(),
                }
            moved = live != self.live
            self.live = live
            if complete != self.complete:
                self.complete, moved = complete, True
                media.write_json(self.file, complete)
            return moved
