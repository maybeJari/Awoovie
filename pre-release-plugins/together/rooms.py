import hmac
import secrets
import threading
import time

POLL = 20  # how long a page waits for news
GONE = 50  # seconds without a sign of life
PATIENCE = 12  # how long the others wait for a slow one
MOST = 100  # rooms at the same time
GUESTS = 20  # people without an account in one room
ALONE = 120  # how long those can go on when everyone with an account has left
LOADED = 25  # how many seconds a page can go on by itself while the app is away


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


class Restarting(ConnectionError):
    # the app or the plugin starts again, the page has to ask again in a moment
    pass


class Rooms:
    # people who watch the same video at the same time, whoever started it controls it. A room ends when it is empty, and is only
    # saved for the moment that the app or this plugin starts again.
    def __init__(self, log):
        self.rooms, self.changed, self.log = {}, threading.Condition(), log
        self.closed = False

    def close(self):
        # what restore() needs to go on with them
        with self.changed:
            self.closed = True
            self.changed.notify_all()
            return [
                {**r, "at": self._place(r), "held": bool(r["held"]), "loading": []}
                for r in self.rooms.values()
            ]

    def restore(self, saved, away):
        now = time.monotonic()
        with self.changed:
            for room in saved:
                room.update(since=now, loading=set(), alone=0)
                for person in room["people"].values():
                    person["seen"] = now
                if room["playing"]:
                    held = room["held"] or away > LOADED
                    room["at"] += 0 if room["held"] else min(away, LOADED)
                    if held:
                        # their video stopped, so they wait for each other
                        room["mark"] += 1
                        room.update(note="", by="")
                    self._set(room, room["at"], True, wait=held)
                self.rooms[room["id"]] = room

    def start(self, user, viewer, file, at, playing, private=False):
        room = {
            "owner": user,
            "private": private,  # only people with the link find it
            "id": secrets.token_hex(5),
            "key": secrets.token_urlsafe(16),  # in the invite link for people without an account
            "alone": 0,  # since when there are only guests
            "file": file,
            "at": at,
            "since": time.monotonic(),
            "playing": playing,
            "held": 0,  # until when it waits for people who are still loading
            "loading": set(),
            "people": {viewer: {"user": user, "seen": time.monotonic()}},
            "mark": 1,
            "note": "",
            "by": viewer,
        }
        with self.changed:
            self._check()
            self._clean()
            if len(self.rooms) >= MOST:
                raise ValueError("There are too many watch parties right now")
            self.rooms[room["id"]] = room
            return self._state(room)

    def _place(self, room):
        moving = room["playing"] and not room["held"]
        return room["at"] + (time.monotonic() - room["since"] if moving else 0)

    def _state(self, room):
        names = sorted({p["user"] for p in room["people"].values()})
        about = {k: room[k] for k in ("id", "file", "playing", "mark", "note", "by", "owner", "private")}
        return {
            **about,
            "at": self._place(room),
            "held": bool(room["held"]),
            "people": names,
            "count": len(room["people"]),
            # how many pages and players of the owner are in it
            "leading": sum(self._leads(room, p) for p in room["people"].values()),
        }

    @staticmethod
    def _leads(room, person):
        # by account, so they can come back or go on somewhere else. Guests have (Guest) in their name
        return person["user"] == room["owner"] and not person.get("guest")

    def _news(self, room, note="", by=""):
        room.update(mark=room["mark"] + 1, note=note, by=by)
        self.changed.notify_all()

    def _set(self, room, at, playing, wait=False):
        room.update(at=at, playing=playing, since=time.monotonic(), held=0, loading=set())
        if wait and playing:
            room.update(
                held=time.monotonic() + PATIENCE,
                loading={v for v, p in room["people"].items() if p.get("here")},
            )

    def _loaded(self, room, viewer):
        room["loading"].discard(viewer)
        if room["held"] and not room["loading"]:
            self._set(room, room["at"], True)
            self._news(room)

    def _leave(self, room, viewer):
        person = room["people"].pop(viewer, None)
        if not room["people"]:
            self.rooms.pop(room["id"], None)
            self.changed.notify_all()
        elif person:
            self._news(room, f"{person['user']} left", viewer)
            self._loaded(room, viewer)

    def _clean(self):
        for room in list(self.rooms.values()):
            for viewer, person in list(room["people"].items()):
                if time.monotonic() - person["seen"] > GONE:
                    self._leave(room, viewer)
            if any(not p.get("guest") for p in room["people"].values()):
                room["alone"] = 0
            elif not room["alone"]:
                room["alone"] = time.monotonic()
            elif time.monotonic() - room["alone"] > ALONE and self.rooms.pop(room["id"], None):
                self.changed.notify_all()

    def _check(self):
        if self.closed:
            raise Restarting("The server is starting again. Try again in a moment.")

    def _find(self, wanted):
        self._check()
        if wanted not in self.rooms:
            raise LookupError("This watch party has ended")
        return self.rooms[wanted]

    def file(self, wanted):
        with self.changed:
            return self._find(wanted)["file"]

    def join(self, wanted, user, viewer):
        with self.changed:
            room = self._find(wanted)
            if viewer not in room["people"]:
                room["people"][viewer] = {"user": user, "seen": time.monotonic()}
                self._news(room, f"{user} joined", viewer)
            return self._state(room)

    def fits(self, wanted, key):
        # whether this is the secret part of its invite link
        with self.changed:
            room = self.rooms.get(wanted)
            return bool(room) and hmac.compare_digest(room["key"].encode(), key.encode())

    def key(self, wanted):
        with self.changed:
            return self._find(wanted)["key"]

    def join_guest(self, wanted, name, viewer):
        # also returns whether they were not in it yet
        with self.changed:
            self._clean()
            room = self._find(wanted)
            new = viewer not in room["people"]
            if new:
                if sum(bool(p.get("guest")) for p in room["people"].values()) >= GUESTS:
                    raise ValueError("This watch party is full")
                room["people"][viewer] = {"user": name, "seen": time.monotonic(), "guest": True}
                self._news(room, f"{name} joined", viewer)
            return self._state(room), new

    def check_in(self, wanted, viewer):
        with self.changed:
            if viewer not in self._find(wanted)["people"]:
                raise LookupError("You are not in this watch party anymore")

    def set_private(self, wanted, user, private, viewer=""):
        with self.changed:
            room = self._find(wanted)
            if user != room["owner"]:
                raise LookupError("Only the one who started this watch party can change that")
            if private != room["private"]:
                room["private"] = private
                self._news(room, f"{user} made this party {'private' if private else 'public'}", viewer)
            return self._state(room)

    def drop_guests(self):
        with self.changed:
            for room in list(self.rooms.values()):
                for viewer in [v for v, p in room["people"].items() if p.get("guest")]:
                    self._leave(room, viewer)

    def leave(self, wanted, viewer):
        with self.changed:
            self._check()
            if wanted in self.rooms:
                self._leave(self.rooms[wanted], viewer)

    def ready(self, wanted, viewer, mark):
        with self.changed:
            room = self._find(wanted)
            if viewer in room["people"]:
                room["people"][viewer]["here"] = True
            if mark == room["mark"]:  # otherwise someone moved it again in the meantime
                self._loaded(room, viewer)
            return self._state(room)

    def settle(self, wanted, viewer, at):
        # someone who is alone had to wait for the video, nobody else has to know
        with self.changed:
            room = self._find(wanted)
            alone = list(room["people"]) == [viewer] and self._leads(room, room["people"][viewer])
            if alone and not room["held"]:
                self._set(room, at, room["playing"])
            return self._state(room)

    def update(self, wanted, viewer, at, playing, file=""):
        with self.changed:
            room = self._find(wanted)
            person = room["people"].get(viewer)
            if not person:
                raise LookupError("You are not in this watch party anymore")
            if not self._leads(room, person):
                raise ValueError(f"Only {room['owner']} can control this watch party")
            if file and file == room["file"]:
                return self._state(room)  # everyone reaches the end at the same time
            moved = abs(at - self._place(room)) > 1.5
            if file:
                note = f"{person['user']} started another video"
            elif playing != room["playing"]:
                note = f"{person['user']} {'pressed play' if playing else 'paused'}"
            else:
                note = f"{person['user']} skipped to {clock(at)}"
            room["file"] = file or room["file"]
            self._set(room, at, playing, wait=bool(file) or moved)
            self._news(room, note, viewer)
            return self._state(room)

    def wait(self, wanted, viewer, have):
        # answers when something happened, or after a while when nothing did
        until = time.monotonic() + POLL
        with self.changed:
            while True:
                self._clean()
                room = self._find(wanted)
                if viewer not in room["people"]:
                    raise LookupError("You are not in this watch party anymore")
                room["people"][viewer]["seen"] = now = time.monotonic()
                room["people"][viewer].setdefault("here", True)  # a page closed while joining never asks
                if room["held"] and now >= room["held"]:
                    # nobody waits for them again until they answer
                    for late in room["loading"] & set(room["people"]):
                        room["people"][late]["here"] = False
                    self._set(room, room["at"], True)
                    self._news(room)
                if room["mark"] != have or now >= until:
                    return self._state(room)
                self.changed.wait(max(0.05, min(until, room["held"] or until) - now))

    def open_rooms(self):
        with self.changed:
            self._clean()
            return [self._state(r) for r in self.rooms.values()]
