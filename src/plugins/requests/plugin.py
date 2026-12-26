from video.library import posters, recent
from core.pluginhost import Plugin
from video.posters import plain
from core.settings import DATA

from .wishes import Wishes


def is_here(title, year, kind):
    for item in (i for part in recent() for i in part):
        years = not year or not item["year"] or abs(item["year"] - year) <= 1
        same_kind = (item["season"] is None) == (kind == "movie")
        if same_kind and years and plain(item["title"]) == plain(title):
            return True
    return False


class Requests(Plugin):
    def setup(self):
        self.wishes = Wishes(DATA / "wishes.json", is_here)

    def badge(self):
        return self.wishes.waiting()

    def web(self, request):
        user, wishes = request.user, self.wishes
        data = request.query if request.body is None else request.body
        text = {k: str(data.get(k, "")) for k in ("q", "title", "year", "kind", "poster", "id")}
        if request.path == "search":
            query = text["q"].strip()[:80]
            return posters.suggest(query, "tv" if text["kind"] == "tv" else "movie") if query else []
        if request.path == "add" and request.body is not None:
            wishes.add(user, text["title"], text["year"], text["kind"], text["poster"])
            self.log(f"{user} requested {text['title'][:120]}", "people")
        if request.path == "remove" and request.body is not None:
            wishes.remove(text["id"], user)
        return wishes.of(user)

    def app(self, do, data):
        if do == "decide":
            title = self.wishes.decide(str(data["id"]), bool(data["approved"]))
            self.log(f"{'Approved' if data['approved'] else 'Declined'} the request for {title}", "people")
        elif do == "remove" and data.get("id"):
            self.wishes.remove(str(data["id"]))
        return self.wishes.overview()

    def account_removed(self, user):
        self.wishes.remove("", user.lower())
