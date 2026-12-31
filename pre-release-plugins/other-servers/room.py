import threading
import time

GRACE = 30  # seconds, players close a connection and open another one when someone skips
PAGE = 75  # the website says every 20 seconds that it is still playing


class Room:
    # how much is playing from every server right now, for owners who set a limit. What goes through this pc
    # counts while it is being sent. Other players connect to the server by themselves, so nobody tells when
    # they stop: theirs count until the video would be over, or until they start another one.
    def __init__(self):
        self.items, self.lock = {}, threading.Lock()

    def _playing(self, server):
        now, found = time.time(), self.items.setdefault(server["id"], {})
        for key in [k for k, i in found.items() if not i["open"] and i["until"] < now]:
            del found[key]
        return found

    def _free(self, server, kind, who, code):
        # the same player doesn't count twice, not even when it goes on to another video
        others = [
            i
            for (player, playing), i in self._playing(server).items()
            if (player, playing) != (who, code) and (player != who or i["open"])
        ]
        if server["streams"] and len(others) >= server["streams"]:
            return False
        converting = sum(i["kind"] == "transcode" for i in others)
        return kind != "transcode" or not server["transcodes"] or converting < server["transcodes"]

    def free(self, server, kind, who, code):
        with self.lock:
            return self._free(server, kind, who, code)

    def take(self, server, kind, who, code, seconds, page=False, opened=False):
        # page means that the website is going to call stay(), opened that close() follows
        with self.lock:
            if not self._free(server, kind, who, code):
                return False
            found = self._playing(server)
            for key in [k for k, i in found.items() if k[0] == who and k[1] != code and not i["open"]]:
                del found[key]
            before = found.get((who, code), {"open": 0})
            found[who, code] = {
                "kind": kind,
                "page": page,
                "open": before["open"] + opened,
                "until": time.time() + seconds,
            }
            return True

    def close(self, server, who, code):
        with self.lock:
            item = self.items.get(server["id"], {}).get((who, code))
            if item:
                item["open"] = max(0, item["open"] - 1)
                item["until"] = max(item["until"], time.time() + GRACE)

    def stay(self, server, players, code):
        with self.lock:
            for who in players:
                item = self._playing(server).get((who, code))
                if item and item["page"]:
                    item["until"] = time.time() + PAGE

    def forget(self, server):
        with self.lock:
            self.items.pop(server, None)


class Counted:
    # the answer of a server, that tells when it was closed
    def __init__(self, response, closed):
        self.response, self.closed = response, closed

    def __getattr__(self, name):
        return getattr(self.response, name)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.response.close()
        closed, self.closed = self.closed, None
        if closed:
            closed()
