import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from core import firstrun
from website import hosting
from video import media
from video.library import (
    changed,
    converter,
    delete_files,
    lookup,
    origins,
    posters,
    recent,
    refresh,
    scan,
    start_converting,
    title_info,
)
from core.pluginhost import ADDED, LOCAL, host
from core.pluginstore import store
from website.services import front, local_address, services, share_address, website
from core.settings import (
    DATA,
    DEFAULTS,
    FROZEN,
    PROGRAMS,
    SRC,
    clear_log,
    config,
    log,
    read_log,
    save_config,
)
from core.templates import publish
from core.progress import progress
from core.updates import updates
from website.web import (
    ADMIN_SETTINGS,
    accounts,
    jellyfin,
    places,
    sessions,
    sign_up,
    streams,
)

actions = {}


def action(run):
    # the pages call these by name, see api() at the end
    actions[run.__name__.strip("_")] = run
    return run


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAMES = ("Awoovie", "Pawcorn", "Media Server")  # the app was called the other two before


def old_startup_file():
    # older versions put a .cmd in the startup folder, which flashed a black window
    folder = Path(os.environ.get("APPDATA", str(DATA)))
    return folder / r"Microsoft\Windows\Start Menu\Programs\Startup\MediaServer.cmd"


def autostart():
    if os.name != "nt":
        return False
    import winreg

    for name in RUN_NAMES:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                if winreg.QueryValueEx(key, name)[0]:
                    return True
        except OSError:
            pass
    return old_startup_file().exists()


def set_autostart(enabled):
    if os.name != "nt":
        return
    import winreg

    if FROZEN:
        command = f'"{sys.executable}" --no-window'
    else:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        app = SRC / "app.py"
        command = f'"{pythonw}" "{app}" --no-window'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        for name in RUN_NAMES:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        if enabled:
            winreg.SetValueEx(key, RUN_NAMES[0], 0, winreg.REG_SZ, command)
    old_startup_file().unlink(missing_ok=True)


