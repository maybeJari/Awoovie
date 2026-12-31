import os
import re
import secrets
import shutil
import time

from core.plugin_api import (
    Plugin,
    Reply,
    app_setting,
    converts_live,
    file_id,
    find_original,
    library_items,
    mark_opened,
    original_of,
    own_link,
    playlist_of,
    read_json,
    shown,
    stream_piece,
    write_json,
)

from .party import NO_LOOK, Party, chosen, file_of, place_of, source_of

try:
    from core.plugin_api import languages_of, play_settings
except ImportError:  # an app from before this
    languages_of = None

IN_A_ROW = 12  # episodes in one link
TOO_LATE = 600  # seconds after which the parties from before a restart are over
PATIENCE, QUIET = 900, 45  # seconds a party waits for VRChat to open it, and to come back


def play_id(item):
    # by name, converted files can change folders
    return file_id(item["file"]) if item["converted"] else item["url"]


def episodes_from(wanted):
    # the files of this episode and of the ones after it, a list for each episode with the best file first
    items, pending = library_items()
    ready = items + [i for i in pending if app_setting("show_pending") and i["source"] and not i["download"]]
    ready = [i for i in ready if None not in (i["season"], i["episode"]) and shown(i)]
    current = next((i for i in ready if play_id(i) == wanted), None) or next(
        # it was converted after the link was made
        (i for i in ready if i["converted"] and file_id(original_of(i) or "") == wanted),
        None,
    )
    if not current:
        return []
    place, episodes = (current["season"], current["episode"]), {}
    for item in ready:
        if item["key"] == current["key"] and (item["season"], item["episode"]) >= place:
            episodes.setdefault((item["season"], item["episode"]), []).append(item)
    episodes[place].sort(key=lambda i: i is not current)
    return [episodes[e] for e in sorted(episodes)][:IN_A_ROW]


def only(wanted):
    # one video, the same way
    items = [i for part in library_items() for i in part if shown(i) and not i.get("download")]
    found = next((i for i in items if play_id(i) == wanted), None)
    return [[found]] if found else []


def look_from(sent):
    # the languages for audio and subtitles that someone picked
    if not languages_of:
        return NO_LOOK
    audio, subtitles = str(sent.get("audio", "")), str(sent.get("subtitles", ""))
    code = r"(?:[a-z]{2,3})?"
    return (audio, subtitles) if re.fullmatch(code, audio) and re.fullmatch(code, subtitles) else NO_LOOK


def with_look(name, look):
    # it goes into the names of the files in a link: ja_en_index.m3u8
    return "_".join([*(part or "x" for part in look), name]) if any(look) else name


def look_in(name):
    parts = name.split("_")
    if len(parts) != 3:
        return NO_LOOK, name
    look = {"audio": parts[0], "subtitles": parts[1]}
    return look_from({k: "" if v == "x" else v for k, v in look.items()}), parts[2]


def party_id(room):
    return file_id(f"party {room}")


