import ftplib
import hashlib
import hmac
import http.client
import io
import json
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from video import media
from core.pluginhost import host as plugins
from core.settings import APP_DIR, DATA, PUBLIC_FILES, RESOURCES, config, log
from core.templates import control_page, login_page, signup_page, web_manifest, web_page

ZIP = APP_DIR / "Website for Hosting.zip"
# tells our own upload apart from another website
MARK, OLD_MARKS = "awoovie.json", {"pawcorn.json", "media-server.json"}
HTACCESS = """DirectoryIndex index.php
Options -Indexes
RewriteEngine On
RewriteCond %{HTTPS} off
RewriteCond %{HTTP:X-Forwarded-Proto} !https
RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [L,R=301]
RewriteRule ^(iptv|movie|series)/([\\w.-]+)/(\\w+)/([\\w.-]+)$ api/iptv.php?kind=$1&username=$2&password=$3&file=$4 [L,QSA]
RewriteRule ^(get|player_api|xmltv)\\.php$ api/iptv.php?kind=$1 [L,QSA]
RewriteRule ^play/([\\w.-]+)/(\\w+\\.(?:mp4|m3u8|srt|mp3))$ api/play.php?key=$1&file=$2 [L,QSA]
"""
PRIVATE = """<IfModule mod_authz_core.c>
  Require all denied
</IfModule>
<IfModule !mod_authz_core.c>
  Deny from all
</IfModule>
"""
NOTHING_HERE = "<?php http_response_code(404); exit(); ?>\n"
saved = media.read_json(DATA / "hosting.json", {})
accounts = shared = dict  # web.py gives the real ones
local = invites = list
library_changed = threading.Event()
take_over = make_change = print
control = dict  # what the hosted admin page shows while this pc is off
state = {"text": "", "busy": False, "error": False, "done": False}
online = {"on": None, "text": ""}  # whether the hosted website opens
look = threading.Event()
lock, change_lock = threading.Lock(), threading.Lock()


def missing(settings):
    # what still has to be filled in before the hosted website can be used
    if not settings["hosted_url"]:
        return "Add its address in Settings."
    if settings["tunnel_mode"] != "named" or not settings["public_url"]:
        return "This PC needs a tunnel with your own domain first."
    return ""


def hosted():
    return config["website_mode"] in ("hosted", "both") and not missing(config)


def status():
    # for the app, None when only this pc is used
    if config["website_mode"] == "local":
        return None
    wanted = missing(config)
    if not wanted and not online["on"] and not saved.get("files") and not config["ftp_host"]:
        wanted = "Add the FTP details in Settings, or upload the zip."
    if wanted:
        return {"state": "Not Connected", "text": wanted}
    names = {None: "Checking…", True: "Online", False: "Offline"}
    return {"state": names[online["on"]], "text": online["text"]}


def same_domain(one, two):
    # the sign-in cookie only works when both addresses belong to one domain
    def domain(address):
        parts = (urllib.parse.urlsplit(address).hostname or "").lower().split(".")
        short = len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "ac")
        return parts[-3 if short else -2 :]

    return len(domain(one)) > 1 and domain(one) == domain(two)


def check(settings):
    if settings["website_mode"] not in ("hosted", "both"):
        return
    if settings["website_mode"] == "both" and missing(settings):
        return  # this pc works on its own until the rest is filled in
    site, home = settings["hosted_url"], settings["public_url"]
    if settings["tunnel_mode"] != "named" or not home:
        raise ValueError("Your own web hosting needs a tunnel with your own domain, for the videos")
    if not site.startswith("https://") or urllib.parse.urlsplit(site).path.strip("/"):
        raise ValueError("The hosted website address must look like https://watch.example.com")
    if site.rstrip("/").lower() == home.rstrip("/").lower():
        raise ValueError("The hosted website needs another address than the media server")
    if not same_domain(site, home):
        raise ValueError(
            "Both addresses must use the same domain, for example watch.example.com and media.example.com"
        )


def short_mark(account):
    # changes with the password, so everything made with the old one stops
    return hashlib.sha256(account["mark"].encode()).hexdigest()[:16]


def sign(text):
    return hmac.new(secret().encode(), text.encode(), hashlib.sha256).hexdigest()


def tag(user):
    # stands for a user in links, which get posted in public places
    return sign(f"who.{user}")[:10]


