from video.library import recent, shown
from core.pluginhost import Plugin

from .rooms import Rooms


class Together(Plugin):
    beacons = ("leave",)

    def setup(self):
        self.rooms = Rooms(self.log)

    def stop(self):
        self.rooms = Rooms(self.log)

    def _shared(self, wanted, user):
        # a video in a jellyfin that is shared with this user
        jellyfin = self.host.on("jellyfin")
        return jellyfin.find(wanted, user) if jellyfin else None

    def _title(self, wanted, user):
        # empty when it is not there, or not for this user. The address of a file changes when it is
        # converted, so people who watch together go by the episode. Same as placeKey() on the page.
        def name(i):
            number = i["file"] if i["episode"] is None else i["episode"]
            return i["key"] if i["season"] is None else f"{i['key']}|{i['season']}|{number}"

        items = [i for part in recent() for i in part if name(i) == wanted and shown(i)]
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
            title = self._title(room["file"], user)
            if title:
                found.append({"id": room["id"], "people": room["people"], "title": title})
        return found

    def web(self, request):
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
            private = self._shared(file, user)  # what is in someone's jellyfin stays between them
            self.log(f"{user} started a watch party", "watch", "" if private else title, simple=False)
            return rooms.start(user, viewer, file, at, playing)
        if do == "leave":
            rooms.leave(wanted, viewer)
            return {}
        if not self._title(rooms.file(wanted), user):
            raise LookupError("This video is not shared with you")
        if do == "join":
            return rooms.join(wanted, user, viewer)
        if do == "ready":
            return rooms.ready(wanted, viewer, data.get("mark"))
        if do == "settle":
            return rooms.settle(wanted, viewer, at)
        if do == "set":
            return rooms.update(wanted, viewer, at, playing, file)
        have = str(data.get("have", ""))
        return rooms.wait(wanted, viewer, int(have) if have.isdigit() else 0)
