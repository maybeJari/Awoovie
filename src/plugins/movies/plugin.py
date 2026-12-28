from core.plugin_api import Plugin


class Movies(Plugin):
    def shows_item(self, item):
        return item["season"] is None
