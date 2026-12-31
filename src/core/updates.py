import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from core import firstrun
from video import media
from core.pluginhost import host
from core.pluginstore import store
from website.services import services
from core.settings import APP_DIR, DATA, FROZEN, PROGRAMS, VERSION, config, log, save_config

APP = "Awoovie"
APP_DOWNLOAD = ("maybeJari/Awoovie", r"Awoovie\.exe")
WINDOWS = os.name == "nt"
# setting of the program, and how it is asked for its version
PROGRAM_VERSIONS = {
    "Caddy": ("caddy", "version"),
    "Cloudflare": ("cloudflared", "--version"),
    "FFmpeg": ("ffmpeg", "-version"),
}
# where installer.iss keeps what it installed
INSTALLED = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{31C4DA06-4347-4F73-99DD-14722406CA23}_is1"
FFMPEG_AGE = 30 * 86400  # there is a new one every day
CHECK_AGE = 3600  # GitHub does not answer more than 60 times an hour
DAY = 86400
QUIET_AGE = 300  # how often it looks whether nobody watches


def numbers(version):
    return [int(n) for n in re.findall(r"\d+", version)]


def order(version):
    # 1.2.0-beta.1, then 1.2.0-beta.2, then 1.2.0 itself
    main, _, pre = version.partition("-")
    return numbers(main), not pre, re.split(r"\W*\d", pre)[0].lower(), numbers(pre)


def newest_app():
    return firstrun.newest(APP, *APP_DOWNLOAD, order if config["pre_releases"] else None)


def ask_version(program, flag):
    answer = media.run([program, flag], timeout=60)
    text = answer.stdout.decode("utf-8", "replace")
    if answer.returncode or not text:
        raise RuntimeError(f"{Path(program).name} does not start")
    return re.sub(r"^\w+ version |^v", "", text.splitlines()[0]).split()[0]


def program_path(name):
    return shutil.which(config[PROGRAM_VERSIONS[name][0]])


def installed():
    # other systems update the programs by themselves
    return [APP, *(name for name in PROGRAM_VERSIONS if WINDOWS and program_path(name))]


def version_of(name):
    return VERSION if name == APP else ask_version(program_path(name), PROGRAM_VERSIONS[name][1])


def new_item(name, now=""):
    return {"name": name, "now": now, "new": "", "update": False, "manual": "", "error": ""}


def failed_item(item, error):
    # what was found before still counts
    log(f"Could not check {item['name']} for updates", "warning", error, simple=False)
    limited = isinstance(error, firstrun.LimitReached)
    return {**item, "error": f"{error}." if limited else "Could not check this one. Try again later."}


def built(program, version):
    # daily builds have their date in the version, others go by the date of the file
    m = re.search(r"(20\d\d)-?([01]\d)-?([0-3]\d)", version)
    try:
        return datetime(*map(int, m.groups())).timestamp()
    except (AttributeError, ValueError):
        return os.path.getmtime(program)


def clean_environment():
    # or a new exe thinks it is a part of this one and uses its unpacked files
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def old_name(path):
    return path.with_name(f"{path.stem}-before-update{path.suffix}")


def swap(fresh, target):
    # windows does not replace a program that is running, but it can be renamed
    kept = old_name(target)
    kept.unlink(missing_ok=True)
    if target.exists():
        target.replace(kept)
    try:
        fresh.replace(target)
    except OSError:
        swap_back(target)
        raise


def swap_back(target):
    if old_name(target).exists():
        target.unlink(missing_ok=True)
        old_name(target).replace(target)


