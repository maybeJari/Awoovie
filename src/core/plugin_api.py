# Everything plugins may use from the app. They import from here and from nowhere else, so the rest of the
# app can be changed freely. What is in here stays: never rename or remove something, and only add
# arguments that can be left out. plugin_check.py looks after that. See docs/plugins.md
import re
import time

from core.pluginhost import Offline, Pass, Plugin, Redirect, Reply, Request, asking, host
from core.settings import DATA, LOGIN_PORT, SITE, config
from video import library, media
from video.intros import NAMES
from video.library import posters
from video.posters import plain
from video.streams import NOTHING, Busy
from website import hosting, services, web

__all__ = [
    "DATA",
    "SITE",
    "Busy",
    "Offline",
    "Pass",
    "Plugin",
    "Redirect",
    "Reply",
    "Request",
    "account_names",
    "app_key",
    "app_key_fits",
    "app_setting",
    "codec_name",
    "converts_live",
    "ffmpeg",
    "file_id",
    "file_link",
    "find_original",
    "has_hosting",
    "home_address",
    "hosted_link",
    "hosting_sign",
    "is_intro",
    "lang_code",
    "languages_of",
    "library_items",
    "mark_opened",
    "original_of",
    "own_link",
    "path_of",
    "plain",
    "plays_directly",
    "playlist_of",
    "poster_file",
    "posters",
    "probe",
    "read_json",
    "refresh_library",
    "resolution",
    "run",
    "server_address",
    "share_address",
    "shown",
    "stream_piece",
    "upload_soon",
    "video_link",
    "visitor",
    "website_address",
    "write_json",
]

# ---- files and programs


def read_json(file, otherwise):
    return media.read_json(file, otherwise)


def write_json(file, data):
    media.write_json(file, data)


def file_id(text):
    # 16 letters and numbers that stand for a path or a name
    return media.file_id(text)


def run(args):
    # a program without a window, returns what subprocess.run does
    return media.run(args)


def ffmpeg(args):
    return media.run([config["ffmpeg"], *args])


def probe(path):
    # what ffprobe says about a file
    return media.probe(dict(config), path)


def app_setting(key):
    # one from the Settings page
    return config[key]


# ---- the library


def library_items():
    # two lists: the converted files, and the ones that are not
    return library.recent()


def refresh_library():
    library.refresh()


def shown(item):
    # whether a plugin for movies, series or anime shows it
    return library.shown(item)


def path_of(item):
    # where the file itself is, empty when it is gone
    if item["converted"]:
        return str(media.find_file(config["media_dir"], item["file"]) or "")
    return find_original(item["url"])


def original_of(item):
    # what a converted file was made from
    return library.origins.get(item["file"]) if item["converted"] else find_original(item["url"])


def find_original(wanted):
    return library.origins.by_id(wanted, config["source_dir"])


def mark_opened(item):
    # so it is not deleted as something nobody watches
    if item["converted"]:
        library.mark_opened(item["file"])


def poster_file(name):
    # a picture from our own posters, empty when there is no such one
    if not re.fullmatch(r"[0-9a-f]{16}\.(jpg|png|webp)", name):
        return b""
    try:
        return (SITE / "posters" / name).read_bytes()
    except OSError:
        return b""


def plays_directly(item):
    # every player can show it, nothing has to be converted
    return media.plays_directly(item)


def lang_code(text):
    return media.lang_code(text)


def codec_name(codec):
    return media.CODEC_NAMES.get(codec, codec)


def resolution(size):
    return media.resolution(size)


def is_intro(name):
    # whether a chapter with this name is an intro
    return bool(NAMES.match(name))


# ---- people, and the addresses they use


def account_names():
    # as they were typed, the owner first
    names = [config["username"], *(a["name"] for _, a in sorted(web.accounts.items.items()))]
    return [n for n in names if n]


def app_key(user):
    # a password for programs that can't use the sign-in page. It changes with the real one.
    return web.links.iptv_key(user)


def app_key_fits(user, key):
    return web.links.iptv_valid(user, key)


def website_address():
    return services.website()


def share_address():
    return services.share_address()


def home_address():
    return services.local_address()


def server_address():
    # for programs on this pc, like ffmpeg
    return f"http://127.0.0.1:{LOGIN_PORT}"


def has_hosting():
    return hosting.hosted()


def upload_soon():
    # something the hosted website shows has changed
    hosting.upload_soon()


# ---- links that work without signing in


def file_link(item):
    # to a converted file
    return library.with_key(item["url"])


def video_link(wanted, user, plugin):
    # to an original or a shared video. It stops when the plugin is turned off
    return web.make_link(wanted, user, plugin.id)


def own_link(wanted, user, plugin, name):
    # one that stream() of the plugin answers. wanted is 16 letters and numbers, see file_id()
    return web.links.stream(wanted, user, name, f"{plugin.id}/own")


def hosted_link(server, wanted, user, kind):
    # one the hosted website answers by itself, empty when it can't
    return hosting.play_link(server, wanted, user, kind)


def hosting_sign(text):
    # for what the hosted website and this pc tell each other, empty without one
    return hosting.sign(text) if hosting.hosted() else ""


def visitor():
    # stands for the address of whoever this request is from, empty when nobody asked for it
    ip = getattr(asking, "ip", "")
    return file_id(ip) if ip else ""


# ---- converting while it plays


def converts_live():
    return web.live()


def languages_of(path):
    # what there is to choose from: {"audio": ["ja", "en"], "subtitles": ["en"]}, "und" is an unknown one
    return web.streams.languages(path)


def playlist_of(files, viewer, audio="", subtitles=""):
    # several videos after each other, from (path, what the names of their pieces start with)
    return web.streams.playlist_of(files, viewer, (audio, subtitles))


def stream_piece(path, viewer, number, original="", wait=25, audio="", subtitles=""):
    # one piece for a playlist. The original is for getting the episodes after it ready. Audio and subtitles
    # are languages, the subtitles are drawn into the picture and can also be "off"
    web.watching(original or path)
    # others may still be at the end of the video before, players have enough to wait for them
    end = time.time() + wait
    while True:
        try:
            stream = web.streams.get(path, "ts", viewer, number, (audio, subtitles))
            break
        except Busy:
            if time.time() > end:
                raise
            time.sleep(1)
    data = stream.part(number)
    if stream.failed:
        raise RuntimeError("This video could not be played")
    return data or NOTHING