def accounts_php():
    # the page needs the password hashes to sign people in while this pc is off
    everyone = {}
    for user, account in accounts().items():
        everyone[user] = {**account, "mark": short_mark(account)}
    return php_data(
        {
            "name": config["site_name"],
            "home": config["public_url"].rstrip("/"),
            "address": config["hosted_url"].rstrip("/"),
            "secret": secret(),
            "accounts": everyone,
            **{name: bool(plugins.on(name)) for name in ("external", "iptv")},
            "jellyfin": bool(plugins.on("other-servers")),
            # which kinds of servers can be added there
            "jellyfin_add": bool(plugins.value("other-servers", "jellyfin", True)),
            "silo_add": bool(plugins.value("other-servers", "silo", False)),
            "signup": bool(plugins.on("invites")),
            "admin": config["username"].lower(),
            "applied": saved.get("applied", []),
            "invites": invites(),
        }
    )


def languages_for(anime=False, korean=False):
    return {"audio": "", "subtitles": ""}  # library.py gives the real one


def php_data(data):
    # as php, so opening the file in a browser shows nothing
    text = json.dumps(data)
    return "<?php\nreturn json_decode('" + text.replace("\\", "\\\\").replace("'", "\\'") + "', true);\n"


unread = set()  # files of jellyfins that were not read yet since the app started
listed = {}  # the videos of each server that files() put in there


def files():
    home, site = config["public_url"].rstrip("/") + "/", config["hosted_url"].rstrip("/")
    sign_in = {"site": site, "error": "@error@", "user": "@user@"}
    texts = {
        "private/.htaccess": PRIVATE,
        "lib/.htaccess": PRIVATE,
        "private/accounts.php": accounts_php(),
        "private/page.html": web_page(home=home, tabs="@tabs@", admin="@admin@"),
        "private/admin.html": control_page(remote=True, home=home),
        "private/login.html": login_page(**sign_in, action="login.php", other="signup.php"),
        "private/signup.html": signup_page(**sign_in, action="signup.php", other="login.php", code="@code@"),
        ".htaccess": HTACCESS,
    }
    servers = shared()
    unread.clear()
    listed.clear()
    for key, server in servers.items():
        items, songs = server.pop("items"), server.pop("songs")
        titles, big = server.pop("titles", None), server.get("big")
        lists = f"private/jellyfin-{key}.php", f"private/jellyfin-{key}-songs.php"
        if big and titles is None:
            unread.add(f"private/jellyfin-{key}-titles.php")
        elif big:
            # the hosted website hands this on as it is, and nobody can open it by its address
            texts[f"private/jellyfin-{key}-titles.php"] = NOTHING_HERE + titles.decode()
        if not server.pop("read"):
            unread.update(lists)
            server["music"] = lists[1] in saved.get("files", {})
            listed[key] = saved.get("videos", {}).get(key, [])  # its old list stays there
            continue
        server["music"] = bool(songs)
        if songs:
            texts[lists[1]] = php_data(songs)
        if server["direct"] != "off":
            texts[lists[0]] = php_data(items)
            listed[key] = sorted(items)
    texts["private/jellyfin.php"] = php_data(servers)
    texts["private/local.php"] = php_data({"home": home.rstrip("/"), "items": local()})
    texts["private/control.php"] = php_data(control())
    languages = {
        "other": languages_for(),
        "anime": languages_for(anime=True),
        "korean": languages_for(korean=True),
    }
    names = {"langs": media.LANGS, "codecs": media.CODEC_NAMES, "languages": languages}
    texts["private/names.php"] = php_data(names)
    found = {name: text.encode() for name, text in texts.items()}
    pages = RESOURCES / "hosting"
    for file in sorted(pages.rglob("*.php")):
        found[file.relative_to(pages).as_posix()] = file.read_bytes()
    for name in PUBLIC_FILES:
        name = name[1:]
        found[name] = (
            web_manifest() if name.endswith(".webmanifest") else (RESOURCES / "public" / name).read_bytes()
        )
    return found


def secret():
    if "secret" not in saved:
        saved["secret"] = secrets.token_hex(32)
        media.write_json(DATA / "hosting.json", saved)
    return saved["secret"]


used = {}


def check_ticket(ticket, signed_out):
    # returns who it is for and until when they stay signed in
    signature, _, text = ticket.partition(".")
    if not hosted() or not hmac.compare_digest(sign(f"ticket.{text}").encode(), signature.encode()):
        return None
    made, number, started, until, mark, user = text.split(".", 5)
    account, now = accounts().get(user), time.time()
    for old in [k for k, t in used.items() if t < now - 700]:
        used.pop(old, None)
    if not account or abs(now - int(made)) > 300 or number in used or int(until) < now:
        return None
    if short_mark(account) != mark or int(started) + 10 < signed_out(user):
        return None
    if used.setdefault(number, now) != now:
        return None  # the same one twice at the same moment
    return user, int(until) - now


