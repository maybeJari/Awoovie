from core.plugin_api import DATA, Plugin, share_address, upload_soon

from .codes import Invites, scramble


class Inviting(Plugin):
    # signup.html is the page people make their account on, login.py takes what they send

    def setup(self):
        self.invites = Invites(DATA / "invites.json")

    def mark(self, found):
        # the app asks this for a code, and also calls it with the library like in every other plugin
        return scramble(found) if isinstance(found, str) else None

    def badge(self):
        return len(self.invites.requests)

    def web(self, request):
        user = request.user
        if request.body is not None and request.admin:
            self.invites.make(user)
            upload_soon()
        elif request.body is not None and self.invites.ask(user):
            self.log(f"{user} asked for an invite code for a friend", "people")
        return {**self.invites.of(user), "site": share_address()}

    def app(self, do, data):
        if do == "make":
            # for a request, or one the admin sends themselves
            user = str(data.get("user", "")).lower()
            if user and user not in self.invites.requests:
                raise ValueError("That request is not there anymore")
            self.invites.make(user)
            self.log(f"Gave {user} an invite code" if user else "Made an invite code", "people")
            upload_soon()
        elif do == "decline":
            self.invites.decline(str(data["user"]))
            self.log(f"Declined the invite code request of {data['user']}", "people")
        elif do == "remove":
            self.invites.remove(str(data["code"]))
            upload_soon()
        return self.invites.overview()

    def account_removed(self, user):
        self.invites.remove_user(user.lower())
