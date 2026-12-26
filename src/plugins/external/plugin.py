import http.client

from core.pluginhost import Offline, Plugin

from . import sources


class External(Plugin):
    # films that stream from other websites
    def web(self, request):
        query = request.query
        try:
            if "id" in query:
                return sources.item(query.get("source", ""), query["id"])
            wanted = (query.get("kind", ""), query.get("source", ""), query.get("next", ""))
            found = sources.search(query.get("q", "")[:60], *wanted)
        except (OSError, LookupError, TypeError, http.client.HTTPException) as error:
            self.log("An external source did not answer", "warning", error, simple=False)
            raise Offline("This source is not answering right now. Try again in a moment.") from None
        for error in found.pop("errors"):
            self.log("An external source did not answer", "warning", error, simple=False)
        return found
