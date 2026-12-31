import base64
import html
import importlib.util
import json
import os
import posixpath
import re
import shutil
import sys
import threading
import time
import urllib.parse
import zlib
from pathlib import Path

from core.settings import APP_DIR, DATA, RENAMED, SRC, VERSION, config, log, save_config

# the ones that come with the app, and where added and updated ones go. See docs/plugins.md
BUNDLED, ADDED = SRC / "plugins", APP_DIR / "plugins"
# the pre-release plugins as they are in the repository, for who works on them or on a plugin of their own
LOCAL = APP_DIR / "pre-release-plugins"
MANIFEST = "plugin.json"
EARLY_BRANCH = "pre-release"  # where versions that are not stable yet come from
ICONS = {"icon.svg": "image/svg+xml", "icon.png": "image/png", "icon.webp": "image/webp"}
# kind of setting: what it is when nobody has chosen anything
KINDS = {"text": "", "password": "", "folder": "", "number": 0, "check": False, "choice": ""}
# what a script of a plugin gets, scope.js makes them
SCOPE = "pluginId, pluginIcon, $, store, keepChoice"
GITHUB = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([\w.-]+)(/[\w./-]+?)?)?/?"
)


class Offline(Exception):
    # something a plugin needs is not answering, the text is shown to the visitor
    pass


class Busy(Exception):
    # as many videos are converted at the same time as the owner allows
    pass


class Moved(Exception):
    # the viewer skipped somewhere else before this piece was ready
    pass


class Reply:
    # what web() returns when it is not something for json
    def __init__(self, data=b"", kind="text/plain; charset=utf-8", headers=None, status=200):
        self.data, self.kind, self.headers, self.status = data, kind, headers or {}, status


class Redirect:
    # sends the visitor to another address
    def __init__(self, address):
        self.address = address


class Pass:
    # hands on the answer of another server while it comes in. allowed() is called now and then, it raises
    # LookupError when the visitor may not have it anymore
    def __init__(self, response, kind="text/plain; charset=utf-8", cache="no-store", allowed=None):
        self.response, self.kind, self.cache, self.allowed = response, kind, cache, allowed


# who the request is from that this thread answers
asking = threading.local()


class Request:
    # path is what comes after /web/plugin/<id>/, body is None unless the page has sent something
    def __init__(self, user, path, query, body=None, admin=False, base="", span=""):
        self.user, self.path, self.query, self.body, self.admin = user, path, query, body, admin
        # the address of the website as the visitor uses it, and which part of a file they want
        self.base, self.span = base, span


