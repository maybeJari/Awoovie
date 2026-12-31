import base64
import hashlib
import hmac
import http.client
import json
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler

from website import hosting
from video import media
from core.pluginhost import Offline, Pass, Redirect, Reply, Request, asking, host
from website.services import front, website
from core.settings import PUBLIC_FILES, RESOURCES, SITE, config
from video.streams import Busy, Moved
from core.templates import login_page, signup_page, web_manifest

COOKIE = "ms_session"
MAX_FAILS, BLOCK_SECONDS = 5, 15 * 60
# our own pictures by file, those from a Jellyfin by what they belong to
PICTURE = re.compile(r"(?:posters|covers)/[0-9a-f]{16}\.(?:jpg|png|webp)|(?:poster|cover)/[0-9a-f]{16}")
WRONG_SECONDS = 1.5  # how long a wrong sign-in takes


class Sessions:
    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.items = {k: v for k, v in media.read_json(file, {}).items() if isinstance(v, dict)}
        self.cut_file = file.with_name("signouts.json")
        self.cuts = media.read_json(self.cut_file, {})

    @staticmethod
    def _hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def _save(self, items):
        now = time.time()
        self.items = {k: v for k, v in items.items() if v["until"] > now}
        media.write_json(self.file, self.items)

    def create(self, user, seconds):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self._save(
                {**self.items, self._hash(token): {"user": user.lower(), "until": time.time() + seconds}}
            )
        return token

    def user(self, token):
        found = self.items.get(self._hash(token)) if token else None
        return found["user"] if found and found["until"] > time.time() else ""

    def valid(self, token):
        return bool(self.user(token))

    def remove(self, token):
        with self.lock:
            key = self._hash(token)
            self._save({k: v for k, v in self.items.items() if k != key})

    def signed_out(self, user):
        return self.cuts.get(user, 0)

    def sign_out(self, user):
        with self.lock:
            self.cuts = {**self.cuts, user.lower(): int(time.time())}
            media.write_json(self.cut_file, self.cuts)
            self._save({k: v for k, v in self.items.items() if v["user"] != user.lower()})

    def count(self, user):
        return sum(v["user"] == user.lower() and v["until"] > time.time() for v in list(self.items.values()))


class Accounts:
    ROUNDS = 600_000

    def __init__(self, file):
        self.file, self.lock = file, threading.Lock()
        self.items = media.read_json(file, {})

    def _hash(self, password, salt, rounds):
        return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), rounds).hex()

    def _save(self, items):
        media.write_json(self.file, items)
        self.items = items

    def exists(self, name):
        return name.lower() in self.items

    def _password(self, password):
        if len(password) < 8:
            raise ValueError("The password needs at least 8 characters")
        salt = secrets.token_hex(16)
        return {"salt": salt, "rounds": self.ROUNDS, "hash": self._hash(password, salt, self.ROUNDS)}

    def add(self, name, password="", secret=None):
        # secret is a password that is scrambled already, from the hosted website
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", name):
            raise ValueError("Username may only contain letters, numbers, dot, dash and underscore")
        with self.lock:
            if self.exists(name):
                raise ValueError(f"There is already an account called {name}")
            self._save(
                {
                    **self.items,
                    name.lower(): {"name": name, "last": 0, **(secret or self._password(password))},
                }
            )

    def set_password(self, name, password="", secret=None):
        with self.lock:
            key = name.lower()
            self._save({**self.items, key: {**self.items[key], **(secret or self._password(password))}})

    def remove(self, name):
        with self.lock:
            self._save({k: v for k, v in self.items.items() if k != name.lower()})

    def check(self, name, password):
        user = self.items.get(name.lower())
        return bool(user) and secrets.compare_digest(
            self._hash(password, user["salt"], user["rounds"]), user["hash"]
        )

    def can_convert(self, name):
        return bool(self.items.get(name.lower(), {}).get("convert"))

    def set_convert(self, name, allowed):
        with self.lock:
            key = name.lower()
            if key in self.items:
                self._save({**self.items, key: {**self.items[key], "convert": bool(allowed)}})

    def seen(self, name):
        with self.lock:
            key = name.lower()
            if key in self.items:
                self._save({**self.items, key: {**self.items[key], "last": int(time.time())}})


