import os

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


class VRChat(Plugin):
    # players there can't sign in, and only know the link they were given
    opens_files = True

    def opens_old_files(self):
        return self.setting("open_links")

    def web(self, request):
        # one link that goes on with the next episodes
        if request.path != "episodes":
            raise LookupError("Not found")
        url = request.query.get("id", "")
        item = next((i for part in library_items() for i in part if i["url"] == url), None)
        if not converts_live() or not item or not episodes_from(play_id(item)):
            raise LookupError("This episode is not available")
        return {"url": own_link(play_id(item), request.user, self, "index.m3u8")}

    def stream(self, wanted, name, viewer, user):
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
