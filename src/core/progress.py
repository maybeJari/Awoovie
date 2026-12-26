import threading


class Progress:
    # how far the app is with starting or closing, the window shows it
    def __init__(self):
        self.phase, self.stage, self.percent = "starting", "Starting", 0
        self.lock = threading.Lock()
        self.seen = threading.Event()  # the window knows that everything has stopped

    def _step(self, phase, stage, percent):
        # the same work is also done at other times, that is not shown
        if self.phase == phase:
            self.stage, self.percent = stage, percent

    def starting(self, stage, percent):
        self._step("starting", stage, percent)

    def closing(self, stage, percent):
        self._step("closing", stage, percent)

    def ready(self):
        with self.lock:
            if self.phase == "starting":
                self.phase, self.stage, self.percent = "ready", "Ready", 100

    def close(self):
        # false when it is closing already
        with self.lock:
            if self.leaving():
                return False
            self.phase, self.stage, self.percent = "closing", "Closing", 0
            return True

    def closed(self):
        self.phase, self.stage, self.percent = "closed", "Goodbye", 100

    def leaving(self):
        return self.phase in ("closing", "closed")

    def overview(self):
        if self.phase == "closed":
            self.seen.set()
        return {"phase": self.phase, "stage": self.stage, "percent": self.percent}


progress = Progress()
