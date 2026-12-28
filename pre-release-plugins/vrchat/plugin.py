import os
import shutil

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

from .party import Party, file_of

IN_A_ROW = 12  # episodes in one link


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

    def start(self):
        self.parties, self.open = {}, set()
        shutil.rmtree(self.data / "stills", ignore_errors=True)

    def opens_old_files(self):
        return self.setting("open_links")

    def web(self, request):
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
        }

    def _listed(self, user):
        # the parties this person can join, in the order the front page shows them
        together = self.host.on("together")
        return [r["id"] for r in together.status(user)] if together else []

    def _rooms(self):
        # Watch Together can be off, or another version of it
        rooms = getattr(self.host.on("together"), "rooms", None)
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

    def _share_party(self, wanted, on, user):
        rooms = self._rooms()
        room = rooms.get(wanted)
        if not room or user not in room["people"] and (on is not True or wanted not in self._listed(user)):
            # everyone who can join may also watch it in VRChat, only the people in it can end that
            raise LookupError("This watch party is not there for you anymore")
        if on is not True:
            self.open.discard(wanted)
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