def marks(found):
    target = json.dumps([config[k] for k in ("ftp_host", "ftp_user", "ftp_folder")])
    found = {name: hashlib.sha256(target.encode() + data).hexdigest() for name, data in found.items()}
    # what is on the hosting stays there until the app knows better
    before = saved.get("files", {})
    return {**{name: before[name] for name in unread if name in before}, **found}


def play_link(server, code, user, kind):
    # a link the hosted website answers by itself, empty until it has been told about the file
    account = accounts().get(user)
    if not hosted() or not account or f"private/jellyfin-{server}.php" not in saved.get("files", {}):
        return ""
    if code not in saved.get("videos", {}).get(server, []):
        # one from a big library that was opened just now. This pc plays it until the website knows it too
        upload_soon()
        return ""
    until = int(time.time()) + 7 * 86400
    signature = sign(f"play.{until}.{server}.{code}.{short_mark(account)}.{user}")[:32]
    site = config["hosted_url"].rstrip("/")
    return f"{site}/play/{until}.{signature}.{server}.{code}.{tag(user)}/video.{kind}"


def stream_user(key, code):
    # who made a link on the hosted website, it sends viewers here when this pc should convert
    m = re.fullmatch(r"(\d{1,12})\.([0-9a-f]{64})\.([\w.-]+)", key)
    if not m or not hosted() or int(m[1]) < time.time():
        return ""
    everyone = accounts()
    user = next((u for u in everyone if tag(u) == m[3]), m[3])
    if user not in everyone:
        return ""
    wanted = sign(f"stream.{m[1]}.{code}.{short_mark(everyone[user])}.{user}")
    return user if hmac.compare_digest(wanted, m[2]) else ""


def save_zip():
    if not hosted():
        raise ValueError(missing(config) or "Turn on your own web hosting and save the settings first")
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files().items():
            z.writestr(name, data)
    return str(ZIP)


class Ftp(ftplib.FTP_TLS):
    # many servers want the file connection to continue the first one's encryption
    def ntransfercmd(self, cmd, rest=None):
        connection, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            connection = self.context.wrap_socket(
                connection, server_hostname=self.host, session=self.sock.session
            )
        return connection, size


def send(found, gone):
    with Ftp(context=ssl.create_default_context(), timeout=30) as ftp:
        host, _, port = config["ftp_host"].partition(":")
        ftp.connect(host, int(port or 21))
        ftp.login(config["ftp_user"], config["ftp_password"])
        ftp.prot_p()
        if config["ftp_folder"]:
            ftp.cwd(config["ftp_folder"])
        try:
            there = {name.rpartition("/")[2] for name in ftp.nlst()}
        except ftplib.error_perm:  # some servers say this for an empty folder
            there = set()
        if there & {"index.html", "index.php", "index.htm"} and not there & {MARK, *OLD_MARKS}:
            raise ValueError("That folder already has another website in it. Choose an empty folder.")
        ftp.storbinary(f"STOR {MARK}", io.BytesIO(b"{}"))
        for folder in sorted({name.partition("/")[0] for name in found if "/" in name} - there):
            ftp.mkd(folder)
        for name, data in found.items():
            # visitors never get a half sent page
            ftp.storbinary(f"STOR {name}.new", io.BytesIO(data))
            ftp.rename(f"{name}.new", name)
        for name in gone:
            try:
                ftp.delete(name)
            except ftplib.error_perm:
                pass  # already gone


def upload(force=False):
    if not hosted() or not all(config[k] for k in ("ftp_host", "ftp_user", "ftp_password")):
        if force:
            raise ValueError("Fill in the hosted address and the FTP details, and save the settings first")
        return
    with lock:
        found = files()
        videos = dict(listed)
        now, before = marks(found), {} if force else saved.get("files", {})
        changed = {name: data for name, data in found.items() if before.get(name) != now[name]}
        # new titles are routine, those uploads only show in the detailed log
        routine = not force and all(name.startswith("private/") for name in changed)
        gone = [name for name in saved.get("files", {}) if name not in now]
        if not changed and not gone:
            if saved.get("videos") != videos:  # the first time after an update
                saved["videos"] = videos
                media.write_json(DATA / "hosting.json", saved)
            return
        state.update(text="Uploading the website…", busy=True, error=False, done=False)
        try:
            send(changed, gone)
            saved["files"], saved["videos"] = now, videos
            media.write_json(DATA / "hosting.json", saved)
            state.update(text="The hosted website is up to date.", busy=False, done=True)
            look.set()
            detail = (
                "Changed: " + ", ".join(sorted(changed)[:20]) + (f". Removed: {len(gone)}" if gone else "")
            )
            log("Uploaded the website to the web hosting", "done", detail, simple=not routine)
        except Exception as error:
            text = str(error)
            if isinstance(error, ssl.SSLError):
                text = (
                    "The certificate does not match. Use the server name shown in cPanel as the FTP server."
                )
            elif isinstance(error, ftplib.error_perm) and text.startswith("530"):
                text = "Wrong FTP username or password"
            state.update(text=f"Upload failed: {text.rstrip('.')}.", busy=False, error=True)
            log(state["text"], "error", type(error).__name__)