class Plugin:
    # what every plugin can do, plugin.py makes a class from this one
    paths = ()  # addresses on the website that only work while it is on
    beacons = ()  # what a page may still send to web() while it is being closed, others can fake these
    opens_files = False  # whether links to converted files have to work without signing in
    # only for plugins that come with the app. An address that ends with / is for everything below it
    addresses = ()  # more of them that end up in web(), request.path is the whole address then
    outside = ()  # addresses that visit() answers, anyone can open these
    inside = ()  # the same, but only for programs on this pc

    def __init__(self, host, about, folder):
        self.host, self.about, self.folder = host, about, folder
        self.id, self.name = about["id"], about["name"]
        self.wake, self._stopped = threading.Event(), threading.Event()
        self.setup()

    def setup(self):
        pass

    # ---- things to use

    def setting(self, key):
        return self.host.setting(self.id, key)

    @property
    def data(self):
        # a folder for its own files, updates leave it alone
        folder = DATA / "plugins" / self.id
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def log(self, text, kind="server", detail="", simple=True):
        log(text, kind, detail, simple)

    def loop(self, run, seconds, problem):
        # does something now, every so many seconds and whenever wake is set, until the plugin is turned off
        stopped = self._stopped

        def work():
            while not stopped.is_set():
                try:
                    run()
                except Exception as error:
                    self.log(problem, "warning", error)
                self.wake.wait(seconds)
                self.wake.clear()

        threading.Thread(target=work, daemon=True).start()

    # ---- things to fill in

    def start(self):
        pass

    def stop(self):
        pass

    def check_settings(self, new):
        # raise ValueError with a text for the owner when something is not right
        pass

    def settings_changed(self):
        self.wake.set()

    def rescan(self):
        # someone pressed refresh on the website
        self.wake.set()

    def tab(self, user):
        # whether this person sees its tab
        return True

    def status(self, user):
        # for the page of this person, every few seconds. It ends up in status() of page.js
        return None

    def badge(self):
        # how many things are waiting for the owner, shown in the app
        return 0

    def routes(self):
        # folders the web server sends files from: [{"at": "music", "folder": ..., "types": (".mp3",)}]
        return []

    def playing(self, wanted, user):
        # what the log says about something that is open on a page: ("reading", "Dracula")
        return None

    def web(self, request):
        # answers ask('web/plugin/<id>/...') of page.js, only for people who are signed in
        raise LookupError("Not found")

    def visit(self, request):
        # answers the addresses in outside and inside. Nobody is signed in, so check who it is
        raise LookupError("Not found")

    def stream(self, wanted, name, viewer, user):
        # answers links made with own_link(), returns a Reply. viewer is another one for every player
        raise LookupError("Not found")

    def opens_old_files(self):
        # whether links to converted files work without a key, as in old versions
        return False

    # ---- things to fill in for plugins that bring videos or music of their own

    def video(self, wanted, user):
        # a Video or song this person may see, or None. See SharedFile in the Jellyfin plugin
        return None

    def shelves(self, user):
        # videos for the lists of TV apps: [({"id", "name", "convert"}, items)]
        return []

    def has_music(self, user):
        return False

    def has_books(self, user):
        return False

    def shared_book(self, wanted, user):
        # a copy on this pc of a book in someone's server, as (path, its stamp), or None
        return None

    # ---- for plugins that convert videos while they play

    def transcoder(self):
        # What converts originals for the website, VRChat, TV apps and everything else, None when it does not.
        # The app uses the first plugin that has one. A path can also be an address that starts with http://,
        # choice has the languages someone picked for audio and subtitles, viewer is another one for each player.
        #   details(path)                       {"duration", "seconds" of one piece, "audio": whether it has any}
        #   piece(path, kind, viewer, number, choice)
        #                                       one piece as bytes, empty after the end. kind is m4s or ts, and
        #                                       number None is the start of an m4s. May raise Busy or Moved
        #   playlist(path, viewer)              the text of an m3u8 with pieces called <number>.ts?v=<viewer>
        #   playlist_of(files, viewer, choice)  the same for more videos, from (path, what their names start with)
        #   languages(path)                     {"audio": ["ja"], "subtitles": ["en"]}
        #   prepare(path, kind, choice)         it is going to be played soon
        #   stay(viewer), stop(path, viewer)    someone paused, or left
        #   has_room(path)                      whether it can take one more video
        #   playing(path), busy()               whether it converts this one, or anything
        return None

    # ---- for a plugin that brings videos from another server, address is the source of its video()

    def look_of(self, address):
        # {"audio": "ko", "subtitles": "en"}, the languages it plays in. The subtitles are for in the picture
        return None

    def link_subtitles(self, address):
        # files on this pc with subtitles for it, as [(path, language)]
        return []

    # ---- things to fill in for plugins that sort the library

    def shows_item(self, item):
        # whether this one belongs on the website because of this plugin
        return False

    def mark(self, found):
        # may change something in the items before they are shown, from [(item, path)]
        pass

    def learn(self, items):
        # look something up about them, True when the library has to be read again
        return False

    def app(self, do, data):
        # answers askPlugin(do, data) of app.js, in the app and for the admin
        raise ValueError("Unknown action")

    def account_removed(self, user):
        pass

    def account_renamed(self, old, new):
        pass


def numbers(version):
    return [int(n) for n in re.findall(r"\d+", version)]


def version_order(version):
    # 1.0.0-pre_release, then 1.0.0-pre_release.2, then 1.0.0 itself
    main, _, pre = version.partition("-")
    return numbers(main), not pre, numbers(pre)


def fits(about):
    # whether this app is new enough for it. 1.3.0 is also fine with the pre-releases of 1.3.0.
    main, _, pre = about["app"].partition("-")
    if pre:
        return version_order(VERSION) >= version_order(about["app"])
    return numbers(VERSION) >= numbers(main)


def github(link):
    # owner, repo, branch and folder, None when it is not a link to github
    m = GITHUB.fullmatch(link.strip())
    if not m or ".." in link:
        return None
    return m[1], m[2], m[3] or "HEAD", (m[4] or "").strip("/")


