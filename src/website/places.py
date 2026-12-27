import threading
import time

from video import media

KEEP = 400  # per account


class Places:
    # how far everyone has watched, so they can go on with another device
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.items = media.read_json(file, {})
        self.marks = {}

    def mark(self, user):
        # changes whenever another device has something new to fetch
        return self.marks.setdefault(user, time.time_ns() // 1000)

    def of(self, user):
        return {"places": self.items.get(user, {}), "mark": self.mark(user), "now": time.time()}

    def merge(self, user, sent):
        # key: [seconds, length, when it was watched, 1 when it was taken off the list]
        now = time.time()
        with self.lock:
            mine = dict(self.items.get(user, {}))
            for key, place in list(sent.items())[:KEEP]:
                at, length, when, *rest = (max(0, float(n)) for n in place)
                when = min(when, now)
                if len(key) <= 400 and length < 1e6 and when > mine.get(key, (0, 0, 0))[2]:
                    mine[key] = [int(min(at, length)), int(length), when, *(int(n) for n in rest[:1])]
            newest = sorted(mine.items(), key=lambda p: -p[1][2])[:KEEP]
            if dict(newest) != self.items.get(user):
                self.items = {**self.items, user: dict(newest)}
                self.marks[user] = time.time_ns() // 1000
                media.write_json(self.file, self.items)
        return {"mark": self.mark(user)}

    def rename_user(self, old, new):
        with self.lock:
            if old == new or old not in self.items:
                return
            self.items = {new if u == old else u: p for u, p in self.items.items() if u != new}
            self.marks.pop(new, None)
            media.write_json(self.file, self.items)

    def remove_user(self, user):
        with self.lock:
            self.items = {u: p for u, p in self.items.items() if u != user}
            media.write_json(self.file, self.items)