def check_online():
    # opens the hosted website like a visitor would
    try:
        with urllib.request.urlopen(config["hosted_url"].rstrip("/") + "/login.php", timeout=15) as page:
            ours = b'action="login.php"' in page.read(200_000)
        online.update(on=ours, text="" if ours else "The address opens another page.")
    except urllib.error.HTTPError as error:
        text = "Not uploaded yet." if error.code == 404 else f"The hosting answers with error {error.code}."
        online.update(on=False, text=text)
    except ssl.SSLError:
        online.update(on=False, text="The address has no valid certificate yet.")
    except (OSError, ValueError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        text = "The address does not answer."
        if isinstance(reason, ssl.SSLError):
            text = "The address has no valid certificate yet."
        elif isinstance(reason, socket.gaierror):
            text = "The address was not found. Check its DNS record."
        online.update(on=False, text=text)


def list_uploaded():
    # the hosting has the same list of jellyfins as this pc
    def lists(found):
        return {name: mark for name, mark in found.items() if name.startswith("private/jellyfin")}

    with lock:
        return lists(marks(files())) == lists(saved.get("files", {}))


def apply_changes(changes):
    # from the hosted admin page, the next upload tells it which ones are done
    with change_lock:
        applied = saved.get("applied", [])
        fresh = [c for c in changes if c["id"] not in applied]
        for change in fresh:
            make_change(change["do"], change["data"])
            saved["applied"] = [*saved.get("applied", []), change["id"]][-600:]
            media.write_json(DATA / "hosting.json", saved)
    if fresh:
        log(f"Made {len(fresh)} change(s) from the hosted website", "people")
        upload_soon()


def take_signup(body, sent, key):
    # someone made an account on the hosted website, which tells us right away
    wanted = hmac.new(secret().encode(), f"signup.{sent}.".encode() + body, hashlib.sha256).hexdigest()
    if not hosted() or not hmac.compare_digest(wanted.encode(), key.encode()):
        return False
    if abs(time.time() - int(sent)) > 300:
        return False
    change = json.loads(body)
    if change["do"] != "account_add" or not change["data"].get("invite"):
        return False
    apply_changes([change])
    account = accounts().get(change["data"]["name"].lower())
    return bool(account) and account.get("salt") == change["data"]["salt"]


def collect_added():
    # what people did on the hosted website while this pc was off
    taken = saved.setdefault("taken", [])
    done = taken[:] if taken and list_uploaded() else []
    body, now = json.dumps(done).encode(), str(int(time.time()))
    key = hmac.new(secret().encode(), f"pending.{now}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {"X-Time": now, "X-Key": key, "Content-Type": "application/json"}
    request = urllib.request.Request(config["hosted_url"].rstrip("/") + "/api/pending.php", body, headers)
    with urllib.request.urlopen(request, timeout=15) as response:
        waiting = json.loads(response.read(5_000_000))
    if isinstance(waiting, list):
        return  # an older version is still there, the new one is on its way
    apply_changes(waiting["changes"])
    fresh = [s for s in waiting["jellyfins"] if s["change"] not in taken]
    for server in fresh:
        take_over(server)
    keep = [i for i in taken if i not in done] + [s["change"] for s in fresh]
    if keep != taken:
        saved["taken"] = keep
        media.write_json(DATA / "hosting.json", saved)


def watch_online():
    before = None
    while True:
        if hosted():
            check_online()
            if before is not None and online["on"] != before:
                back = online["on"]
                log(
                    "The online web server is back" if back else "The online web server is offline",
                    "done" if back else "warning",
                    online["text"],
                )
            before = online["on"]
            if online["on"]:
                try:
                    collect_added()
                except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
                    log("Could not collect new Jellyfins from the hosting", "warning", error, simple=False)
        else:
            before = None
            online.update(on=None, text="")
        look.wait(60)
        look.clear()


def upload_soon(force=False):
    threading.Thread(target=upload, args=(force,), daemon=True).start()


def keep_current():
    # also tries again if the hosting did not answer earlier
    while True:
        upload()
        if library_changed.wait(1800):
            time.sleep(300)  # several files often change together
            library_changed.clear()
