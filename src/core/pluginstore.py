import base64
import http.client
import io
import json
import shutil
import threading
import time
import urllib.error
import urllib.parse
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor

from core.firstrun import LimitReached, open_url
from core.pluginhost import (
    ADDED,
    EARLY_BRANCH,
    LOCAL,
    MANIFEST,
    check_manifest,
    discard,
    full_id,
    github,
    host,
    is_link,
    is_ours,
    move,
    numbers,
    read_manifest,
    version_order,
)
from core.settings import DATA, VERSION, log
from video import media

# far more than a plugin needs, but the zip of its repository can have other things in it
MOST_BYTES, MOST_FILES = 200_000_000, 3000
# plugins that are not part of the stable version yet, and the file with the names of their folders. Some are
# pre-release versions of what comes with the app
EARLY = f"https://github.com/maybeJari/Awoovie/tree/{EARLY_BRANCH}/pre-release-plugins"
EARLY_LIST = "plugins.json"
CHECK_AGE = 3600  # restarting the app is no reason to ask for every plugin again


def too_many(error):
    # GitHub says how long to wait, but not always
    wait = error.headers.get("Retry-After") or ""
    return LimitReached(time.time() + (int(wait) if wait.isdigit() else 3600))


def is_early(link):
    place, early = github(link), github(EARLY)
    if not place:
        return False
    owner, repo, branch, folder = place
    same = (owner.lower(), repo.lower(), branch) == (early[0].lower(), early[1].lower(), early[2])
    return same and folder.startswith(early[3] + "/")


def sources(entry, early):
    # the links its updates come from. One of the app has a stable and maybe a pre-release version.
    if not entry.bundled:
        return [entry.about["github"]]
    stable = f"https://github.com/maybeJari/Awoovie/tree/main/src/plugins/{entry.own_id}"
    return [stable, f"{EARLY}/{entry.own_id}"] if early else [stable]


def is_newer(about, entry, early):
    # a pre-release is only for those who asked for it
    if entry.bundled and not early and "-" in about["version"]:
        return False
    return version_order(about["version"]) > version_order(entry.about["version"])


def read_github(link, name):
    # a json file that is on github now
    owner, repo, branch, folder = github(link)
    path = urllib.parse.quote(f"{folder}/{name}".lstrip("/"))
    try:
        with open_url(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}") as response:
            return json.loads(response.read(200_000))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise LookupError(f"There is no {name} at this GitHub link") from None
        if error.code == 429:
            raise too_many(error) from None
        raise RuntimeError(f"GitHub answers with error {error.code}") from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError(f"{name} on GitHub could not be read") from None
    except OSError:
        raise RuntimeError("GitHub is not answering") from None


def published(link):
    return check_manifest(read_github(link, MANIFEST))


def download(address):
    try:
        with open_url(address) as response:
            data = response.read(MOST_BYTES + 1)
    except (OSError, ValueError, http.client.HTTPException) as error:
        if getattr(error, "code", 0) == 429 and address.startswith("https://codeload.github.com/"):
            raise too_many(error) from None
        raise RuntimeError("The plugin could not be downloaded") from None
    if len(data) > MOST_BYTES:
        raise RuntimeError("This download is too big for a plugin")
    return data


def newest(entry, early):
    # the best version there is for it now, and where. A stable one can be newer than the last pre-release.
    found = []
    links = sources(entry, early)
    for link in links:
        try:
            found.append((published(link), link))
        except LookupError:
            if link == links[-1] and not found:
                raise

    def order(one):
        about = one[0]
        usable = is_newer(about, entry, early) and numbers(about["app"]) <= numbers(VERSION)
        return usable, version_order(about["version"])

    return max(found, key=order)


def offer(about, link):
    # how a pre-release plugin is shown before someone adds it
    shown = {k: about[k] for k in ("name", "version", "description", "app")}
    return {**shown, "id": full_id(about), "link": link, "fits": numbers(about["app"]) <= numbers(VERSION)}


def fetch(link, target):
    # unpacks only the folder of the plugin, returns its manifest
    owner, repo, branch, folder = github(link)
    unpack(download(f"https://codeload.github.com/{owner}/{repo}/zip/{branch}"), folder, target)
    # a copy of someone's plugin often still has their link, but updates have to come from where this one did
    read_manifest(target)
    file = target / MANIFEST
    about = {**json.loads(file.read_text("utf-8-sig")), "github": link}
    file.write_text(json.dumps(about, indent=2, ensure_ascii=False), "utf-8")
    return read_manifest(target)


