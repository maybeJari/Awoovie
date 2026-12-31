from core.plugin_api import Plugin


class Korean(Plugin):
    # the app finds out what is Korean by itself, because those have a language of their own in Settings
    def shows_item(self, item):
        return bool(item.get("korean"))