def is_ours(about):
    # whether it says it is from Awoovie, in the folder for development there can be plugins from anyone
    place = github(about["github"])
    return bool(place) and (place[0].lower(), place[1].lower()) == ("maybejari", "awoovie")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def full_id(about):
    # two people can choose the same id, so whose it is goes into it as well. The ones of the app have no "--".
    if about["github"]:
        return f"{about['id']}--{slug(github(about['github'])[0])}"
    author = about["author"].strip().lower()
    short = slug(author)
    if short != author.replace(" ", "-"):
        # names with other letters would all end up the same
        short = f"{short}-{zlib.crc32(author.encode()):08x}".strip("-")
    return f"{about['id']}--by-{short}"


def check_manifest(about):
    if not isinstance(about, dict):
        raise ValueError(f"{MANIFEST} is not right")
    text = {k: about.get(k, "") for k in ("id", "name", "version", "github", "author", "description", "app")}
    wrong = next((k for k, v in text.items() if not isinstance(v, str)), None)
    if wrong:
        raise ValueError(f"{wrong} in {MANIFEST} must be text")
    if not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", text["id"]) or len(text["id"]) > 30:
        raise ValueError(f"id in {MANIFEST} may only have small letters, numbers and single dashes")
    if not text["name"].strip():
        raise ValueError(f"{MANIFEST} has no name")
    if not re.fullmatch(r"\d+(\.\d+){0,3}(-pre_release(\.\d+)?)?", text["version"]):
        raise ValueError(f"version in {MANIFEST} must look like 1.0.0 or 1.0.0-pre_release")
    if text["github"] and not github(text["github"]):
        raise ValueError(f"github in {MANIFEST} is not a link to GitHub")
    if not text["github"] and not text["author"].strip():
        raise ValueError(f"{MANIFEST} needs an author or a GitHub link, to tell it apart from other plugins")
    tab, fields = about.get("tab"), about.get("settings", [])
    if tab is not None and not isinstance(tab, dict):
        raise ValueError(f"tab in {MANIFEST} is not right")
    if not isinstance(fields, list):
        raise ValueError(f"settings in {MANIFEST} must be a list")
    needs = about.get("needs", [])
    if not isinstance(needs, list) or not all(re.fullmatch(r"[a-z][a-z0-9-]*", str(n)) for n in needs):
        raise ValueError(f"needs in {MANIFEST} must be a list with the ids of other plugins")
    settings = []
    for field in fields:
        key, kind = (field.get("key"), field.get("type", "text")) if isinstance(field, dict) else (None, "")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", str(key)) or kind not in KINDS:
            raise ValueError(f"A setting in {MANIFEST} has no right key or type")
        choices = field.get("choices", {})
        if kind == "choice" and not (isinstance(choices, dict) and choices):
            raise ValueError(f"The setting {key} in {MANIFEST} has no choices")
        start = field.get("default", next(iter(choices)) if kind == "choice" else KINDS[kind])
        settings.append(
            {
                "key": key,
                "type": kind,
                "label": str(field.get("label", key)),
                "default": to_kind(kind, start),
                **({"choices": {str(k): str(v) for k, v in choices.items()}} if kind == "choice" else {}),
            }
        )
    if tab is not None:
        order = tab.get("order", 100)
        tab = {
            "name": str(tab.get("name", text["name"])),
            "place": "main" if tab.get("place") == "main" else "more",
            "order": order if isinstance(order, (int, float)) else 100,
        }
    text["name"] = text["name"].strip()[:40]
    return {**text, "tab": tab, "settings": settings, "needs": list(dict.fromkeys(needs))}


def to_kind(kind, value):
    if kind == "check":
        return bool(value)
    if kind == "number":
        return int(value or 0)
    return str(value).strip()


def read_manifest(folder):
    try:
        return check_manifest(json.loads((folder / MANIFEST).read_text("utf-8-sig")))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError(f"{MANIFEST} could not be read") from None


def is_link(folder):
    # someone who makes a plugin may have linked their own folder here, that one is not ours to delete
    return os.path.normcase(folder.resolve()) != os.path.normcase(folder.parent.resolve() / folder.name)


def move(folder, target):
    # Windows can refuse this for a moment, for example while a virus scanner looks at the new files
    for _ in range(50):
        try:
            return folder.replace(target)
        except PermissionError:
            time.sleep(0.1)
    folder.replace(target)


def discard(folder):
    # moved away first, what is left when a file is in use would look like someone's own plugin
    if folder.parent != ADDED or not folder.exists() or is_link(folder):
        return
    gone = ADDED / ".old"
    shutil.rmtree(gone, ignore_errors=True)
    try:
        move(folder, gone)
    except OSError as error:
        log(f"Could not delete {folder.name}", "warning", error)
        gone = folder
    shutil.rmtree(gone, ignore_errors=True)