def place_in(names):
    # the folder of the plugin in a zip that someone made, it can be in other folders
    found = [n[: -len(MANIFEST)] for n in names if n.rpartition("/")[2] == MANIFEST]
    if not found:
        raise LookupError(f"There is no {MANIFEST} in this zip")
    least = min(n.count("/") for n in found)
    found = [n for n in found if n.count("/") == least]
    if len(found) > 1:
        raise ValueError("There is more than one plugin in this zip, add them one by one")
    return found[0]


def unpack(data, folder, target):
    # folder is None for a zip that is not from a repository
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("This is not a zip file") from None
    with archive as z:
        if folder is None:
            start = place_in(z.namelist())
        else:
            # github puts everything in one folder with the name of the repository
            top = z.namelist()[0].partition("/")[0]
            start = "/".join(p for p in (top, folder) if p) + "/"
        files = [f for f in z.infolist() if f.filename.startswith(start) and not f.is_dir()]
        if start + MANIFEST not in {f.filename for f in files}:
            raise LookupError(f"There is no {MANIFEST} at this GitHub link")
        if len(files) > MOST_FILES or sum(f.file_size for f in files) > MOST_BYTES:
            raise RuntimeError("This plugin has too many or too big files")
        for file in files:
            parts = file.filename[len(start) :].split("/")
            if any(p in ("", ".", "..") or set(p) & set('\\:*?"<>|') for p in parts):
                raise RuntimeError("This plugin has a file with a name that is not allowed")
            path = target.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with z.open(file) as source, open(path, "wb") as copy:
                    shutil.copyfileobj(source, copy)
            except (RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error):
                raise ValueError("This zip is damaged or has a password") from None