class Updates:
    def __init__(self):
        self.file = DATA / "updates.json"
        saved = media.read_json(self.file, {})
        # another version of the app has to look for itself
        known = saved if saved.get("app") == VERSION else {}
        self.items, self.checked = known.get("items", []), known.get("checked", 0)
        self.limited = known.get("limited", 0)  # until when GitHub does not answer
        self.tried = known.get("tried", {})  # what was installed without asking: {name: [version, time]}
        self.stage = self.error = ""
        self.progress = 0
        self.lock = threading.Lock()
        self.found = lambda names: None
        self.restarting = False  # the window stays open then
        # app.py knows how
        self.restart = None
        self.quiet = lambda: False
        self.plugins_changed = lambda: None

    def overview(self):
        return {
            "items": self.items,
            "stage": self.stage,
            "progress": self.progress,
            "error": self.error,
            "busy": self.lock.locked(),
            "options": {key: config[key] for key in ("check_updates", "install_updates", "pre_releases")},
        }

    def waiting(self):
        return [i["name"] for i in self.items if i["update"]]

    def _run(self, work, *args):
        # one thing at a time, the window follows it with overview()
        if not self.lock.acquire(blocking=False):
            return
        if not self.items:
            self.items = [new_item(name, VERSION if name == APP else "") for name in installed()]
        self.error, self.progress = "", 0

        def run():
            try:
                work(*args)
            except Exception as error:
                self.error = str(error)
                log("Could not update", "error", error)
            finally:
                self.stage = ""
                self.lock.release()

        threading.Thread(target=run, daemon=True).start()

    def recent(self):
        # whether the last answers are still good enough. After a problem it can be tried again right away
        if any(i["error"] for i in self.items):
            return time.time() < self.limited
        return time.time() - self.checked < CHECK_AGE

    def opened(self):
        # someone looks at the list. Without automatic checks only the installed versions are read
        if not config["check_updates"]:
            self._run(self._read_installed)
        elif not self.recent():
            self.check()

    def check(self):
        self._run(self._check)

    def install(self, names):
        self._run(self._install, names)

    def watch(self):
        time.sleep(60)
        looked = 0
        while True:
            if config["setup_done"]:
                if time.time() - looked >= DAY:
                    looked = time.time()
                    self._look_for_new()
                try:
                    self._install_alone()
                except Exception as error:
                    log("Could not install updates automatically", "error", error)
            time.sleep(QUIET_AGE)

    def _look_for_new(self):
        before = self._to_tell()
        if config["check_updates"] and not self.recent():
            self.check()
        if config["check_plugins"] and not store.recent():
            try:
                store.check()
            except firstrun.LimitReached:
                pass  # tomorrow again, it is in the log
        with self.lock:
            fresh = [n for n in self._to_tell() if n not in before]
        if fresh:
            self.found(fresh)

    @staticmethod
    def alone(kind):
        # whether updates or plugins are installed without asking
        return config[f"check_{kind}"] and config[f"install_{kind}"]

    def _to_tell(self):
        # the ones someone has to install
        plugins = store.waiting()
        if self.alone("plugins"):
            handled = {host.entries[name].about["name"] for name in store.trusted()}
            plugins = [name for name in plugins if name not in handled]
        return [*([] if self.alone("updates") else self.waiting()), *plugins]

    def _install_alone(self):
        if self.alone("plugins"):
            self._install_plugins()
        if self.alone("updates") and self.quiet() and not self.lock.locked():
            names = [i["name"] for i in self.items if i["update"] and self._first_try(i["name"], i["new"])]
            if names:
                self.install(names)

    def _install_plugins(self):
        done = False
        for name, version in store.trusted().items():
            if not self.quiet() or not self._first_try(name, version):
                continue
            try:
                store.update(name)
                done = True
            except Exception as error:
                log(f"Could not update the plugin {name}", "error", error)
        if done:
            self.plugins_changed()

    def _first_try(self, name, version):
        # one that does not work is not downloaded again and again
        last, when = self.tried.get(name, ("", 0))
        if last == version and time.time() - when < DAY:
            return False
        self.tried[name] = [version, time.time()]
        self._keep()
        return True

    def _keep(self):
        found = {"items": self.items, "checked": self.checked, "limited": self.limited}
        media.write_json(self.file, {"app": VERSION, "tried": self.tried, **found})

    def _read_installed(self):
        with ThreadPoolExecutor(4) as pool:
            self.items = list(pool.map(self._current, installed()))

    def _check(self):
        self.stage = "Checking for Updates"
        self._read_installed()  # shows right away, GitHub takes longer
        with ThreadPoolExecutor(4) as pool:
            self.items = list(pool.map(self._look, self.items))
        self.checked = time.time()
        self._keep()

    def _current(self, name):
        try:
            now = version_of(name)
        except Exception as error:
            return failed_item(new_item(name), error)
        # what the last check found counts until this one is done
        known = next((i for i in self.items if i["name"] == name and i["now"] == now), None)
        return known or new_item(name, now)

    def _look(self, item):
        name, now = item["name"], item["now"]
        if not now:
            return item
        try:
            found = self._app() if name == APP else self._program(name, now)
            return {**new_item(name, now), **found}
        except Exception as error:
            if isinstance(error, firstrun.LimitReached):
                self.limited = error.until
            return failed_item(item, error)

    def _app(self):
        release, _ = newest_app()
        new = release["tag_name"].lstrip("v")
        update = order(new) > order(VERSION)
        manual = "" if WINDOWS and FROZEN else release["html_url"]
        return {"new": new, "update": update and not manual, "manual": update and manual}

    def _program(self, name, now):
        repo, pattern, _ = firstrun.PROGRAMS[name]
        release, asset = firstrun.newest(name, repo, pattern)
        if name != "FFmpeg":
            new = release["tag_name"].lstrip("v")
            return {"new": new, "update": numbers(new) > numbers(now)}
        date = datetime.fromisoformat(asset["updated_at"].replace("Z", "+00:00"))
        old = date.timestamp() - built(program_path(name), now) > FFMPEG_AGE
        return {"new": f"{date:%Y-%m-%d}", "update": old}

    def _install(self, names):
        wanted = [name for name in self.waiting() if name in names]
        # the app goes last, it starts again
        failed = []
        for name in sorted(wanted, key=lambda name: name == APP):
            self.stage, self.progress = f"Downloading {name}", 0
            log(f"Updating {name}")
            try:
                self._install_app() if name == APP else self._install_program(name)
                log(f"Updated {name}", "done")
            except Exception as error:
                log(f"Could not update {name}", "error", error)
                failed.append(f"{name}: {str(error).rstrip('.')}.")
        self.progress = 0
        self._check()
        self.error = " ".join(failed)

    def _show(self, percent):
        self.progress = percent

    def _install_program(self, name):
        key, flag = PROGRAM_VERSIONS[name]
        folder = PROGRAMS / "new"
        try:
            found = firstrun.download(name, folder, self._show)
            ask_version(found[key], flag)
            self.stage = f"Installing {name}"
            self._use(found)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _use(self, found):
        before = {key: config[key] for key in found}
        # only what is new starts again
        parts = [part for key, part in (("caddy", "caddy"), ("cloudflared", "tunnel")) if key in found]
        parts = [part for part in parts if services.wanted and part in services.status()]
        targets = {key: PROGRAMS / Path(path).name for key, path in found.items()}
        done = []
        try:
            for key, target in targets.items():
                swap(Path(found[key]), target)
                done.append(target)
                config[key] = str(target)
            for part in parts:
                services.renew(part)
                time.sleep(5)
                if services.status().get(part) != "running":
                    raise RuntimeError("The server did not start with the new version")
        except Exception:
            for part in parts:
                services.end(part)
            for target in done:
                swap_back(target)
            config.update(before)
            for part in parts:
                services.renew(part)
            raise
        save_config()
        remove_old(PROGRAMS)

    def _install_app(self):
        exe = Path(sys.executable)
        fresh = exe.with_name(f"{exe.stem}-new{exe.suffix}")
        release, asset = newest_app()
        version = release["tag_name"].lstrip("v")
        if order(version) <= order(VERSION):  # pre-releases were turned off after the last check
            raise RuntimeError("There is no newer version")
        if not asset.get("digest"):
            raise RuntimeError("This release has no checksum, so it can't be checked")
        self.restarting = True
        try:
            firstrun.fetch(APP, asset, fresh, self._show)
            self.stage = "Installing Awoovie"
            fresh.chmod(0o755)
            # answers if it starts here and is the version it should be
            check = media.run([str(fresh), "--check", version], env=clean_environment(), timeout=180)
            if check.returncode:
                raise RuntimeError("The new version does not start on this PC, so nothing was changed")
            self.stage = "Restarting Awoovie"
            self.restart(exe, fresh)
            time.sleep(60)  # this one is about to close
        finally:
            self.restarting = False
            fresh.unlink(missing_ok=True)


def tell_windows():
    # the list of installed apps has the version of the installer otherwise
    if not (WINDOWS and FROZEN):
        return
    import winreg

    try:
        access = winreg.KEY_READ | winreg.KEY_SET_VALUE
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALLED, 0, access) as key:
            if Path(winreg.QueryValueEx(key, "InstallLocation")[0]) == APP_DIR:
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
    except OSError:
        pass  # not from the installer


def remove_old(folder):
    for path in folder.glob("*-before-update.exe"):
        try:
            path.unlink()
        except OSError:
            pass  # still running, the next start removes it


updates = Updates()