class VRChat(Plugin):
    # players there can't sign in, and only know the link they were given
    opens_files = True

    def setup(self):
        self.parties, self.open = {}, set()  # open has the rooms that are sent to VRChat
        self.begun = {}  # the ones that began with a link, they go on without anyone on the website
        self.looks = {}  # the languages for the rooms

    def start(self):
        self.parties, self.open, self.begun, self.looks = {}, set(), {}, {}
        shutil.rmtree(self.data / "stills", ignore_errors=True)
        self._go_on()
        self.loop(self._look_after, 10, "Could not look after the watch parties in VRChat")

    def stop(self):
        # Watch Together ends the ones that nobody goes on with
        now, begun = time.monotonic(), dict(self.begun)
        if self.open:
            saved = {
                "time": time.time(),
                "open": list(self.open),
                "looks": self.looks,
                "begun": {i: {**b, "until": b["until"] - now} for i, b in begun.items()},
                "parties": {code: party.saved() for code, party in list(self.parties.items())},
            }
            write_json(self.data / "parties.json", saved)

    def _go_on(self):
        # with the parties from before the app or this plugin started again
        file = self.data / "parties.json"
        saved = read_json(file, {})
        file.unlink(missing_ok=True)
        if not 0 <= time.time() - saved.get("time", 0) < TOO_LATE:
            return
        self.open = set(saved["open"])
        self.looks = {i: tuple(look) for i, look in saved["looks"].items()}
        now = time.monotonic()
        self.begun = {i: {**b, "until": now + max(QUIET, b["until"])} for i, b in saved["begun"].items()}
        for code, found in saved["parties"].items():
            self.parties[code] = self._make_party(found["room"])
            self.parties[code].restore(found)

    def opens_old_files(self):
        return self.setting("open_links")

    def web(self, request):
        if request.path == "party" and request.body is not None and request.body.get("file"):
            goes_on = request.body.get("next") is True
            private = request.body.get("private") is True
            look = look_from(request.body)
            return self._begin(str(request.body["file"]), goes_on, request.user, look, private)
        if request.path == "party" and request.body is not None and "private" in request.body:
            together = self.host.on("together")
            if not self._can_hide():
                raise LookupError("This version of Watch Together has no private parties")
            hide = request.body["private"] is True
            together.rooms.set_private(str(request.body.get("id", "")), request.user, hide)
            return {}
        if request.path == "party" and request.body is not None:
            look = look_from(request.body) if "audio" in request.body else None
            wanted, on = str(request.body.get("id", "")), request.body.get("on")
            return self._share_party(wanted, on, request.user, look)
        # one link that goes on with the next episodes, or for a converted video that needs subtitles in it
        if request.path == "languages":
            return self._languages(request.query.get("ids", "").split(",")[:3])
        if request.path not in ("episodes", "one"):
            raise LookupError("Not found")
        url = request.query.get("id", "")
        item = next((i for part in library_items() for i in part if i["url"] == url), None)
        look = look_from(request.query)
        if converts_live() and item and shown(item):
            self._prepare(item, look)
        if request.path == "one" and converts_live() and item and shown(item):
            return {"url": own_link(play_id(item), request.user, self, with_look("one.m3u8", look))}
        if not converts_live() or not item or not episodes_from(play_id(item)):
            raise LookupError("This episode is not available")
        return {"url": own_link(play_id(item), request.user, self, with_look("index.m3u8", look))}

    @staticmethod
    def _prepare(item, look):
        # asking for the list makes the app read the subtitles, so they are there when VRChat opens the link
        try:
            playlist_of([(source_of(item, look), "")], "", **chosen(look))
        except (OSError, RuntimeError, ValueError):
            pass  # it is said when it plays

    def _languages(self, urls):
        # of a few files of a movie or series, reading all of them would take long
        found = {"audio": [], "subtitles": [], "usual": {}}
        items = [i for part in library_items() for i in part if i["url"] in urls and shown(i)]
        for item in items if languages_of and converts_live() else []:
            try:
                path = source_of(item, ("x", "x"))
                for kind, languages in languages_of(path).items():
                    found[kind] += [code for code in languages if code not in found[kind]]
                found["usual"] = found["usual"] or self._usual(source_of(item, NO_LOOK))
            except (OSError, RuntimeError, ValueError):
                continue  # not a video, or still being written
        return found

    @staticmethod
    def _usual(path):
        # what plays when nobody chooses anything
        there, look = languages_of(path), play_settings(path, "ts")
        audio = look["audio"] if look["audio"] in there["audio"] else next(iter(there["audio"]), "")
        wanted = look["subtitles"]
        return {
            "audio": audio,
            "subtitles": wanted if wanted in there["subtitles"] and wanted != audio else "off",
        }

    def status(self, user):
        # without Watch Together there are no parties to send
        on = bool(self.setting("parties") and converts_live() and self._rooms_of(self.host.on("together")))
        listed = self._listed(user) if on else []
        rooms = self._rooms() if on else {}
        # nothing about the private ones of others
        rooms = {i: r for i, r in rooms.items() if i in listed or user in r["people"]}
        return {
            "parties": on,
            # whether Watch Together can hide one
            "private": on and self._can_hide(),
            "open": [i for i in rooms if i in self.open],
            "listed": listed,
            # the ones this person can get a link for, only the owner can send one to VRChat
            "fits": [
                i for i, r in rooms.items() if (i in self.open or self._owns(r, user)) and file_of(r["file"])
            ],
            # what this person began with a link, so watching it here joins that one
            "mine": [
                {"id": i, "file": rooms[i]["file"]}
                for i, b in list(self.begun.items())
                if i in rooms and b["user"] == user
            ],
        }

    def _listed(self, user):
        # the parties this person can join, in the order the front page shows them
        together = self.host.on("together")
        return [r["id"] for r in together.status(user)] if together else []

    def _rooms(self):
        # Watch Together can be off, or another version of it
        rooms = self._rooms_of(self.host.on("together"))
        return {r["id"]: r for r in rooms.open_rooms()} if rooms else {}

    def _shared(self):
        # the ones that someone turned on for VRChat
        if not self.setting("parties"):
            return {}
        return {i: r for i, r in self._rooms().items() if i in self.open}

    def _party(self, wanted):
        if wanted not in self.parties:
            rooms = self._shared()
            self.parties = {c: p for c, p in self.parties.items() if p.room in rooms}
            room = next((r for r in rooms if party_id(r) == wanted), None)
            if room:
                self.parties.setdefault(wanted, self._make_party(room))
        return self.parties.get(wanted)

    def _make_party(self, room):
        find = lambda: self._shared().get(room)
        look = lambda: self.looks.get(room, NO_LOOK)
        return Party(room, find, self.data / "stills", look)

    # ---- parties that begin in VRChat

    def _can_hide(self):
        return hasattr(self._rooms_of(self.host.on("together")), "set_private")

    def _begin(self, file, goes_on, user, look=NO_LOOK, private=False):
        together = self.host.on("together")
        if not self.setting("parties") or not converts_live() or not self._rooms_of(together):
            raise LookupError("Watch parties in VRChat are turned off")
        if not file_of(file):
            raise LookupError("This video can't be sent to VRChat")
        rooms = self._rooms()
        for room, begun in list(self.begun.items()):
            if begun["user"] == user and room in rooms and rooms[room]["file"] == file:
                begun["next"] = goes_on
                if private and self._can_hide():  # copying the link again never makes it public
                    together.rooms.set_private(room, user, True)
                break
        else:
            viewer = f"vrchat-{secrets.token_hex(8)}"
            # it waits at the start until someone opens the link
            hide = {"private": True} if private and self._can_hide() else {}
            room = together.rooms.start(user, viewer, file, 0, False, **hide)["id"]
            until = time.monotonic() + PATIENCE
            self.begun[room] = {
                "user": user,
                "viewer": viewer,
                "next": goes_on,
                "seen": False,
                "until": until,
            }
            self.log(f"{user} started a watch party for VRChat", "watch")
        self.open = {i for i in self.open if i in rooms} | {room}
        self.looks = {i: found for i, found in self.looks.items() if i in rooms} | {room: look}
        self._prepare(file_of(file), look)
        return {"id": room, "url": own_link(party_id(room), user, self, "index.m3u8")}

    @staticmethod
    def _rooms_of(together):
        return getattr(together, "rooms", None)

    def _opened(self, room):
        # a player in VRChat asks for the list every few seconds
        begun = self.begun.get(room)
        if not begun:
            return
        begun["until"] = time.monotonic() + QUIET
        if not begun["seen"]:
            begun["seen"] = True
            state = self._rooms().get(room)
            if state and not state["playing"] and state["at"] == 0:
                self.host.on("together").rooms.update(room, begun["viewer"], 0, True)
        self._stay(room)

    def _stay(self, room):
        # for the others VRChat is one more person, who never has to load
        begun, rooms = self.begun[room], self._rooms_of(self.host.on("together"))
        if not rooms:
            return  # it is starting again, or off and then the time runs out
        try:
            state = rooms.wait(room, begun["viewer"], -1)
            if state["held"]:
                state = rooms.ready(room, begun["viewer"], state["mark"])
            party = self._party(party_id(room))
            # a page of whoever started it goes on by itself, an older Watch Together lets everyone do that
            alone = state.get("leading", state["count"]) == 1
            if begun["next"] and alone and party and party.over(state):
                following = episodes_from(play_id(file_of(state["file"])))[1:]
                if following:
                    # before zero, so it begins at the start when the last piece of this one is over
                    at, place = -party.planned(), place_of(following[0][0])
                    state = rooms.update(room, begun["viewer"], at, True, place)
                    if state["held"]:
                        rooms.ready(room, begun["viewer"], state["mark"])
        except (AttributeError, LookupError):
            self.begun.pop(room, None)  # it has ended
        except ConnectionError:
            pass  # Watch Together is starting again

    def _look_after(self):
        for room, begun in list(self.begun.items()):
            if time.monotonic() > begun["until"] or not self.setting("parties"):
                self._end(room)
            else:
                self._stay(room)

    def _end(self, room):
        # people on the website go on without it
        begun, rooms = self.begun.pop(room, None), self._rooms_of(self.host.on("together"))
        if begun and rooms:
            rooms.leave(room, begun["viewer"])

    @staticmethod
    def _owns(room, user):
        # an older Watch Together does not say who started it
        return user == room["owner"] if "owner" in room else user in room["people"]

    def _share_party(self, wanted, on, user, look=None):
        rooms = self._rooms()
        room = rooms.get(wanted)
        if not room or user not in room["people"] and (on is not True or wanted not in self._listed(user)):
            # everyone who can join may also watch it in VRChat
            raise LookupError("This watch party is not there for you anymore")
        if not self._owns(room, user):
            if on is not True or wanted not in self.open:
                raise LookupError(f"Only {room.get('owner', 'who started it')} can change this")
            look = None  # it stays as the owner chose
        if on is not True:
            self.open.discard(wanted)
            self._end(wanted)
            return {"url": ""}
        if not self.setting("parties") or not converts_live():
            raise LookupError("Watch parties in VRChat are turned off")
        if not file_of(room["file"]):
            raise LookupError("This video can't be sent to VRChat")
        self.open = {i for i in self.open if i in rooms} | {wanted}
        if look is not None:
            self.looks[wanted] = look
            self._prepare(file_of(room["file"]), look)
        return {"url": own_link(party_id(wanted), user, self, "index.m3u8")}

    def stream(self, wanted, name, viewer, user):
        party = self._party(wanted) if converts_live() else None
        if party and name == "index.m3u8":
            if party.room in self.open:
                self._opened(party.room)
            return Reply(party.playlist().encode(), "application/vnd.apple.mpegurl")
        if party:
            code, number, ending = [*name.split("."), "", "", ""][:3]
            if not number.isdigit() or ending != "ts":
                raise LookupError("Not found")
            return Reply(party.piece(code, int(number)), "video/mp2t")
        look, name = look_in(name)
        following = (episodes_from(wanted) or only(wanted)) if converts_live() else []
        if name in ("index.m3u8", "one.m3u8") and following:
            following = following[:1] if name == "one.m3u8" else following
            files = [(source_of(e[0], look), with_look(play_id(e[0]) + ".", look)) for e in following]
            return Reply(playlist_of(files, viewer, **chosen(look)).encode(), "application/vnd.apple.mpegurl")
        code, number, ending = [*name.split("."), "", "", ""][:3]
        path, original = self._file(following, code, look)
        if not number.isdigit() or ending != "ts" or not os.path.isfile(path or "-"):
            raise LookupError("This episode is not available")
        return Reply(stream_piece(path, viewer, int(number), original, **chosen(look)), "video/mp2t")

    @staticmethod
    def _file(following, code, look):
        for item in (i for episode in following for i in episode):
            original = original_of(item) or ""
            if play_id(item) == code:
                mark_opened(item)
                return source_of(item, look), original
            if item["converted"] and original and file_id(original) == code:
                # converted since the player got its list, it stays with the original
                return find_original(code), original
        return "", ""