def list_folders(path, endings=()):
    found = shutil.which(path) if endings and path else None
    path = Path(found or path or "-")
    if not path.is_dir():
        path = path.parent if path.is_absolute() and path.parent.is_dir() else None
    if not path and os.name == "nt":
        drives = [f"{d}:\\" for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{d}:\\")]
        return {"path": "", "parent": "", "folders": drives, "files": []}
    path = (path or Path("/")).resolve()
    folders, files = [], []
    try:
        for p in path.iterdir():
            if p.is_dir():
                folders.append(str(p))
            elif p.suffix.lower() in endings:
                files.append(str(p))
    except OSError:
        pass
    parent = "" if path.parent == path else str(path.parent)
    return {
        "path": str(path),
        "parent": parent,
        "folders": sorted(folders, key=str.lower),
        "files": sorted(files, key=str.lower),
    }


setup_state = {"stage": "", "progress": 0, "error": "", "busy": False}


def check_setup(data):
    if not Path(data["source_dir"] or "-").is_dir():
        raise ValueError("Choose the folder where your movies and series are")
    if not data["media_dir"].strip():
        raise ValueError("Choose a folder for the converted videos")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", data["username"]):
        raise ValueError("Username may only contain letters, numbers, dot, dash and underscore")
    if len(data["new_password"]) < 8:
        raise ValueError("The password needs at least 8 characters")
    if data["tunnel_mode"] not in ("off", "quick"):
        raise ValueError("Choose who can open the website")


def run_setup(data):
    try:
        for name in firstrun.missing(config, data["tunnel_mode"]):
            setup_state.update(stage=f"Downloading {name}", progress=0)
            log(f"Downloading {name}")
            config.update(firstrun.download(name, PROGRAMS, lambda p: setup_state.update(progress=p)))
        setup_state.update(stage="Starting the Server", progress=100)
        save_settings({**data, "setup_done": True})
        services.start()
        for _ in range(40):
            if website():
                break
            time.sleep(0.5)
        setup_state.update(stage="Done")
    except Exception as error:
        log("Setup failed", "error", error)
        setup_state.update(error=str(error))
    finally:
        setup_state["busy"] = False


def hash_password(password, caddy):
    try:
        r = media.run([caddy, "hash-password"], input=(password + "\n").encode())
        hashed = "" if r.returncode else r.stdout.decode().strip()
    except OSError:
        hashed = ""
    if not hashed.startswith("$2"):
        raise RuntimeError("Caddy could not create the password hash. Check the Caddy path.")
    return hashed


def read_settings(data):
    # the settings in data, as what they should be. The config stays as it was when one of them is wrong
    found = {}
    for key, default in DEFAULTS.items():
        if key not in data or key == "password_hash":
            continue
        kind = type(default)
        try:
            found[key] = str(data[key]).strip() if kind is str else kind(data[key])
        except (TypeError, ValueError):
            raise ValueError("One of the numbers is empty or not a whole number") from None
    if "site_name" in found:
        found["site_name"] = found["site_name"][:40].strip() or DEFAULTS["site_name"]
    user = found.get("username", config["username"])
    if not re.fullmatch(r"[A-Za-z0-9._-]+", user):
        raise ValueError("Username may only contain letters, numbers, dot, dash and underscore")
    if accounts.exists(user):
        raise ValueError(f"{user} is already used by another account")
    return found


def save_settings(data):
    was_running, old_key = services.wanted, config["tmdb_key"]
    before = {
        k: config[k]
        for k in (
            "tunnel_mode",
            "media_dir",
            "source_dir",
            "extensions",
            "caddy",
            "cloudflared",
            "tunnel_config",
            "tunnel_name",
            "port",
            "local_network",
            "website_mode",
            "hosted_url",
            "public_url",
            "password_hash",
            "username",
        )
    }
    if not data.get("ftp_password"):
        data.pop("ftp_password", None)
    for key in ("hosted_url", "public_url"):
        if data.get(key):
            data[key] = data[key].strip().rstrip("/")
    new = read_settings(data)
    hosting.check({**config, **new})
    if data.get("new_password"):
        new["password_hash"] = hash_password(data["new_password"], new.get("caddy", config["caddy"]))
    config.update(new)
    save_config()
    publish()
    if any(config[k] != before[k] for k in ("username", "password_hash")):
        sessions.sign_out(before["username"])
        host.tell("account_renamed", before["username"], config["username"], everyone=True)
        places.rename_user(before["username"].lower(), config["username"].lower())
    hosting.upload_soon()
    if "autostart" in data:
        set_autostart(data["autostart"])
    if config["tmdb_key"] != old_key:
        posters.forget_misses()
    changed.set()
    lookup.set()
    hosting.look.set()
    if was_running and any(config[k] != v for k, v in before.items()):
        services.start()


@action
def status(data):
    return {
        "services": services.status(),
        "starting": services.starting,
        "wanted": services.wanted,
        "closing": progress.leaving(),
        "service_error": services.error,
        "jobs": [{**j, **title_info(j["path"])} for j in list(converter.jobs)],
        "public_url": front(),
        "share_url": share_address(),
        "hosting": hosting.state,
        "online": hosting.status(),
        "tunnel_mode": config["tunnel_mode"],
        "tray": os.name == "nt",
        "badges": host.badges(),
        "converting": host.value("converter", "button", False),
        "updates": len(updates.waiting()),
        "restarting": updates.restarting,
        "plugin_updates": len(store.waiting()),
    }


@action
def logs(data):
    return read_log(int(data.get("after", 0)))


@action
def logs_clear(data):
    clear_log()


# ---- files


@action
def sources(data):
    files = scan()
    for f in files:
        f["job"] = converter.state_of(f["path"])
        f.update(title_info(f["path"], f["name"]))
    return files


@action
def library(data):
    return [{**i, "original": os.path.isfile(origins.get(i["file"]) or "-")} for i in recent()[0]]


@action
def titles(data):
    # without the plugin nothing is sorted into anime, and there is nothing to choose
    anime = host.on("anime")
    chosen = {"sorts": bool(anime)}
    return [
        {**i, **chosen, "chosen": anime.choice(i["key"]) if anime else None}
        for part in recent()
        for i in part
    ]


@action
def folders(data):
    return list_folders(data.get("path", ""), tuple(data.get("endings", ())))


@action
def play(data):
    if data["path"] not in {f["path"] for f in scan()}:
        return
    if os.name == "nt":
        os.startfile(data["path"])
    else:
        subprocess.Popen(["xdg-open", data["path"]])


@action
def convert(data):
    start_converting(data["paths"], data.get("burn", ""))


@action
def cancel(data):
    converter.cancel(data["id"])


@action
def clear(data):
    converter.clear()


@action
def delete(data):
    delete_files(data["files"])


@action
def rename(data):
    items = [i for i in refresh()[0] if i["file"] in set(data["files"])]
    count, errors = media.rename_converted(config, items, origins)
    changed.set()
    log(f"Renamed {count} converted file(s)", "done")
    if errors:
        raise RuntimeError(f"Renamed {count}. " + " ".join(errors))
    return {"renamed": count}


@action
def add_subs(data):
    paths = {origins.get(i["file"]) for i in refresh()[0] if not i["subs"] and not i["burned"]}
    paths = [p for p in paths if p and os.path.isfile(p)]
    for path in paths:
        converter.add(path)
    return {"count": len(paths)}


@action
def poster_search(data):
    kind, title, _ = data["key"].split("|")
    return posters.search(data.get("query") or title, kind)


@action
def poster_set(data):
    posters.set_image(data["key"], data["url"])
    refresh()


@action
def poster_retry(data):
    posters.forget_misses()
    lookup.set()


@action
def anime_set(data):
    # true, false, or null to find it out again
    if not host.on("anime"):
        raise ValueError("The Anime plugin is turned off")
    host.on("anime").app("choose", data)


# ---- accounts


@action
def _accounts(data):
    owner = {"name": config["username"], "owner": True, "devices": sessions.count(config["username"])}
    owner["jellyfin"] = jellyfin_status(config["username"])
    return [owner] + [
        {
            "name": a["name"],
            "last": a["last"],
            "convert": bool(a.get("convert")),
            "devices": sessions.count(a["name"]),
            "jellyfin": jellyfin_status(a["name"]),
        }
        for _, a in sorted(accounts.items.items())
    ]


def jellyfin_status(user):
    return jellyfin().status_of(user) if jellyfin() else {"count": 0, "online": 0, "checking": False}


@action
def account_add(data):
    user = data["name"].strip()
    if user.lower() == config["username"].lower():
        raise ValueError(f"There is already an account called {user}")
    if data.get("from_hosting") and data.get("invite"):
        return sign_up(data["invite"], user, secret=scrambled(data))
    accounts.add(user, data.get("password", ""), scrambled(data))
    hosting.upload_soon()
    log(f"Added account {user}", "people")


@action
def account_convert(data):
    accounts.set_convert(data["name"], data["allowed"])


@action
def account_password(data):
    known_account(data["name"])
    accounts.set_password(data["name"], data.get("password", ""), scrambled(data))
    account_signout(data)


@action
def account_remove(data):
    user = known_account(data["name"])
    accounts.remove(user)
    host.tell("account_removed", user, everyone=True)
    places.remove_user(user.lower())
    log(f"Removed account {user}", "people")
    account_signout(data)


@action
def account_signout(data):
    sessions.sign_out(data["name"])
    hosting.upload_soon()


def scrambled(data):
    # only changes from the hosted admin page have this
    parts = {k: data[k] for k in ("salt", "rounds", "hash")} if data.get("from_hosting") else None
    if parts and not (
        re.fullmatch(r"[0-9a-f]{32}", parts["salt"]) and re.fullmatch(r"[0-9a-f]{64}", parts["hash"])
    ):
        raise ValueError("This password could not be read")
    return parts


def known_account(user):
    if not accounts.exists(user):
        raise ValueError("That account no longer exists")
    return user


@action
def _jellyfins(data):
    return jellyfin().app("servers", data) if jellyfin() else {"checking": False, "servers": []}


# ---- plugins


def from_website(data):
    # plugins can run anything on this pc, so the website only gets to the ones that came with the app
    away = bool(data.get("remote") or data.get("from_hosting"))
    if away and data.get("id") and not host.entry(data["id"]).bundled:
        raise ValueError("Plugins that were added can only be changed in the app on the PC")
    return away


def plugins_changed():
    publish()
    hosting.upload_soon()
    changed.set()
    lookup.set()
    if services.outdated():
        services.renew()


@action
def _plugins(data):
    away = from_website(data)
    # added ones are not shown to the website with what is in their settings
    found = [p for p in host.overview(careful=away) if p["bundled"] or not away]
    for plugin in found:
        plugin["new"] = store.newer(plugin["id"])
        plugin["has_early"] = store.has_early(plugin["id"])
        plugin["early_version"] = store.early_version(plugin["id"])
        plugin["problem"] = store.errors.get(plugin["id"], "")
    return {
        "plugins": found,
        "strange": [] if away else host.strange,
        "folder": "" if away else str(ADDED),
        "check": config["check_plugins"],
        "install": config["install_plugins"],
    }


@action
def plugin_toggle(data):
    from_website(data)
    host.toggle(data["id"], bool(data["on"]))
    plugins_changed()


@action
def plugin_save(data):
    host.save(data["id"], dict(data["settings"]), careful=from_website(data))
    plugins_changed()


@action
def plugin_ask(data):
    from_website(data)
    plugin = host.on(data["id"])
    if not plugin:
        raise ValueError("This plugin is turned off")
    return plugin.app(str(data["do"]), data.get("data") or {})


# the ones below get code from the internet or from a folder, never let the website near them


@action
def plugin_add(data):
    return {"id": store.add(str(data["link"]).strip())}


@action
def plugin_add_local(data):
    store.add_local(str(data["id"]))


@action
def plugin_early(data):
    return {"plugins": store.early()}


@action
def plugin_zip(data):
    return {"id": store.add_zip(str(data["zip"]))}


@action
def plugin_update(data):
    store.update(data["id"])
    plugins_changed()


@action
def plugin_choose(data):
    entry = store.choose(data["id"], bool(data["early"]))
    plugins_changed()
    return {"version": entry.about["version"], "early": entry.early}


@action
def plugin_remove(data):
    store.remove(data["id"])
    plugins_changed()


@action
def plugin_check(data):
    store.check()


@action
def plugin_reload(data):
    # someone who makes a plugin has changed its files, or put a new one in the folder
    host.reload()
    plugins_changed()


@action
def plugin_folder(data):
    ADDED.mkdir(exist_ok=True)
    if os.name == "nt":
        os.startfile(ADDED)
    else:
        subprocess.Popen(["xdg-open", str(ADDED)])


# ---- the app itself


@action
def settings(data):
    shown = {k: v for k, v in config.items() if k not in ("password_hash", "ftp_password", "plugins")}
    return {
        **shown,
        "has_password": bool(config["password_hash"]),
        "autostart": autostart(),
        "local_address": local_address(),
        "can_develop": LOCAL.is_dir(),
    }


@action
def save(data):
    before, developing = config["pre_releases"], config["development_mode"]
    save_settings(data)
    if config["development_mode"] != developing:
        host.reload()  # the pre-release plugins come from somewhere else now
        plugins_changed()
    if config["pre_releases"] != before and config["check_updates"]:
        updates.check()


@action
def _setup_state(data):
    paths = {k: config[k] for k in ("source_dir", "media_dir")}
    return {**setup_state, **paths, "needed": not config["setup_done"], "address": website()}


@action
def setup(data):
    check_setup(data)
    if not setup_state["busy"]:
        setup_state.update(stage="", progress=0, error="", busy=True)
        threading.Thread(target=run_setup, args=(data,), daemon=True).start()


@action
def site_zip(data):
    return {"path": hosting.save_zip()}


@action
def site_upload(data):
    hosting.upload(force=True)
    return hosting.state


@action
def _updates(data):
    if data.get("now"):
        updates.check()
    elif data.get("opened"):
        updates.opened()
    return updates.overview()


@action
def update(data):
    updates.install(data["names"])


@action
def open_site(data):
    # a link in the window of the app would open in Edge, this takes the browser people chose
    if not front():
        raise ValueError("The website has no address yet. Start the server first.")
    webbrowser.open(front())


@action
def open_link(data):
    # only web addresses, Windows would run a file
    if not re.fullmatch(r"https?://[\w.-]+(:\d+)?([/?#][^\s\"<>\\]*)?", data["url"]):
        raise ValueError("This link can't be opened")
    webbrowser.open(data["url"])


@action
def start(data):
    services.start()


@action
def stop(data):
    services.stop()
    log("Server stopped", "warning")


# what the hosted admin page can do while this pc is off
OFFLINE_ACTIONS = {
    "account_add",
    "account_password",
    "account_convert",
    "account_remove",
    "account_signout",
    "save",
    "delete",
    "anime_set",
    "poster_set",
    "plugin_toggle",
    "plugin_save",
}


def make_change(name, data):
    if name not in OFFLINE_ACTIONS:
        return
    if name == "save":
        data = {k: v for k, v in data.items() if k in ADMIN_SETTINGS}
    try:
        api(name, {**data, "from_hosting": True})
    except Exception as error:
        log(f"A change from the hosted admin page did not work: {error}", "warning", name)


def for_hosting():
    # no sizes of titles here, a file that is still downloading would change them all the time
    about = ("key", "title", "year", "season", "episode", "file", "subs", "burned", "converted")
    converted = [{k: i[k] for k in (*about, "size", "original")} | {"poster": None} for i in library({})]
    found = [{k: i[k] for k in (*about, "chosen", "sorts")} | {"poster": None} for i in titles({})]
    return {
        "settings": {k: config[k] for k in sorted(ADMIN_SETTINGS)},
        "titles": sorted(found, key=lambda i: (i["key"], i["file"])),
        "library": converted,
        "plugins": _plugins({"remote": True}),
    }


hosting.make_change, hosting.control = make_change, for_hosting


def close_everything(keep=False):
    # keep is for when it starts again right away: the web server stays and lets visitors wait
    progress.closing("Stopping Videos", 10)
    host.stop()
    streams.close_all()
    progress.closing("Stopping Conversions", 30)
    converter.cancel_all()
    progress.closing("Stopping the Website", 50)
    if keep:
        services.hand_over()
    else:
        services.stop()


def api(name, data):
    if name not in actions:
        raise ValueError("Unknown action")
    result = actions[name](data)
    return {"ok": True} if result is None else result
