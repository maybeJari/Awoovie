from core.plugin_api import Plugin, Reply, find_original

from .drawn import Drawn
from .streams import Streams

# what the browser of a viewer needs to convert by itself, see worker.js
BROWSER = ("worker.js", "mediabunny.js", "ac3.js", "dts.js", "truehd.js")


class Converter(Plugin):
    def setup(self):
        self.streams = None

    def start(self):
        drawn = Drawn(self.data / "subtitles", self.log)
        self.streams = Streams(lambda: max(1, self.setting("max_streams")), self.log, drawn)

    def stop(self):
        streams, self.streams = self.streams, None
        streams.end()

    def settings_changed(self):
        if not self.setting("live"):
            self.streams.close_all()

    def transcoder(self):
        return self.streams if self.setting("live") else None

    def status(self, user):
        # the version is in the addresses of the files, a browser keeps them until there is a new one
        return {"browser": self.setting("browser"), "version": self.about["version"]}

    def web(self, request):
        kind, _, name = request.path.partition("/")
        if self.setting("browser") == "off":
            raise LookupError("This is turned off")
        if kind == "browser" and name in BROWSER:
            data = (self.folder / "browser" / name).read_bytes()
            kept = {"Cache-Control": "private, max-age=604800"}
            return Reply(data, "text/javascript; charset=utf-8", kept)
        if kind == "track":
            path = find_original(name)
            if path:
                return self.streams.track(path)
        raise LookupError("Not found")
