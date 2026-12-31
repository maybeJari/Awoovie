import os
import re
import secrets
import sys
import time
from collections import deque
from pathlib import Path

from version import VERSION
from video import media

FROZEN = getattr(sys, "frozen", False)
# the src folder, or where the exe unpacks the same files
SRC = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else SRC.parent
RESOURCES = SRC / "pages"
DATA = APP_DIR / "data"
SITE = DATA / "site"
CONTROL_PORT = int(os.environ.get("AWOOVIE_PORT", "8765"))
LOGIN_PORT, VERIFY_PORT = CONTROL_PORT + 1, CONTROL_PORT + 2
PROGRAMS = APP_DIR / "server"
TOKEN = secrets.token_urlsafe(24)
# phones and discord fetch these without signing in
PUBLIC_FILES = {
    "/embed.png": "image/png",
    "/apple-touch-icon.png": "image/png",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
    "/manifest.webmanifest": "application/manifest+json",
    # shows pdf files on devices that can't do it by themselves, by mozilla
    "/pdf.js": "text/javascript",
    "/pdf-worker.js": "text/javascript",
    "/jbig2.wasm": "application/wasm",
    "/openjpeg.wasm": "application/wasm",
    "/qcms_bg.wasm": "application/wasm",
}

DEFAULTS = {
    "site_name": "Awoovie",
    "setup_done": False,
    "source_dir": "",
    "media_dir": str(APP_DIR / "Media"),
    "caddy": str(PROGRAMS / "caddy.exe"),
    "cloudflared": str(PROGRAMS / "cloudflared.exe"),
    "tunnel_mode": "off",
    "tunnel_config": str(PROGRAMS / "config.yml"),
    "tunnel_name": "media-server",
    "public_url": "",
    "ffmpeg": "ffmpeg",
    "ffprobe": "ffprobe",
    "port": 8000,
    "username": "",
    "password_hash": "",
    "tmdb_key": "",
    "auto_convert": False,
    "show_pending": True,
    "premid": True,  # ?awoovie in the address of the website, PreMiD finds it by that
    "local_network": False,
    "website_mode": "local",
    "hosted_url": "",
    "ftp_host": "",
    "ftp_user": "",
    "ftp_password": "",
    "ftp_folder": "",
    "delete_days": 3,
    "settle_minutes": 5,
    "extensions": ".mkv,.avi,.ts,.mov,.mp4",
    "audio_language": "",
    "anime_audio": "ja",
    "korean_audio": "ko",
    "subtitle_language": "en",  # empty is what the browser of a visitor prefers
    "crf": 20,
    "preset": "veryfast",
    "max_mbps": 15,
    "use_gpu": True,
    "parallel": 2,
    "start_servers": True,
    "check_updates": True,
    "check_plugins": True,
    "install_updates": False,  # without asking, when nobody watches
    "install_plugins": False,
    "development_mode": False,  # pre-release plugins from the folder next to the app, not from GitHub
    "pre_releases": False,
}


# kinds: error, warning, done, work, watch, listen, read, people, server
# the noisy ones have their own list, so they can't push out the rest
logs, noise = deque(maxlen=300), deque(maxlen=500)


def log(text, kind="server", detail="", simple=True):
    # detail and entries that aren't simple only show in the detailed view
    entry = {"id": time.time_ns() // 1000, "time": time.time(), "kind": kind, "text": str(text)}
    (logs if simple else noise).append({**entry, "detail": str(detail).strip()[:1500], "simple": simple})


def clear_log():
    logs.clear()
    noise.clear()


def read_log(after):
    found = [e for e in [*logs, *noise] if e["id"] > after]
    return sorted(found, key=lambda e: e["id"])


DATA.mkdir(exist_ok=True)
if os.name != "nt":
    DATA.chmod(0o700)  # keys and passwords are in here
SITE.mkdir(exist_ok=True)
saved = media.read_json(DATA / "settings.json", {})
config = {**DEFAULTS, **saved}
if "check_plugins" not in saved:
    config["check_plugins"] = config["check_updates"]  # one switch did both before
# which plugins are on, and their settings: {"music": {"on": True, "settings": {"folder": "D:/Music"}}}
config.setdefault("plugins", {})
# plugins that got another id. The old one stays, for someone who goes back to an older version.
RENAMED = {"jellyfin": "other-servers"}
for old, new in RENAMED.items():
    if old in config["plugins"] and new not in config["plugins"]:
        config["plugins"][new] = {k: v for k, v in config["plugins"][old].items() if k != "updated"}
# older versions had these with the other settings
MOVED = {
    "music_dir": ("music", "folder"),
    "books_dir": ("books", "folder"),
    "convert_ahead": ("series", "convert_ahead"),
    "find_intros": ("series", "find_intros"),
    "open_links": ("vrchat", "open_links"),
    "transcode": ("converter", "live"),
    "max_streams": ("converter", "max_streams"),
    "show_external": ("external", None),
    "show_jellyfin": ("other-servers", None),
}
for old, (plugin, key) in MOVED.items():
    if old in config:
        value, place = config.pop(old), config["plugins"].setdefault(plugin, {})
        if key:
            place.setdefault("settings", {}).setdefault(key, value)
        else:
            place.setdefault("on", bool(value))


if saved.get("password_hash") and "tunnel_mode" not in saved:
    config.update(setup_done=True, tunnel_mode="named")


def save_config():
    media.write_json(DATA / "settings.json", config)


def find_server_files():
    moved = {}
    for key, name in (
        ("caddy", "caddy.exe"),
        ("cloudflared", "cloudflared.exe"),
        ("tunnel_config", "config.yml"),
    ):
        path = PROGRAMS / name
        if not Path(config[key]).is_file() and path.is_file():
            moved[key] = str(path)
    if moved:
        config.update(moved)
        save_config()


def import_old_password():
    # reuse the password hash from the old Caddyfile
    if config["password_hash"]:
        return
    old = Path(config["caddy"]).parent / "Caddyfile"
    try:
        m = re.search(r"^\s*(\S+)\s+(\$2[aby]\$\S+)\s*$", old.read_text("utf-8-sig"), re.M)
    except OSError:
        return
    if m:
        config.update(username=m[1], password_hash=m[2], setup_done=True, tunnel_mode="named")
        save_config()