class Store:
    def __init__(self):
        self.lock, self.checking = threading.Lock(), threading.Lock()
        self.file = DATA / "plugin-updates.json"
        saved = media.read_json(self.file, {})
        # a newer app can run more of them
        known = saved if saved.get("app") == VERSION else {}
        self.new, self.errors = known.get("new", {}), known.get("errors", {})
        self.checked = known.get("checked", 0)
        self.limited = known.get("limited", 0)  # until when GitHub does not answer
        self.names = known.get("names", [])  # the folders with pre-release plugins on GitHub
        self.previews = known.get("previews", {})  # the pre-release versions that nobody chose yet

    def newer(self, name):
        # the version it can be updated to
        entry, found = host.entries.get(name), self.new.get(name)
        if not entry or not found or entry.local:
            return ""
        return found if is_newer({"version": found}, entry, entry.wants_early) else ""

    def has_early(self, name):
        # whether someone can choose a pre-release version of it, or go back from one
        entry = host.entry(name)
        if not entry.bundled:
            return False
        return entry.wants_early or entry.own_id in self.names or bool(host.early_folder(entry.own_id))

    def early_version(self, name):
        # the pre-release version someone could switch to, "" when there is none for this app
        entry = host.entry(name)
        if not entry.bundled or entry.wants_early:
            return ""
        here = host.early_folder(entry.own_id)
        if here:
            about = read_manifest(here)
            found = about["version"] if numbers(about["app"]) <= numbers(VERSION) else ""
        else:
            found = self.previews.get(entry.own_id, "")
        return found if found and is_newer({"version": found}, entry, True) else ""

    def waiting(self):
        return [host.entries[i].about["name"] for i in list(self.new) if self.newer(i)]

    def trusted(self):
        # updates that can be installed without asking: {id: version}. Not of community plugins, those run code
        # that nobody here has seen
        mine = [e.id for e in list(host.entries.values()) if e.bundled or e.early]
        return {name: self.newer(name) for name in mine if self.newer(name)}

    def recent(self):
        return time.time() < max(self.limited, self.checked + CHECK_AGE)

    def check(self):
        with self.checking:
            if time.time() < self.limited:
                raise LimitReached(self.limited)
            self._check()
            if time.time() < self.limited:
                raise LimitReached(self.limited)

    def _check(self):
        asked = [e for e in list(host.entries.values()) if e.about["github"] and not e.local]
        done = True

        def look(entry):
            nonlocal done
            before = self.new.get(entry.id, ""), self.errors.get(entry.id, "")
            if time.time() < self.limited:
                return before  # no use to ask for the rest
            try:
                about, _ = newest(entry, entry.wants_early)
                if about["id"] != entry.own_id:
                    return "", "Another plugin is at its GitHub link now"
                newer = is_newer(about, entry, entry.wants_early)
                if newer and numbers(about["app"]) > numbers(VERSION):
                    return "", f"{about['version']} needs Awoovie {about['app']}"
                return about["version"] if newer else "", ""
            except LimitReached as error:
                self.limited = error.until
                log("Could not check all plugins for updates", "warning", error, simple=False)
                return before
            except Exception as error:
                log(f"Could not check {entry.about['name']} for updates", "warning", error, simple=False)
                done = done and isinstance(error, (LookupError, ValueError))
                return "", "Not found on GitHub" if isinstance(error, LookupError) else str(error)

        def look_early(name):
            before = self.previews.get(name, "")
            if time.time() < self.limited:
                return before
            try:
                about = published(f"{EARLY}/{name}")
                return about["version"] if numbers(about["app"]) <= numbers(VERSION) else ""
            except LimitReached as error:
                self.limited = error.until
            except (LookupError, ValueError):
                return ""
            except RuntimeError as error:
                log(f"Could not look at the pre-release of {name}", "warning", error, simple=False)
            return before

        try:
            self._read_names()
        except LimitReached as error:
            self.limited = error.until
        except LookupError:
            self.names = []
        except (RuntimeError, ValueError) as error:
            done = False
            log("Could not look for pre-release plugins", "warning", error, simple=False)
        with ThreadPoolExecutor(4) as pool:
            answers = dict(zip([e.id for e in asked], pool.map(look, asked)))
            both = [e.own_id for e in asked if e.bundled and not e.wants_early and e.own_id in self.names]
            self.previews = dict(zip(both, pool.map(look_early, both)))
        self.new = {i: version for i, (version, _) in answers.items() if version}
        self.errors = {i: error for i, (_, error) in answers.items() if error}
        # when GitHub was not there it can be tried again right away
        self.checked = time.time() if done else 0
        self._keep()

    def _keep(self):
        about = {"new": self.new, "errors": self.errors, "checked": self.checked, "limited": self.limited}
        found = {"names": self.names, "previews": self.previews}
        media.write_json(self.file, {"app": VERSION, **found, **about})

    def _read_names(self):
        try:
            names = read_github(EARLY, EARLY_LIST)
        except LookupError:
            raise LookupError("The list of pre-release plugins is not on GitHub right now") from None
        if not isinstance(names, list):
            raise ValueError(f"{EARLY_LIST} on GitHub could not be read")
        self.names = [str(name) for name in names]

    def early(self):
        # the pre-release plugins that can be added now. One that comes with this app is not early anymore
        ours = {full_id(e.about) for e in list(host.entries.values()) if e.bundled}
        found = self._early_here() or self._early_there()
        return [p for p in found if p["id"] not in ours]

    @staticmethod
    def _early_here():
        found = []
        for folder in host.local_folders():
            try:
                about = read_manifest(folder)
                if is_ours(about):
                    found.append(offer(about, ""))
            except ValueError as error:
                log(f"Could not look at the pre-release plugin {folder.name}", "warning", error)
        return found

    def _early_there(self):
        if time.time() < self.limited:
            raise LimitReached(self.limited)

        def look(name):
            link = f"{EARLY}/{name}"
            try:
                return offer({**published(link), "github": link}, link)
            except (LookupError, ValueError) as error:
                log(f"Could not look at the pre-release plugin {name}", "warning", error, simple=False)
                return None

        try:
            self._read_names()
            self._keep()
            ours = {e.own_id for e in list(host.entries.values()) if e.bundled}
            with ThreadPoolExecutor(4) as pool:
                return [p for p in pool.map(look, [n for n in self.names if n not in ours]) if p]
        except LimitReached as error:
            self.limited = error.until
            self._keep()
            raise

    def add_local(self, name):
        with self.lock:
            for folder in host.local_folders():
                about = read_manifest(folder)
                if full_id(about) == name and name not in host.entries:
                    host.replace(about, folder, False)
                    host.mark(name, "early", True)
                    return log(f"Added the plugin {about['name']}", "done", folder)
        raise LookupError(f"This plugin is not in {LOCAL.name}, or was added already")

    def add(self, link):
        # from a repository, or from a link to a zip
        if github(link):
            return self._new(lambda fresh: fetch(link, fresh), link)
        if not link.lower().startswith("https://"):
            raise ValueError("Paste a link to a GitHub repository or to a zip file")
        return self._new(lambda fresh: self._from_zip(download(link), fresh), link)

    def add_zip(self, data):
        try:
            data = base64.b64decode(data, validate=True)
        except ValueError:
            raise ValueError("This is not a zip file") from None
        if len(data) > MOST_BYTES:
            raise ValueError("This file is too big for a plugin")
        return self._new(lambda fresh: self._from_zip(data, fresh), "zip file")

    @staticmethod
    def _from_zip(data, fresh):
        unpack(data, None, fresh)
        return read_manifest(fresh)

    def _new(self, get, origin):
        with self.lock:
            about, name = self._put(get, None)
            host.mark(name, "early", is_early(origin))
        log(f"Added the plugin {about['name']}", "done", origin)
        return name

    def update(self, name):
        with self.lock:
            entry = host.entry(name)
            if not entry.about["github"]:
                raise ValueError("This plugin has no GitHub link to update from")
            early = entry.wants_early
            link = newest(entry, True)[1] if early else sources(entry, False)[0]
            self._put(lambda fresh: fetch(link, fresh), entry)
            self.new.pop(name, None)
            version = host.entries[name].about["version"]
        log(f"Updated the plugin {entry.about['name']} to {version}", "done")

    def choose(self, name, early):
        # the stable or the pre-release version of one that comes with the app
        with self.lock:
            entry = host.entry(name)
            if not entry.bundled:
                raise ValueError("Only plugins that come with Awoovie have both versions")
            here = host.early_folder(entry.own_id)
            if early and here:
                host.use(name, here)
            elif early:
                # when this fails it stays as it was
                self._newest(entry, True)
            host.mark(name, "pre_release", early)
            self.new.pop(name, None)
            self.errors.pop(name, None)
            if not early:
                self.checked = 0  # there can be a stable update that was not offered
            if not early and entry.early:
                self.previews[entry.own_id] = entry.about["version"]
                host.drop_update(name)
                try:
                    self._newest(host.entry(name), False)
                except Exception as error:
                    log(f"Could not get the newest {entry.about['name']}", "warning", error)
            self._keep()
            entry = host.entry(name)
        kind = "pre-release" if early else "stable"
        log(f"{entry.about['name']} uses {kind} versions now", "done", entry.about["version"])
        return entry

    def _newest(self, entry, early):
        about, link = newest(entry, early)
        if is_newer(about, entry, early):
            self._put(lambda fresh: fetch(link, fresh), entry)

    def _put(self, get, old):
        # get fills a folder and gives back the manifest, old is the one that gets updated
        ADDED.mkdir(exist_ok=True)
        fresh, kept = ADDED / ".new", ADDED / ".old"
        for folder in (fresh, kept):
            shutil.rmtree(folder, ignore_errors=True)
        try:
            about = get(fresh)
            name = full_id(about)
            if old and about["id"] != old.own_id:
                raise ValueError("Another plugin is at this GitHub link")
            if numbers(about["app"]) > numbers(VERSION):
                raise ValueError(f"This plugin needs Awoovie {about['app']} or newer")
            if not old:
                if any(e.bundled and full_id(e.about) == name for e in host.entries.values()):
                    raise ValueError("This plugin comes with Awoovie already")
                # a newer zip of one that is here replaces it and keeps its settings
                old = host.entries.get(name)
                if old and old.on:
                    if version_order(about["version"]) > version_order(old.about["version"]):
                        raise ValueError(f"{old.about['name']} is on. Turn it off first to replace it.")
            if old and version_order(about["version"]) <= version_order(old.about["version"]):
                raise ValueError(f"{old.about['name']} is here already, and this is not a newer version")
            target = old.folder if old and old.folder.parent == ADDED else ADDED / name
            if target.exists() and is_link(target):
                raise ValueError("The folder of this plugin is a link. Update it yourself.")
            if target.exists() and not old:
                raise ValueError(f"There is already a folder {name} in the plugins folder")
            if target.exists():
                move(target, kept)
            try:
                move(fresh, target)
                host.replace(about, target, bool(old and old.bundled))
            except Exception:
                shutil.rmtree(target, ignore_errors=True)
                if kept.exists():
                    move(kept, target)
                if old:
                    host.put_back(old)
                raise
            return about, name
        finally:
            for folder in (fresh, kept):
                shutil.rmtree(folder, ignore_errors=True)

    def remove(self, name):
        with self.lock:
            entry = host.entry(name)
            if entry.bundled:
                raise ValueError("This plugin comes with Awoovie, turn it off instead")
            if entry.local and not entry.early:
                raise ValueError(f"This plugin is in {LOCAL.name}. Take its folder out of there yourself.")
            if not entry.local and (entry.folder.parent != ADDED or is_link(entry.folder)):
                raise ValueError("The folder of this plugin is a link. Remove it yourself.")
            host.forget(name)
            self.new.pop(name, None)
            if entry.local:
                discard(ADDED / name)  # one from GitHub can be there too
            else:
                shutil.rmtree(entry.folder)
        log(f"Removed the plugin {entry.about['name']}", "warning")


store = Store()