class Links:
    # links to originals for players that can't sign in
    DAYS = 7

    def __init__(self, file, password_mark, users):
        self.password_mark, self.users = password_mark, users
        saved = media.read_json(file, {})
        if "secret" not in saved:
            saved = {"secret": secrets.token_hex(32)}
            media.write_json(file, saved)
        self.secret = bytes.fromhex(saved["secret"])

    def _short(self, text, size):
        return hmac.new(self.secret, text.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:size]

    def file_key(self, name):
        # converted files play without signing in, but nobody can guess their links
        return self._short(f"file\n{name}", 24)

    def file_valid(self, uri):
        path, _, query = uri.partition("?")
        key = urllib.parse.parse_qs(query).get("key", [""])[0]
        return hmac.compare_digest(self.file_key(urllib.parse.unquote(path)[1:]).encode(), key.encode())

    def _tag(self, user):
        # links get posted in public places, so they don't say whose they are
        return self._short(f"who\n{user}", 10)

    def _user_of(self, tag):
        # links from before had the name in them, they work until they run out
        return next((u for u in self.users() if self._tag(u) == tag), tag)

    def _sign(self, path, user, until):
        # includes the password so changing it kills old links
        text = "\n".join((path, user, str(until), self.password_mark(user)))
        return hmac.new(self.secret, text.encode("utf-8", "replace"), hashlib.sha256).hexdigest()

    def create(self, url, user):
        until = int(time.time()) + self.DAYS * 86400
        return f"{url}?key={until}.{self._sign(urllib.parse.unquote(url), user, until)}.{self._tag(user)}"

    def stream(self, wanted, user, name="index.m3u8", use="stream"):
        # for one file only, so it can be shared without giving away the rest. Ones for a plugin stop when
        # it is turned off
        until = int(time.time()) + self.DAYS * 86400
        path = f"/{use}/{wanted}"
        return f"/stream/{until}.{self._sign(path, user, until)}.{self._tag(user)}/{wanted}/{name}"

    def stream_user(self, key, wanted):
        # who made this link and which plugin answers it, if that is not the app itself
        m = re.fullmatch(r"(\d{1,12})\.([0-9a-f]{64})\.([\w.-]+)", key)
        user = self._user_of(m[3]) if m else ""
        if not m or int(m[1]) < time.time() or not self.password_mark(user):
            return "", ""
        running = [p.id for p in host.running()]
        uses = {"stream": "", **{name: "" for name in running}, **{f"{name}/own": name for name in running}}
        for use, plugin in uses.items():
            if hmac.compare_digest(self._sign(f"/{use}/{wanted}", user, int(m[1])), m[2]):
                return user, plugin
        return "", ""

    def picture(self, name, user):
        # for Discord and the like. It opens this picture only, never the video that goes with it
        until = int(time.time()) + self.DAYS * 86400
        return (
            f"/stream/picture/{until}.{self._sign(f'/picture/{name}', user, until)}.{self._tag(user)}/{name}"
        )

    def picture_user(self, key, name):
        m = re.fullmatch(r"(\d{1,12})\.([0-9a-f]{64})\.([\w.-]+)", key)
        user = self._user_of(m[3]) if m else ""
        if not m or int(m[1]) < time.time() or not self.password_mark(user):
            return ""
        return user if hmac.compare_digest(self._sign(f"/picture/{name}", user, int(m[1])), m[2]) else ""

    def iptv_key(self, user):
        return self._sign("iptv", user, 0)[:24]

    def iptv_valid(self, user, key):
        return bool(self.password_mark(user)) and hmac.compare_digest(
            self.iptv_key(user).encode(), key.encode()
        )

    def valid(self, uri):
        path, _, query = uri.partition("?")
        m = re.fullmatch(r"key=(\d{1,12})\.([0-9a-f]{64})\.([\w.-]+)", query)
        path = urllib.parse.unquote(path)
        if not m or not path.startswith(("/original/", "/music/")) or int(m[1]) < time.time():
            return False
        user = self._user_of(m[3])
        return bool(self.password_mark(user)) and hmac.compare_digest(self._sign(path, user, int(m[1])), m[2])


def public_file(name):
    return web_manifest() if name.endswith(".webmanifest") else (RESOURCES / "public" / name).read_bytes()


