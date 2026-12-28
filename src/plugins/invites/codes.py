import hashlib
import secrets
import threading
import time

from core.plugin_api import read_json, write_json

LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"


def scramble(code):
    # spaces, dashes and capitals don't matter when typing it
    plain = "".join(c for c in code.lower() if c.isalnum())
    return hashlib.sha256(plain.encode()).hexdigest()


class Invites:
    # codes for making an account, each works once
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        saved = read_json(file, {})
        self.codes, self.requests = saved.get("codes", []), saved.get("requests", {})

    def _save(self):
        used = [c for c in self.codes if c["used"]]
        forget = {c["code"] for c in used[:-100]}
        self.codes = [c for c in self.codes if c["code"] not in forget]
        write_json(self.file, {"codes": self.codes, "requests": self.requests})

    def make(self, user=""):
        # for a user who asked, or for the admin to send themselves
        text = "".join(secrets.choice(LETTERS) for _ in range(12))
        code = "-".join((text[:4], text[4:8], text[8:]))
        with self.lock:
            self.requests.pop(user, None)
            self.codes.append({"code": code, "for": user, "made": int(time.time()), "used": ""})
            self._save()
        return code

    def ask(self, user):
        with self.lock:
            if user in self.requests:
                return False
            self.requests[user] = int(time.time())
            self._save()
        return True

    def decline(self, user):
        with self.lock:
            self.requests.pop(user, None)
            self._save()

    def remove(self, code):
        with self.lock:
            self.codes = [c for c in self.codes if c["code"] != code]
            self._save()

    def remove_user(self, user):
        with self.lock:
            self.requests.pop(user, None)
            self.codes = [c for c in self.codes if c["for"] != user or c["used"]]
            self._save()

    def valid(self, mark):
        return any(scramble(c["code"]) == mark and not c["used"] for c in list(self.codes))

    def use(self, mark, name, make_account):
        # nobody else can use the code while the account is made
        with self.lock:
            found = next((c for c in self.codes if scramble(c["code"]) == mark and not c["used"]), None)
            if not found:
                raise LookupError("This invite code is wrong or was already used.")
            make_account()
            found["used"] = name
            self._save()
        return found["for"]

    def marks(self):
        # the hosted website can check a code with these, but not show it
        return sorted(scramble(c["code"]) for c in list(self.codes) if not c["used"])

    def of(self, user):
        mine = [{k: c[k] for k in ("code", "used")} for c in self.codes if c["for"] == user]
        return {"codes": mine[::-1], "waiting": user in self.requests}

    def overview(self):
        return {
            "requests": [{"user": u, "at": at} for u, at in list(self.requests.items())],
            "codes": self.codes[::-1],
        }
