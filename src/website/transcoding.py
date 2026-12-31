# Converting videos while they play is done by a plugin. This passes on what the rest of the app wants to the one
# that does it, see transcoder() in core/pluginhost.py
from core.pluginhost import Moved, Plugin, host


class Transcoding:
    def __init__(self, built_in):
        self.built_in = built_in

    def engine(self):
        found = host.ask("transcoder")
        if found:
            return found
        # versions of Online Converter from before a plugin could do this only have the switch for it
        old = host.on("converter")
        if old and type(old).transcoder is Plugin.transcoder and host.value("converter", "live", False):
            return self.built_in
        return None

    def _need(self):
        engine = self.engine()
        if not engine:
            raise LookupError("This server does not convert videos while they play")
        return engine

    def details(self, path):
        return self._need().details(path)

    def playlist(self, path, viewer):
        return self._need().playlist(path, viewer)

    def playlist_of(self, files, viewer, choice=("", "")):
        return self._need().playlist_of(files, viewer, choice)

    def languages(self, path):
        return self._need().languages(path)

    def piece(self, path, kind, viewer, number, choice=("", "")):
        while True:
            engine = self._need()
            try:
                return engine.piece(path, kind, viewer, number, choice)
            except Moved:
                # when the plugins were loaded again, the new one goes on where this one stopped
                host.wait()
                if self.engine() in (engine, None):
                    raise

    # nothing to do for these while nobody converts

    def prepare(self, path, kind, choice=("", "")):
        if engine := self.engine():
            engine.prepare(path, kind, choice)

    def stay(self, viewer):
        if engine := self.engine():
            engine.stay(viewer)

    def stop(self, path, viewer):
        if engine := self.engine():
            engine.stop(path, viewer)

    def has_room(self, path=""):
        engine = self.engine()
        return bool(engine) and engine.has_room(path)

    def playing(self, path):
        engine = self.engine()
        return bool(engine) and engine.playing(path)

    def busy(self):
        engine = self.engine()
        return bool(engine) and engine.busy()

    def close_all(self):
        # the ones of plugins stop with their plugin
        self.built_in.close_all()