def make_handler(sessions, accounts, actions, links, verify_port, log):
    fails, busy = {}, threading.Lock()

    def password_ok(username, password):
        if accounts.exists(username):
            return accounts.check(username, password)
        if username.lower() == config["username"].lower():
            username = config["username"]
        # the main account is a bcrypt hash, caddy checks that for us
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        connection = http.client.HTTPConnection("127.0.0.1", verify_port, timeout=20)
        try:
            connection.request("GET", "/", headers={"Authorization": "Basic " + token})
            status = connection.getresponse().status
        finally:
            connection.close()
        if status not in (204, 401):
            raise RuntimeError(f"password check answered {status}")
        return status == 204

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def version_string(self):
            return "Media"  # not which versions run here

        def log_message(self, *args):
            pass

        def parse_request(self):
            asking.ip = ""
            if not super().parse_request():
                return False
            # programs on this pc have no name here, they work for someone else
            asking.ip = self._client() if self.headers.get("X-Forwarded-For") else ""
            return True

        def _token(self):
            m = re.search(rf"(?:^|;\s*){COOKIE}=([\w-]+)", self.headers.get("Cookie", ""))
            return m[1] if m else ""

        def _client(self):
            # only the tunnel may say who the visitor is
            ip = self.headers.get("X-Forwarded-For", "127.0.0.1").split(",")[-1].strip()
            if ip in ("127.0.0.1", "::1"):
                ip = self.headers.get("CF-Connecting-IP", "local")
            return ":".join(ip.split(":")[:4]) if ":" in ip else ip

        def _reply(self, code, body="", location=None, cookie=None):
            body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            if location:
                self.send_header("Location", location)
            if cookie is not None:
                secure = "; Secure" if '"https"' in self.headers.get("CF-Visitor", "") else ""
                self.send_header("Set-Cookie", f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax{secure}")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _base(self):
            # the address the app used, so it works at home and from outside
            host = self.headers.get("Host", "")
            secure = '"https"' in self.headers.get("CF-Visitor", "")
            if not re.fullmatch(r"[\w.-]+(:\d+)?|\[[\da-f:]+\](:\d+)?", host, re.I):
                host = "127.0.0.1"
            return f"{'https' if secure else 'http'}://{host}"

        def _data(self, data, content_type, code=200):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                # in small pieces, the timeout is for each of them
                for start in range(0, len(data), 65536):
                    self.wfile.write(data[start : start + 65536])

        def _front(self):
            # the public address sends people to the hosted website, if that is the only one
            public = urllib.parse.urlsplit(website()).netloc
            same = public and self.headers.get("Host", "").lower() == public.lower()
            return front() if same and front() != website() else "/"

        def _picture(self, path):
            key, _, name = path.removeprefix("/stream/picture/").partition("/")
            user = links.picture_user(key, name) if PICTURE.fullmatch(name) else ""
            if not user:
                return self._data(b"", "text/plain", 403)
            kind, _, wanted = name.partition("/")
            try:
                if kind in ("poster", "cover"):
                    return self._answer(actions.shared_file(wanted, user, kind, ""))
                data = (SITE / name).read_bytes()
            except (OSError, LookupError):
                return self._data(b"", "text/plain", 404)
            self._data(data, "image/" + name.rpartition(".")[2].replace("jpg", "jpeg"))

        def _stream(self, path):
            if path.startswith("/stream/picture/"):
                return self._picture(path)
            if path == "/stream/ready":
                return self._reply(204 if actions.has_room() else 503)
            m = re.fullmatch(r"/stream/([\w.-]+)/([0-9a-f]{16})/([\w.]+)", path)
            user, plugin = links.stream_user(m[1], m[2]) if m else ("", "")
            if m and not user:
                user = hosting.stream_user(m[1], m[2])
            if not user:
                return self._data(b"", "text/plain", 403)
            if not plugin and (m[3] in ("video.mp4", "song") or m[3].endswith(".srt")):
                what = {"video.mp4": "file", "song": "song"}.get(m[3]) or m[3][:-4]
                try:
                    return self._answer(actions.shared_file(m[2], user, what, self.headers.get("Range", "")))
                except LookupError:
                    return self._data(b"", "text/plain", 404)
            query = self._query()
            viewer = query.get("v", "")
            if not re.fullmatch(r"[\w-]{1,40}", viewer):
                viewer = secrets.token_hex(6)
            try:
                if plugin:
                    found = host.on(plugin).stream(m[2], m[3], viewer, user)
                else:
                    data, kind = actions.stream(
                        m[2], m[3], viewer, user, query.get("only", ""), query.get("parts", "")
                    )
            except Busy:
                return self._data(b"", "text/plain", 503)
            except Moved:
                return self._data(b"", "text/plain", 504)
            except LookupError:
                return self._data(b"", "text/plain", 404)
            except (OSError, RuntimeError) as error:
                log("Could not play an original", "error", error)
                return self._data(b"", "text/plain", 500)
            # not in the try, a player that is gone by now is no problem with the video
            if plugin:
                return self._answer(found)
            self._data(data, kind, 200 if data else 404)

        def _pass_on(self, found):
            # hands a file from another server to the visitor
            with found.response as response:
                if response.status not in (200, 206, 416):
                    return self._data(b"", "text/plain", 404)
                self.send_response(response.status)
                kind = found.kind
                # a type with +xml, like svg, could run scripts here
                sent = response.getheader("Content-Type", "").split(";")[0].strip().lower()
                if not kind.startswith("text/") and re.fullmatch(r"(video|audio|image)/[a-z0-9.-]+", sent):
                    kind = sent
                self.send_header("Content-Type", kind)
                self.send_header("X-Content-Type-Options", "nosniff")
                for name in ("Content-Length", "Content-Range", "Accept-Ranges"):
                    if response.getheader(name):
                        self.send_header(name, response.getheader(name))
                self.send_header("Cache-Control", found.cache)
                self.end_headers()
                self.close_connection = True
                if self.command == "HEAD":
                    return
                looked = time.time()
                try:
                    while chunk := response.read(65536):
                        self.wfile.write(chunk)
                        if found.allowed and time.time() - looked > 5:
                            looked = time.time()
                            found.allowed()
                except (OSError, http.client.HTTPException):
                    pass  # the viewer left or their server stopped
                except LookupError:
                    pass  # the owner took it away

        def _answer(self, found):
            # what a plugin gave back
            if isinstance(found, Pass):
                return self._pass_on(found)
            if isinstance(found, Redirect):
                return self._reply(302, location=urllib.parse.urljoin(self._base(), found.address))
            if not isinstance(found, Reply):
                return self._json(200, {} if found is None else found)
            headers = {"Content-Type": found.kind, "Cache-Control": "no-store", **found.headers}
            self.send_response(found.status)
            if found.status != 204:
                self.send_header("Content-Length", str(len(found.data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                for start in range(0, len(found.data), 65536):
                    self.wfile.write(found.data[start : start + 65536])

        def _visit(self, entry, path, query):
            # for apps that can't sign in, the plugin checks who it is
            if not host.on(entry.id):
                return self._data(b"", "text/plain", 404)
            request = Request("", path, query, base=self._base(), span=self.headers.get("Range", ""))
            try:
                found = host.on(entry.id).visit(request)
            except LookupError:
                return self._data(b"", "text/plain", 404)
            except Exception as error:
                log(f"The plugin {entry.id} had a problem", "warning", f"{type(error).__name__}: {error}")
                return self._data(b"", "text/plain", 500)
            self._answer(found)

        def _query(self):
            text = self.path.partition("?")[2]
            return {k: v[0] for k, v in urllib.parse.parse_qs(text).items()}

        def _file(self, data, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _json(self, code, data):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _web_action(self, body):
            user = sessions.user(self._token())
            if not user:
                return self._json(401, {"error": "Sign in again"})
            # csrf check
            own_page = self.headers.get("X-Media") == "1"
            if own_page and self.path == "/web/refresh":
                actions.rescan()
                return self._json(200, actions.status(user))
            if own_page and self.path == "/web/playing":
                try:
                    actions.playing(user, json.loads(body))
                except (ValueError, AttributeError):
                    return self._json(400, {"error": "Bad request"})
                return self._json(200, {})
            if not own_page or not actions.allowed(user):
                return self._json(403, {"error": "Your account cannot convert files"})
            try:
                ids = {i for i in json.loads(body)["ids"] if isinstance(i, str)}
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"error": "Bad request"})
            (actions.convert if self.path == "/web/convert" else actions.cancel)(user, ids)
            self._json(200, actions.status(user))

        def _new_password(self, body):
            user = sessions.user(self._token())
            if not user or self.headers.get("X-Media") != "1":
                return self._json(401, {"error": "Sign in again"})
            if not accounts.exists(user):
                return self._json(400, {"error": "The main account changes its password in the app"})
            key, now = f"password of {user}", time.time()
            count, until = fails.get(key, (0, 0))
            count = count if until > now else 0
            if count >= MAX_FAILS:
                return self._json(429, {"error": "Too many wrong attempts. Try again in 15 minutes."})
            try:
                data = json.loads(body)
                if not accounts.check(user, str(data["old"])):
                    fails[key] = (count + 1, now + BLOCK_SECONDS)
                    raise ValueError("Your current password is not right")
                accounts.set_password(user, str(data["new"]))
            except (KeyError, TypeError):
                return self._json(400, {"error": "Bad request"})
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            fails.pop(key, None)
            sessions.sign_out(user)
            hosting.upload_soon()
            log(f"{user} changed their password", "people")
            self._reply(204)

        def _ticket(self, body):
            # someone who signed in on the hosted website
            try:
                found = hosting.check_ticket(body.decode(), sessions.signed_out)
            except (ValueError, UnicodeError):
                found = None
            if self.headers.get("X-Media") != "1" or not found:
                return self._reply(401)
            user, seconds = found
            accounts.seen(user)
            log(f"{user} signed in", "people", f"From {self._client()}, through the hosted website")
            token = sessions.create(user, seconds)
            self._reply(204, cookie=f"{token}; Max-Age={int(seconds)}")

        def _admin_action(self, body):
            user = sessions.user(self._token())
            if not user:
                return self._json(401, {"error": "Sign in again"})
            if self.headers.get("X-Media") != "1" or not actions.is_admin(user):
                return self._json(403, {"error": "Only the main account can do this"})
            try:
                data = json.loads(body or b"{}")
                data.pop("from_hosting", None)
                self._json(200, actions.admin(self.path[len("/admin/api/") :], data))
            except Exception as error:
                self._json(400, {"error": str(error) or type(error).__name__})

        def _page(self, code=200, error="", user=""):
            self._reply(
                code,
                login_page(site=website(), action="/login", other="/signup", error=error, user=user),
            )

        def _signup_page(self, code=200, error="", user="", invite=""):
            about = {"site": website(), "action": "/signup", "other": "/login"}
            self._reply(code, signup_page(**about, error=error, user=user, code=invite))

        def _sign_up(self, form):
            user, invite = form.get("username", [""])[0].strip(), form.get("code", [""])[0].strip()[:60]
            password, client, now = form.get("password", [""])[0], self._client(), time.time()
            if not busy.acquire(timeout=15):
                return self._signup_page(503, "The server is busy. Try again in a moment.", user, invite)
            try:
                count, until = fails.get(client, (0, 0))
                count = count if until > now else 0
                if count >= MAX_FAILS:
                    return self._signup_page(
                        429, "Too many wrong attempts. Try again in 15 minutes.", user, invite
                    )
                # only someone with a code finds out which names are taken
                if not actions.invited(invite):
                    raise LookupError("This invite code is wrong or was already used.")
                actions.sign_up(invite, user, password)
            except LookupError as error:
                fails[client] = (count + 1, now + BLOCK_SECONDS)
                log("Someone typed a wrong invite code", "warning", f"From {client}")
                return self._signup_page(401, str(error), user, invite)
            except ValueError as error:
                return self._signup_page(400, f"{error}.", user, invite)
            finally:
                busy.release()
            accounts.seen(user)
            token = sessions.create(user, 30 * 86400)
            self._reply(303, location=self._front(), cookie=token + "; Max-Age=2592000")

        def _own(self, body=None):
            # where everyone was in what they watched
            user = sessions.user(self._token())
            if not user or body is not None and self.headers.get("X-Media") != "1":
                return self._json(401, {"error": "Sign in again"})
            try:
                found = actions.places(user, None if body is None else json.loads(body or b"{}"))
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except (TypeError, AttributeError, KeyError):
                return self._json(400, {"error": "Bad request"})
            return self._json(200, found)

        def _hosted_signup(self, body):
            try:
                done = hosting.take_signup(
                    body, self.headers.get("X-Time", ""), self.headers.get("X-Key", "")
                )
            except (ValueError, KeyError, TypeError, AttributeError):
                done = False
            self._reply(204 if done else 409)

        def _plugin(self, body=None, entry=None):
            # /web/plugin/<id>/..., what comes after it is up to the plugin. Or one of its own addresses
            user = sessions.user(self._token())
            path = self.path.partition("?")[0]
            if entry:
                name = entry.id
            else:
                name, _, path = path[len("/web/plugin/") :].partition("/")
            # a page that is being closed can only send the simplest kind of request
            simple = host.on(name) and path.rpartition("/")[2] in host.on(name).beacons
            if not user or body is not None and self.headers.get("X-Media") != "1" and not simple:
                return self._json(401, {"error": "Sign in again"})
            try:
                data = None if body is None else json.loads(body or b"{}")
                request = Request(user, urllib.parse.unquote(path), self._query(), data)
                request.base, request.span = self._base(), self.headers.get("Range", "")
                found = actions.plugin(name, request)
            except LookupError as error:
                return self._json(404, {"error": str(error)})
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except Offline as error:
                return self._json(500, {"error": str(error)})
            except Exception as error:
                log(f"The plugin {name} had a problem", "warning", f"{type(error).__name__}: {error}")
                return self._json(500, {"error": "That did not work. Try again."})
            self._answer(found)

        def do_GET(self):
            host.wait()
            path = self.path.split("?")[0]
            if path.startswith("/stream/"):
                return self._stream(path)
            entry = host.at(path, "outside") or host.at(path, "inside")
            if entry:
                return self._visit(entry, path, self._query())
            signed_in = sessions.valid(self._token())
            if path == "/auth/opened":
                uri = self.headers.get("X-Forwarded-Uri", "")
                old = host.ask("opens_old_files")
                outside = any(p.opens_files for p in host.running())
                if not (signed_in or old or outside and links.file_valid(uri)):
                    return self._reply(403)
                actions.opened(uri)
                return self._reply(204)
            if path == "/auth/check":
                uri = self.headers.get("X-Forwarded-Uri", "/")
                if uri.split("?")[0] in ("/", "/index.html") and self._front() != "/":
                    return self._reply(302, location=self._front())
                if not host.serves(uri):
                    return self._reply(404)
                if signed_in or links.valid(uri):
                    if uri.startswith("/original/"):
                        actions.opened(uri)
                    return self._reply(204)
                wanted = uri.split("?")[0]
                return (
                    self._reply(302, location="/login")
                    if wanted in ("/", "/index.html", "/admin")
                    else self._reply(401)
                )
            if path == "/admin":
                if not actions.is_admin(sessions.user(self._token())):
                    return self._reply(302, location="/")
                return self._reply(200, actions.admin_page())
            if path == "/web/link":
                url = urllib.parse.parse_qs(self.path.partition("?")[2]).get("url", [""])[0]
                if not signed_in or not url.startswith(("/original/", "/music/")):
                    return self._json(400 if signed_in else 401, {"error": "Could not make a link"})
                return self._json(200, {"url": links.create(url, sessions.user(self._token()))})
            if path.startswith("/web/plugin/"):
                return self._plugin()
            if path == "/web/places":
                return self._own()
            if host.at(path, "addresses"):
                return self._plugin(entry=host.at(path, "addresses"))
            if path == "/web/link/stream":
                if not signed_in:
                    return self._json(401, {"error": "Sign in again"})
                wanted, user = self._query().get("id", ""), sessions.user(self._token())
                # for a plugin, so the link stops when that is turned off
                use = self._query().get("for", "")
                if use in host.entries and not host.on(use):
                    return self._json(404, {"error": "These links are turned off"})
                try:
                    url = actions.make_link(wanted, user, use if use in host.entries else "stream")
                except LookupError as error:
                    return self._json(404, {"error": str(error)})
                return self._json(200, {"url": url})
            if path == "/web/about":
                if not signed_in:
                    return self._json(401, {"error": "Sign in again"})
                try:
                    return self._json(200, actions.about(self._query().get("key", "")))
                except LookupError as error:
                    return self._json(404, {"error": str(error)})
            if path == "/web/picture":
                wanted = self._query().get("of", "")
                if not signed_in or not PICTURE.fullmatch(wanted):
                    return self._json(400 if signed_in else 401, {"error": "Could not make a link"})
                # nobody else can open an address of this PC
                base = website() if config["tunnel_mode"] != "off" else ""
                url = base and base + links.picture(wanted, sessions.user(self._token()))
                return self._json(200, {"url": url})
            if path == "/web/stream":
                if not signed_in:
                    return self._json(401, {"error": "Sign in again"})
                wanted, user = self._query().get("id", ""), sessions.user(self._token())
                try:
                    details = actions.stream_details(wanted, user)
                except (OSError, LookupError, RuntimeError, ValueError):
                    return self._json(404, {"error": "This file could not be opened"})
                return self._json(200, {**details, "url": links.stream(wanted, user)})
            if path == "/web/status":
                user = sessions.user(self._token())
                return (
                    self._json(200, actions.status(user))
                    if user
                    else self._json(401, {"error": "Sign in again"})
                )
            if path in PUBLIC_FILES:
                return self._file(public_file(path[1:]), PUBLIC_FILES[path])
            if path == "/signup":
                if signed_in:
                    return self._reply(302, location=self._front())
                if not host.on("invites"):
                    return self._reply(302, location="/login")
                code = self._query().get("code", "")
                return self._signup_page(invite=code if re.fullmatch(r"[\w-]{1,20}", code) else "")
            if path == "/login":
                return self._reply(302, location=self._front()) if signed_in else self._page()
            self._reply(404)

        do_HEAD = do_GET

        def do_POST(self):
            length = self.headers.get("Content-Length", "0")
            limit = 1_000_000 if self.path.startswith("/admin/") and sessions.valid(self._token()) else 65536
            if not length.isdigit() or int(length) > limit:
                return self._reply(413)
            body = self.rfile.read(int(length))
            host.wait()
            if self.path.startswith("/admin/api/"):
                return self._admin_action(body)
            path = self.path.split("?")[0]
            if path.startswith("/web/plugin/") or host.at(path, "addresses"):
                return self._plugin(body, host.at(path, "addresses"))
            if self.path == "/web/places":
                return self._own(body)
            if self.path == "/web/password":
                return self._new_password(body)
            if self.path == "/login/signup":
                return self._hosted_signup(body)
            if self.path in ("/web/convert", "/web/cancel", "/web/refresh", "/web/playing"):
                return self._web_action(body)
            form = urllib.parse.parse_qs(body.decode("utf-8", "replace"))
            if self.path.startswith("/stream/"):
                return self._stream(self.path.split("?")[0])
            if host.at(path, "outside"):
                sent = {k: v[0] for k, v in form.items()}
                return self._visit(host.at(path, "outside"), path, {**self._query(), **sent})
            if self.path == "/logout":
                sessions.remove(self._token())
                return self._reply(303, location="/login", cookie="; Max-Age=0")
            if self.path == "/login/ticket":
                return self._ticket(body)
            if self.path == "/signup" and host.on("invites"):
                return self._sign_up(form)
            if self.path != "/login":
                return self._reply(404)
            user, password = form.get("username", [""])[0].strip(), form.get("password", [""])[0]
            client, now = self._client(), time.time()
            if not busy.acquire(timeout=15):
                return self._page(503, "The server is busy. Try again in a moment.", user)
            started = time.monotonic()
            try:
                for key in [k for k, v in fails.items() if v[1] < now]:
                    del fails[key]
                count = fails.get(client, (0, 0))[0]
                if count >= MAX_FAILS:
                    return self._page(429, "Too many wrong attempts. Try again in 15 minutes.", user)
                wrong = not password_ok(user, password)
                if wrong:
                    fails[client] = (count + 1, now + BLOCK_SECONDS)
                    log("Someone typed a wrong username or password", "warning", f"From {client}")
                else:
                    fails.pop(client, None)
            except (OSError, RuntimeError, http.client.HTTPException) as error:
                log("Could not check a sign-in", "error", error)
                return self._page(503, "Sign-in is not available right now. Check the app's log.", user)
            finally:
                busy.release()
            if wrong:
                # always as long, or the time would tell which names exist
                time.sleep(max(0, started + WRONG_SECONDS - time.monotonic()))
                return self._page(401, "Wrong username or password.", user)
            accounts.seen(user)
            log(f"{user} signed in", "people", f"From {client}")
            remember = "remember" in form
            token = sessions.create(user, 30 * 86400 if remember else 12 * 3600)
            self._reply(303, location=self._front(), cookie=token + ("; Max-Age=2592000" if remember else ""))

    return Handler
