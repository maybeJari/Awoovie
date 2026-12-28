from core.plugin_api import Plugin


class Series(Plugin):
    def shows_item(self, item):
        return item["season"] is not None
