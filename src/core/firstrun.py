import hashlib
import json
import re
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

GITHUB = "https://api.github.com"
# github repo, file to download, {setting: program inside it}
PROGRAMS = {
    "Caddy": ("caddyserver/caddy", r"caddy_[\d.]+_windows_amd64\.zip", {"caddy": "caddy.exe"}),
    "Cloudflare": (
        "cloudflare/cloudflared",
        r"cloudflared-windows-amd64\.exe",
        {"cloudflared": "cloudflared.exe"},
    ),
    "FFmpeg": (
        "BtbN/FFmpeg-Builds",
        r"ffmpeg-master-latest-win64-gpl\.zip",
        {"ffmpeg": "ffmpeg.exe", "ffprobe": "ffprobe.exe"},
    ),
}


def missing(config, tunnel):
    names = []
    for name, (_, _, settings) in PROGRAMS.items():
        if name == "Cloudflare" and tunnel == "off":
            continue
        if not all(shutil.which(config[key]) for key in settings):
            names.append(name)
    return names


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Awoovie"})
    return urllib.request.urlopen(request, timeout=30)


class LimitReached(RuntimeError):
    # GitHub answers 60 times an hour, everything on the same internet connection counts together
    def __init__(self, until):
        # to the next whole minute, or it would be a little too early
        clock = time.strftime("%H:%M", time.localtime(until + 59))
        super().__init__(f"GitHub's limit is reached, try again at {clock}")
        self.until = until


def ask_github(path):
    try:
        with open_url(GITHUB + path) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code in (403, 429) and error.headers.get("X-RateLimit-Remaining") == "0":
            raise LimitReached(int(error.headers.get("X-RateLimit-Reset") or time.time() + 3600)) from None
        raise


def newest(name, repo, pattern, order=None):
    # github leaves pre-releases out of latest. With order they count too, it gets the tag and sorts them
    answer = ask_github(f"/repos/{repo}/releases" + ("?per_page=30" if order else "/latest"))
    releases = sorted(answer, key=lambda r: order(r["tag_name"]), reverse=True) if order else [answer]
    for release in releases:
        asset = next((a for a in release["assets"] if re.fullmatch(pattern, a["name"])), None)
        if asset and not release["draft"]:
            return release, asset
    raise RuntimeError(f"Could not find the {name} download")


def fetch(name, asset, path, progress):
    checksum, done = hashlib.sha256(), 0
    with open_url(asset["browser_download_url"]) as response, open(path, "wb") as f:
        while chunk := response.read(1 << 18):
            f.write(chunk)
            checksum.update(chunk)
            done += len(chunk)
            progress(done * 100 // max(asset["size"], 1))
    expected = (asset.get("digest") or "").removeprefix("sha256:")
    if done != asset["size"] or expected and checksum.hexdigest() != expected:
        raise RuntimeError(f"The {name} download was damaged. Try again")


def download(name, folder, progress):
    repo, pattern, settings = PROGRAMS[name]
    _, asset = newest(name, repo, pattern)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (asset["name"] + ".part")
    try:
        fetch(name, asset, part, progress)
        return unpack(part, folder, settings, asset["name"].endswith(".zip"))
    finally:
        part.unlink(missing_ok=True)


def unpack(part, folder, settings, zipped):
    if not zipped:
        ((key, program),) = settings.items()
        part.replace(folder / program)
        return {key: str(folder / program)}
    found = {}
    with zipfile.ZipFile(part) as z:
        for key, program in settings.items():
            member = next(n for n in z.namelist() if n.rpartition("/")[2] == program)
            with z.open(member) as source, open(folder / program, "wb") as target:
                shutil.copyfileobj(source, target)
            found[key] = str(folder / program)
    return found
