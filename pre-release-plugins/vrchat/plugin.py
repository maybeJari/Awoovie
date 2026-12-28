import os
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
    path_of,
    playlist_of,
    shown,
    stream_piece,
)

from .party import Party, file_of, place_of

IN_A_ROW = 12  # episodes in one link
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


def party_id(room):
    return file_id(f"party {room}")


class VRChat(Plugin):
    # players there can't sign in, and only know the link they were given
    opens_files = True

    def setup(self):
        self.parties, self.open = {}, set()  # open has the rooms that are sent to VRChat
        self.begun = {}  # the ones that began with a link, they go on without anyone on the website

    def start(self):
        self.parties, self.open, self.begun = {}, set(), {}
        shutil.rmtree(self.data / "stills", ignore_errors=True)
        self.loop(self._look_after, 10, "Could not look after the watch parties in VRChat")

    def stop(self):
        for room in list(self.begun):
            self._end(room)

    def opens_old_files(self):
        return self.setting("open_links")

    def web(self, request):
        if request.path == "party" and request.body is not None and request.body.get("file"):
            return self._begin(str(request.body["file"]), request.body.get("next") is True, request.user)
        if request.path == "party" and request.body is not None:
            return self._share_party(str(request.body.get("id", "")), request.body.get("on"), request.user)
        # one link that goes on with the next episodes
        if request.path != "episodes":
            raise LookupError("Not found")
        url = request.query.get("id", "")
        item = next((i for part in library_items() for i in part if i["url"] == url), None)
        if not converts_live() or not item or not episodes_from(play_id(item)):
            raise LookupError("This episode is not available")
        return {"url": own_link(play_id(item), request.user, self, "index.m3u8")}

    def status(self, user):
        on = self.setting("parties") and converts_live()
        rooms = self._rooms() if on else {}
        return {
            "parties": on,
            "open": [i for i in rooms if i in self.open],
            "listed": self._listed(user) if rooms else [],
            # the ones that can be sent to VRChat
            "fits": [i for i, r in rooms.items() if file_of(r["file"])],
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
                find = lambda: self._shared().get(room)
                self.parties.setdefault(wanted, Party(room, find, self.data / "stills"))
        return self.parties.get(wanted)

    # ---- parties that begin in VRChat

    def _begin(self, file, goes_on, user):
        together = self.host.on("together")
        if not self.setting("parties") or not converts_live() or not self._rooms_of(together):
            raise LookupError("Watch parties in VRChat are turned off")
        if not file_of(file):
            raise LookupError("This video can't be sent to VRChat")
        rooms = self._rooms()
        for room, begun in list(self.begun.items()):
            if begun["user"] == user and room in rooms and rooms[room]["file"] == file:
                begun["next"] = goes_on
                break
        else:
            viewer = f"vrchat-{secrets.token_hex(8)}"
            # it waits at the start until someone opens the link
            room = together.rooms.start(user, viewer, file, 0, False)["id"]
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
        try:
            state = rooms.wait(room, begun["viewer"], -1)
            if state["held"]:
                state = rooms.ready(room, begun["viewer"], state["mark"])
            party = self._party(party_id(room))
            # with others in it their page goes on by itself
            if begun["next"] and state["count"] == 1 and party and party.over(state):
                following = episodes_from(play_id(file_of(state["file"])))[1:]
                if following:
                    # before zero, so it begins at the start when the last piece of this one is over
                    at, place = -party.planned(), place_of(following[0][0])
                    state = rooms.update(room, begun["viewer"], at, True, place)
                    if state["held"]:
                        rooms.ready(room, begun["viewer"], state["mark"])
        except (AttributeError, LookupError):
            self.begun.pop(room, None)  # it has ended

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

    def _share_party(self, wanted, on, user):
        rooms = self._rooms()
        room = rooms.get(wanted)
        if not room or user not in room["people"] and (on is not True or wanted not in self._listed(user)):
            # everyone who can join may also watch it in VRChat, only the people in it can end that
            raise LookupError("This watch party is not there for you anymore")
        if on is not True:
            self.open.discard(wanted)
            self._end(wanted)
            return {"url": ""}
        if not self.setting("parties") or not converts_live():
            raise LookupError("Watch parties in VRChat are turned off")
        if not file_of(room["file"]):
            raise LookupError("This video can't be sent to VRChat")
        self.open = {i for i in self.open if i in rooms} | {wanted}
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
        following = episodes_from(wanted) if converts_live() else []
        if name == "index.m3u8" and following:
            files = [(path_of(e[0]), play_id(e[0]) + ".") for e in following]
            return Reply(playlist_of(files, viewer).encode(), "application/vnd.apple.mpegurl")
        code, number, ending = [*name.split("."), "", "", ""][:3]
        path, original = self._file(following, code)
        if not number.isdigit() or ending != "ts" or not os.path.isfile(path or "-"):
            raise LookupError("This episode is not available")
        return Reply(stream_piece(path, viewer, int(number), original), "video/mp2t")

    @staticmethod
    def _file(following, code):
        for item in (i for episode in following for i in episode):
            original = original_of(item) or ""
            if play_id(item) == code:
                mark_opened(item)
                return path_of(item), original
            if item["converted"] and original and file_id(original) == code:
                # converted since the player got its list, it stays with the original
                return find_original(code), original
        return "", ""
