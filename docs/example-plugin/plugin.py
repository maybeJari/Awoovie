import json
import threading

from core.pluginhost import Plugin


class Guestbook(Plugin):
    def setup(self):
        self.lock = threading.Lock()

    def check_settings(self, new):
        if new.get("most", 1) < 1:
            raise ValueError("Keep at least one message")

    def web(self, request):
        # two people can ask for something at the same moment
        with self.lock:
            file = self.data / "messages.json"
            messages = json.loads(file.read_text("utf-8")) if file.exists() else []
            if request.body is not None:
                text = str(request.body.get("text", "")).strip()[:200]
                if not text:
                    raise ValueError("Write something first")
                messages = [{"user": request.user, "text": text}, *messages][: self.setting("most")]
                file.write_text(json.dumps(messages), "utf-8")
                self.log("Someone wrote in the guestbook", detail=request.user)
        return messages