class Entry:
    # a plugin that was found, also when it is off or does not work
    def __init__(self, about, folder, bundled):
        # own_id is what its manifest says, id is what everything here uses
        self.own_id, self.folder, self.bundled = about["id"], folder, bundled
        self.about = about if bundled else {**about, "id": full_id(about)}
        self.plugin, self.error, self.started = None, "", False

    @property
    def id(self):
        return self.about["id"]

    @property
    def on(self):
        # the ones that come with the app start out on, others wait until the owner says so
        return config["plugins"].get(self.id, {}).get("on", self.bundled)

    @property
    def early(self):
        # whether this is a pre-release from Awoovie. Someone else's manifest could make that up.
        if self.local:
            return is_ours(self.about)
        if self.bundled:
            return "-" in self.about["version"] or github(self.about["github"])[2] == EARLY_BRANCH
        return config["plugins"].get(self.id, {}).get("early", False)

    @property
    def local(self):
        return self.folder.parent == LOCAL

    @property
    def wants_early(self):
        # one that comes with the app, but the owner chose its pre-release version
        return self.bundled and config["plugins"].get(self.id, {}).get("pre_release", False)

    def text(self, name):
        try:
            return (self.folder / name).read_text("utf-8-sig").strip()
        except OSError:
            return ""


class Host:
    def __init__(self):
        self.entries, self.lock = {}, threading.RLock()
        self.settled = threading.Event()  # not set while all of them start again
        self.settled.set()
        self.strange = []  # folders that could not be used
        self.starting = []  # the ones that are being started, two of them can need each other
        self.known = lambda user: False  # whether there is such an account, web.py gives the real one

    @staticmethod
    def owner():
        return config["username"].lower()

    # ---- finding and starting them

    def load(self):
        with self.lock:
            found, self.strange = {}, []
            for folder in self._folders(BUNDLED):
                about = read_manifest(folder)
                found[about["id"]] = Entry(about, folder, True)
            for folder in self._folders(ADDED):
                try:
                    about = read_manifest(folder)
                    if about["id"] in RENAMED and is_ours(about) and folder.name == full_id(about):
                        discard(folder)  # an update from before it got another id
                        continue
                    old = found.get(about["id"])
                    if not (old and self._is_update(old, folder)):
                        old = None
                        twin = found.get(full_id(about))
                        if twin:
                            raise ValueError(f"The same plugin is in the folder {twin.folder.name} already")
                except ValueError as error:
                    self.strange.append({"folder": folder.name, "error": str(error)})
                    log(f"The plugin in {folder.name} can't be used", "warning", error)
                    continue
                # the app can bring a newer one than the last update did
                if not old or version_order(about["version"]) > version_order(old.about["version"]):
                    entry = Entry(about, folder, bool(old))
                    found[entry.id] = entry
            self._add_local(found)
            for entry in [e for e in found.values() if e.early and not e.bundled]:
                if entry.own_id in found:
                    self._now_bundled(entry, found)
            self.entries = found
            self._sort()
            for entry in list(self.entries.values()):
                if entry.bundled or entry.on:
                    self.open(entry)

    def local_folders(self):
        return self._folders(LOCAL) if config["development_mode"] else []

    def early_folder(self, name):
        # where the pre-release version of a plugin is on this pc, None when it is not
        folder = LOCAL / name
        try:
            return folder if folder in self.local_folders() and is_ours(read_manifest(folder)) else None
        except ValueError:
            return None

    def _add_local(self, found):
        # they run from that folder, so a change only needs Load Plugins Again. The ones from Awoovie wait until
        # they are chosen, any other is there right away and replaces the same one from somewhere else.
        for folder in self.local_folders():
            try:
                about = read_manifest(folder)
                ours = is_ours(about)
                bundled = ours and about["id"] in found
                name = about["id"] if bundled else full_id(about)
                if name in found and found[name].local:
                    raise ValueError(f"The same plugin is in the folder {found[name].folder.name} already")
            except ValueError as error:
                self.strange.append({"folder": f"{LOCAL.name}/{folder.name}", "error": str(error)})
                log(f"The plugin in {LOCAL.name}/{folder.name} can't be used", "warning", error)
                continue
            if not ours or config["plugins"].get(name, {}).get("pre_release" if bundled else "early"):
                found[name] = Entry(about, folder, bundled)

    @staticmethod
    def _now_bundled(entry, found):
        # a pre-release plugin that comes with the app since this version, which goes on with what it had
        new = entry.own_id
        old_files, files = DATA / "plugins" / entry.id, DATA / "plugins" / new
        try:
            if old_files.is_dir() and not files.exists():
                old_files.rename(files)
        except OSError as error:
            log(f"Could not move the files of {entry.about['name']}", "warning", error)
            return
        saved = config["plugins"].pop(entry.id)
        del saved["early"]
        config["plugins"].setdefault(new, saved)
        save_config()
        del found[entry.id]
        discard(entry.folder)
        log(f"{entry.about['name']} comes with Awoovie now", "done")

    @staticmethod
    def _is_update(old, folder):
        # a newer one of the app itself. Only the updater makes those, any other folder is someone's own plugin.
        updated = config["plugins"].get(old.id, {}).get("updated", False)
        return updated and folder.name == full_id(old.about)

    @staticmethod
    def _folders(place):
        if not place.is_dir():
            return []
        return sorted(f for f in place.iterdir() if (f / MANIFEST).is_file() and f.name[0] not in "._")

    def _sort(self):
        def order(entry):
            tab = entry.about["tab"]
            return (tab["order"] if tab else 1000, entry.about["name"].lower())

        self.entries = {e.id: e for e in sorted(self.entries.values(), key=order)}

    def open(self, entry):
        # runs its plugin.py, one that is broken must not stop the rest
        module = "awoovie_plugin_" + entry.id
        for name in [n for n in sys.modules if n == module or n.startswith(module + ".")]:
            del sys.modules[name]
        entry.plugin, entry.error = None, ""
        try:
            if not fits(entry.about):
                raise RuntimeError(f"Needs Awoovie {entry.about['app']} or newer")
            kind, file = Plugin, entry.folder / "plugin.py"
            if file.is_file():
                # as a package, so it can have more files: from .other import something
                spec = importlib.util.spec_from_file_location(
                    module, file, submodule_search_locations=[str(entry.folder)]
                )
                sys.modules[module] = code = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(code)
                own = [v for v in vars(code).values() if isinstance(v, type) and v.__module__ == module]
                kind = next((v for v in own if issubclass(v, Plugin)), None)
                if not kind:
                    raise RuntimeError("plugin.py has no class made from Plugin")
            entry.plugin = kind(self, entry.about, entry.folder)
        except Exception as error:
            self._failed(entry, error)

    @staticmethod
    def _failed(entry, error):
        entry.error = str(error) or type(error).__name__
        log(f"The plugin {entry.about['name']} does not work", "error", f"{type(error).__name__}: {error}")

    def start(self):
        with self.lock:
            for entry in self.entries.values():
                if entry.on:
                    self.start_one(entry)
        self.settled.set()

    def stop(self):
        # visitors wait from here, see wait()
        with self.lock:
            self.settled.clear()
            for entry in self.entries.values():
                self.stop_one(entry)

    def reload(self):
        # reads the folders again, with everything that changed in them
        with self.lock:
            try:
                self.stop()
                self.load()
                self.start()
            finally:
                self.settled.set()

    def wait(self):
        # a request that comes in while the plugins start again is only a bit slower
        self.settled.wait(60)

    def find(self, name):
        # a plugin that another one needs. Who made it can be left out, then it is not in the id
        entries = list(self.entries.values())
        return self.entries.get(name) or next((e for e in entries if e.own_id == name), None)

    def used_by(self, entry):
        # the ones that are on and need this one
        others = [e for e in list(self.entries.values()) if e.on and e is not entry]
        return [e for e in others if any(self.find(n) is entry for n in e.about["needs"])]

    def _stay_on(self, entry):
        users = [e.about["name"] for e in self.used_by(entry)]
        if users:
            raise ValueError(
                f"{' and '.join(users)} {'needs' if len(users) == 1 else 'need'} {entry.about['name']}. "
                f"Turn {'that' if len(users) == 1 else 'those'} off first."
            )

    def _start_needs(self, entry):
        # what a plugin needs is on as long as the plugin is, whoever turned it on
        for name in entry.about["needs"]:
            other = self.find(name)
            if not other:
                raise RuntimeError(f"Needs the plugin {name}, which is not here")
            if other in self.starting or other is entry:
                continue
            if not other.plugin or other.error:
                self.open(other)
            was_on = other.on
            self._saved(other.id)["on"] = True
            self.start_one(other)
            if not other.started:
                self._saved(other.id)["on"] = was_on
                raise RuntimeError(f"Needs {other.about['name']}, which does not work: {other.error}")
            if not was_on:
                save_config()
                log(f"Turned on the plugin {other.about['name']}, {entry.about['name']} needs it")

    def start_one(self, entry):
        if entry.started or not entry.plugin:
            return
        entry.plugin._stopped, entry.plugin.wake = threading.Event(), threading.Event()
        self.starting.append(entry)
        try:
            self._start_needs(entry)
            entry.plugin.start()
            entry.started, entry.error = True, ""
        except Exception as error:
            entry.plugin._stopped.set()
            self._failed(entry, error)
        finally:
            self.starting.remove(entry)

    def stop_one(self, entry):
        if not entry.started:
            return
        entry.started = False
        entry.plugin._stopped.set()
        entry.plugin.wake.set()
        try:
            entry.plugin.stop()
        except Exception as error:
            log(f"The plugin {entry.about['name']} did not stop well", "warning", error)

    # ---- using them

    def on(self, name):
        # the plugin, or None while it is off
        entry = self.entries.get(name)
        return entry.plugin if entry and entry.on and entry.started else None

    def get(self, name):
        # also while it is off, for what has to stay right anyway
        entry = self.entries.get(name)
        return entry.plugin if entry else None

    def running(self):
        return [e.plugin for e in list(self.entries.values()) if e.on and e.started]

    def setting(self, name, key):
        saved = config["plugins"].get(name, {}).get("settings", {})
        if key in saved:
            return saved[key]
        entry = self.entries.get(name)
        fields = entry.about["settings"] if entry else []
        return next(f["default"] for f in fields if f["key"] == key)

    def value(self, name, key, otherwise):
        # another version of the plugin may not have this setting
        try:
            return self.setting(name, key) if self.on(name) else otherwise
        except StopIteration:
            return otherwise

    def tell(self, name, *args, everyone=False):
        # everyone means the ones that are off too
        loaded = [e.plugin for e in list(self.entries.values()) if e.plugin]
        for plugin in loaded if everyone else self.running():
            self._safe(plugin, name, None, *args)

    def ask(self, name, *args):
        # the first one that knows an answer
        for plugin in self.running():
            found = self._safe(plugin, name, None, *args)
            if found:
                return found
        return None

    def tabs(self, user):
        found = {}
        for plugin in self.running():
            if plugin.about["tab"]:
                found[plugin.id] = bool(self._safe(plugin, "tab", False, user))
        return found

    def statuses(self, user):
        # every plugin that is on is in it, so an open page notices when one was turned off
        return {p.id: self._safe(p, "status", None, user) for p in self.running()}

    def badges(self):
        return {p.id: self._safe(p, "badge", 0) for p in self.running()}

    @staticmethod
    def _safe(plugin, name, otherwise, *args):
        try:
            return getattr(plugin, name)(*args)
        except Exception as error:
            log(f"The plugin {plugin.name} had a problem", "warning", f"{name}: {error}")
            return otherwise

    def at(self, path, kind):
        # which plugin answers this address, also when it is off
        for entry in list(self.entries.values()):
            for place in getattr(entry.plugin, kind, ()) if entry.bundled else ():
                if path == place or place.endswith("/") and path.startswith(place):
                    return entry
        return None

    def outside(self):
        # for the web server. Of all that are loaded, so turning one on or off does not restart it
        entries = [e for e in list(self.entries.values()) if e.bundled]
        found = [p for e in entries for p in getattr(e.plugin, "outside", ())]
        return [p + "*" if p.endswith("/") else p for p in found]

    def serves(self, uri):
        # files of a plugin that is off are not for anyone
        path = urllib.parse.unquote(uri.partition("?")[0]).replace("\\", "/").lower()
        path = posixpath.normpath("/" + path.lstrip("/"))
        for entry in list(self.entries.values()):
            if entry.plugin and not (entry.on and entry.started):
                # an added one only has a place of its own, it can't take addresses from another
                paths = entry.plugin.paths if entry.bundled else (f"/{entry.id}/",)
                if any((path + "/").startswith(p.lower().rstrip("/") + "/") for p in paths):
                    return False
        return True

    def routes(self):
        # of all that are loaded, so turning one on or off does not restart the web server
        found = []
        for entry in list(self.entries.values()):
            if not entry.plugin:
                continue
            try:
                for route in entry.plugin.routes():
                    types = [t for t in route["types"] if re.fullmatch(r"\.\w+", t)]
                    if re.fullmatch(r"[a-z][a-z0-9-]*", route["at"]) and types:
                        safe = [t for t in route.get("open", types) if t in types]
                        at = route["at"] if entry.bundled else f"{entry.id}/{route['at']}"
                        found.append({**route, "at": at, "types": types, "open": safe})
            except Exception as error:
                log(f"The plugin {entry.about['name']} had a problem", "warning", error)
        return found

    # ---- changing them

    def _saved(self, name):
        return config["plugins"].setdefault(name, {})

    def entry(self, name):
        if name not in self.entries:
            raise ValueError("This plugin is not here anymore")
        return self.entries[name]

    def toggle(self, name, on):
        with self.lock:
            entry = self.entry(name)
            if on:
                if not entry.plugin or entry.error:
                    self.open(entry)
                if entry.plugin:
                    self._saved(name)["on"] = True
                    self.start_one(entry)
                if entry.error:
                    self._saved(name)["on"] = False
                    save_config()
                    raise RuntimeError(f"{entry.about['name']} could not be turned on: {entry.error}")
            else:
                self._stay_on(entry)
                self._saved(name)["on"] = False
                self.stop_one(entry)
            save_config()
            log(f"Turned {'on' if on else 'off'} the plugin {entry.about['name']}")

    def save(self, name, sent, careful=False):
        # careful is for changes that come from the website, those never touch folders or passwords
        with self.lock:
            entry, new = self.entry(name), {}
            for field in entry.about["settings"]:
                key, kind = field["key"], field["type"]
                if key not in sent or careful and kind in ("folder", "password"):
                    continue
                try:
                    value = to_kind(kind, sent[key])
                except (TypeError, ValueError):
                    raise ValueError(f"{field['label']} is not a number") from None
                if kind == "password" and not value:
                    continue  # empty keeps the old one
                if kind == "folder" and value and not Path(value).is_dir():
                    raise ValueError(f"The folder for {entry.about['name']} does not exist")
                if kind == "choice" and value not in field["choices"]:
                    raise ValueError(f"Choose something for {field['label']}")
                new[key] = value
            if entry.plugin:
                entry.plugin.check_settings(new)
            saved = self._saved(name)
            saved["settings"] = {**saved.get("settings", {}), **new}
            save_config()
        if entry.started:
            entry.plugin.settings_changed()

    def replace(self, about, folder, bundled):
        # after an update or for a new one
        with self.lock:
            entry = Entry(about, folder, bundled)
            old = self.entries.get(entry.id)
            if old:
                self.stop_one(old)
            if bundled:
                self._saved(entry.id)["updated"] = True
            elif not old:
                # it may have been on before its folder was deleted, the owner has to say so again
                self._saved(entry.id)["on"] = False
            save_config()
            if entry.on or bundled:
                self.open(entry)
                if entry.on:
                    self.start_one(entry)
            if entry.error and old:
                self.stop_one(entry)
                raise RuntimeError(f"The new version does not work: {entry.error}")
            self.entries[entry.id] = entry
            self._sort()

    def mark(self, name, key, on):
        with self.lock:
            if on:
                self._saved(name)[key] = True
            else:
                self._saved(name).pop(key, None)
            save_config()

    def drop_update(self, name):
        # back to the version that came with the app
        with self.lock:
            entry = self.entry(name)
            updated = config["plugins"].get(name, {}).get("updated", False)
            self.mark(name, "updated", False)
            self.use(name, BUNDLED / entry.own_id)
        if updated:
            discard(ADDED / full_id(entry.about))

    def use(self, name, folder):
        # the same plugin from another folder
        with self.lock:
            old = self.entry(name)
            entry = Entry(read_manifest(folder), folder, old.bundled)
            self.stop_one(old)
            self.open(entry)
            if entry.on:
                self.start_one(entry)
            self.entries[name] = entry
            self._sort()

    def put_back(self, old):
        # its folder has to be there again before this
        with self.lock:
            self.stop_one(old)
            if old.bundled or old.on:
                self.open(old)
            if old.on:
                self.start_one(old)
            self.entries[old.id] = old
            self._sort()

    def forget(self, name):
        with self.lock:
            self._stay_on(self.entry(name))
            self.stop_one(self.entry(name))
            del self.entries[name]
            config["plugins"].pop(name, None)
            save_config()
        shutil.rmtree(DATA / "plugins" / name, ignore_errors=True)

    # ---- showing them

    def overview(self, careful=False):
        found = []
        # the ones people added themselves come last
        for entry in sorted(self.entries.values(), key=lambda e: not e.bundled):
            about = entry.about
            fields = [
                {
                    **field,
                    "value": "" if field["type"] == "password" else self.setting(entry.id, field["key"]),
                    "filled": bool(self.setting(entry.id, field["key"])),
                }
                for field in about["settings"]
                if not careful or field["type"] not in ("folder", "password")
            ]
            found.append(
                {
                    **{k: about[k] for k in ("id", "name", "version", "author", "description", "app")},
                    "github": (
                        "https://" + re.sub(r"^https?://", "", about["github"]) if about["github"] else ""
                    ),
                    "on": entry.on,
                    "bundled": entry.bundled,
                    "early": entry.early,
                    "wants_early": entry.wants_early,
                    "local": entry.local,
                    "error": entry.error,
                    "needs": [
                        {
                            "name": other.about["name"] if other else name,
                            "on": bool(other and other.on),
                            "script": bool(other and (other.folder / "app.js").is_file()),
                        }
                        for name, other in ((n, self.find(n)) for n in about["needs"])
                    ],
                    "used_by": [e.about["name"] for e in self.used_by(entry)],
                    "icon": icon_data(entry),
                    "settings": fields,
                    "script": (entry.folder / "app.js").is_file(),
                }
            )
        return found

    def page(self):
        # what the plugins that are on add to the website
        shown = [e for e in self.entries.values() if e.on and e.started]
        tabs = {"main": "", "more": ""}
        for entry in shown:
            tab = entry.about["tab"]
            if tab:
                hidden = " hidden" if tab["place"] == "more" else ""
                label = icon_html(entry) + html.escape(tab["name"])
                tabs[tab["place"]] += f'<button data-f="{entry.id}"{hidden}>{label}</button>'
        return {
            "main_tabs": tabs["main"],
            "more_tabs": tabs["more"],
            "plugin_styles": self._styles(shown, "page.css"),
            "plugin_html": self._html(shown, "page.html"),
            "plugin_scripts": self._scripts(shown, "page.js"),
        }

    def app_page(self):
        # what they add to the app and the admin page
        shown = [e for e in self.entries.values() if e.on and e.started]
        return {
            "plugin_styles": self._styles(shown, "app.css"),
            "plugin_html": self._html(shown, "app.html"),
            "plugin_scripts": self._scripts(shown, "app.js"),
        }

    def _styles(self, shown, name):
        return "".join(f"<style>\n{text}\n</style>\n" for text in self._texts(shown, name))

    @staticmethod
    def _texts(shown, name):
        return [text for text in (e.text(name) for e in shown) if text]

    @staticmethod
    def _html(shown, name):
        # says where the html of each one starts, so its script finds its own elements (see scope.js)
        found = [(e.id, e.text(name)) for e in shown]
        parts = [f'<template data-plugin="{i}"></template>\n{text}' for i, text in found if text]
        return "\n".join([*parts, '<template data-plugin=""></template>'])

    @staticmethod
    def _scripts(shown, name):
        # each in a function of its own, so two plugins can use the same names
        found = []
        for entry in shown:
            code = entry.text(name)
            if code:
                code = re.sub(r"</(script)", r"<\\/\1", code, flags=re.I)
                about = json.dumps([entry.id, icon_html(entry)]).replace("<", "\\u003c")
                found.append(f"<script>\n(({SCOPE}) => {{\n{code}\n}})(...scope(...{about}));\n</script>")
        return "\n".join(found)


def icon_data(entry):
    # plain is for icons in one color, which take over the color of the page
    for name, kind in ICONS.items():
        file = entry.folder / name
        if file.is_file():
            data = file.read_bytes()
            address = f"data:{kind};base64,{base64.b64encode(data).decode()}"
            return {"url": address, "plain": name == "icon.svg" and b"currentColor" in data}
    return None


def icon_html(entry):
    # drawn into the page when it has one color, or it could not take over the color of the tab
    found = icon_data(entry)
    if not found:
        return '<svg class="i" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="4" /></svg>'
    m = re.search(r"<svg\b([^>]*)>(.*)</svg>", entry.text("icon.svg"), re.S) if found["plain"] else None
    if not m:
        picture = f'<image href="{found["url"]}" width="24" height="24" />'
        return f'<svg class="i" viewBox="0 0 24 24">{picture}</svg>'
    box = re.search(r'viewBox="([-\d. ]+)"', m[1])
    look = " ".join(
        re.findall(r'\b(?:fill|stroke|stroke-width|stroke-linecap|stroke-linejoin)="[^"]*"', m[1])
    )
    return f'<svg class="i" viewBox="{box[1] if box else "0 0 24 24"}"><g {look}>{m[2].strip()}</g></svg>'


host = Host()
