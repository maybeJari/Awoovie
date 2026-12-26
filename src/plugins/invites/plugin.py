from website import hosting
from core.pluginhost import Plugin
from core.settings import DATA

from .codes import Invites, scramble


class Inviting(Plugin):
    # signup.html is the page people make their account on, login.py takes what they send
    mark = staticmethod(scramble)

    def setup(self):
        self.invites = Invites(DATA / "invites.json")

    def badge(self):
        return len(self.invites.requests)

    def web(self, request):
        from website.services import share_address

        user = request.user
        if request.body is not None and request.admin:
            self.invites.make(user)
            hosting.upload_soon()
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
            hosting.upload_soon()
        elif do == "decline":
            self.invites.decline(str(data["user"]))
            self.log(f"Declined the invite code request of {data['user']}", "people")
        elif do == "remove":
            self.invites.remove(str(data["code"]))
            hosting.upload_soon()
        return self.invites.overview()

    def account_removed(self, user):
        self.invites.remove_user(user.lower())
