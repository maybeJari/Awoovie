import time

from core.plugin_api import (
    Plugin,
    Reply,
    home_address,
    library_items,
    read_json,
    shown,
    website_address,
    write_json,
)

from .guests import Guests, item_at, place_of
from .rooms import Restarting, Rooms

TOO_LATE = 600  # seconds after which the parties from before a restart are over
SETTLE = 60  # other plugins may need this long before their videos are there again


class Together(Plugin):
    beacons = ("leave",)
    outside = ("/party/",)  # for people without an account, only while the owner allows that

    def setup(self):
        self.rooms, self.settled = Rooms(self.log), 0

    def start(self):
        # goes on with the parties from before the app or this plugin started again
        file = self.data / "parties.json"
        saved = read_json(file, {})
        file.unlink(missing_ok=True)
        away = time.time() - saved.get("time", 0)
        if 0 <= away < TOO_LATE and saved["rooms"]:
            self.rooms.restore(saved["rooms"], away)
            self.settled = time.monotonic() + SETTLE

    def stop(self):
        before, self.rooms = self.rooms, Rooms(self.log)
        saved = before.close()
        if saved:
            write_json(self.data / "parties.json", {"time": time.time(), "rooms": saved})

    def settings_changed(self):
        if not self.setting("guests"):
            self.rooms.drop_guests()

    def visit(self, request):
        return Guests(self).answer(request)

    def _told(self, state, request):
        # what the page of someone with an account gets
        yours = state["owner"] == request.user
        return {**state, "yours": yours, "invite": self._invite(state, request.base)}

    def _invite(self, state, base=""):
        # the link for people without an account, empty when they can't join
        if not self.setting("guests") or not item_at(state["file"]):
            return ""
        site = website_address()
        if not site.startswith("https://"):
            site = home_address() or base  # only people at home can open it then
        return f"{site}/party/{state['id']}/{self.rooms.key(state['id'])}"

    def _shared(self, wanted, user):
        # a video that another plugin brings along, like one in a Jellyfin
        found = self.host.ask("video", wanted, user)
        return found.item if found else None

    def _title(self, wanted, user):
        # empty when it is not there, or not for this user
        items = [i for part in library_items() for i in part if place_of(i) == wanted and shown(i)]
        if not items:
            items = [found[1] for found in [self._shared(wanted, user)] if found]
        if not items:
            return ""
        i = items[0]
        number = f" S{i['season']:02}E{i['episode']:02}" if i["season"] is not None and i["episode"] else ""
        return i["title"] + number

    def status(self, user):
        found = []
        for room in self.rooms.open_rooms():
            owner = user == room["owner"]
            yours = owner or user in room["people"]
            # a private one is only there for who started it
            title = self._title(room["file"], user) if owner or not room["private"] else ""
            if not title:
                continue
            about = {k: room[k] for k in ("id", "people", "private")}
            about.update(title=title, owner=owner, yours=yours)
            try:
                found.append({**about, "invite": self._invite(room) if yours else ""})
            except LookupError:
                pass  # it ended just now
        return found

    def web(self, request):
        try:
            return self._web(request)
        except Restarting:
            return Reply(status=503)

    def _web(self, request):
        rooms, user = self.rooms, request.user
        wanted, _, do = request.path.partition("/")
        data = request.query if request.body is None else request.body
        do = do if request.body is not None else ""
        viewer = str(data.get("viewer", ""))[:40]
        file = str(data.get("file", ""))
        if file and not self._title(file, user):
            raise LookupError("This video is not here anymore")
        at, playing = min(max(0.0, float(data.get("at", 0))), 1e6), data.get("playing") is True
        if wanted == "start" and request.body is not None:
            title = self._title(file, user)
            if not title:
                raise LookupError("This video is not here anymore")
            private = data.get("private") is True
            hidden = private or self._shared(file, user)  # what is in someone's jellyfin stays between them
            self.log(f"{user} started a watch party", "watch", "" if hidden else title, simple=False)
            return self._told(rooms.start(user, viewer, file, at, playing, private), request)
        if do == "leave":
            rooms.leave(wanted, viewer)
            return {}
        if not self._title(rooms.file(wanted), user):
            if time.monotonic() < self.settled:
                raise Restarting("Not everything is there yet")
            raise LookupError("This video is not shared with you")
        if do == "join":
            state = rooms.join(wanted, user, viewer)
        elif do == "ready":
            state = rooms.ready(wanted, viewer, data.get("mark"))
        elif do == "settle":
            state = rooms.settle(wanted, viewer, at)
        elif do == "private":
            state = rooms.set_private(wanted, user, data.get("private") is True, viewer)
        elif do == "set":
            state = rooms.update(wanted, viewer, at, playing, file)
        else:
            have = str(data.get("have", ""))
            state = rooms.wait(wanted, viewer, int(have) if have.isdigit() else 0)
        return self._told(state, request)
