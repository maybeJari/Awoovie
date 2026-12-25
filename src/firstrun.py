import hashlib
import json
import re
import shutil
import urllib.request
import zipfile
from pathlib import Path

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


def download(name, folder, progress):
    repo, pattern, settings = PROGRAMS[name]
    with open_url(f"https://api.github.com/repos/{repo}/releases/latest") as response:
        assets = json.loads(response.read())["assets"]
    asset = next((a for a in assets if re.fullmatch(pattern, a["name"])), None)
    if not asset:
        raise RuntimeError(f"Could not find the {name} download")

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (asset["name"] + ".part")
    checksum, done = hashlib.sha256(), 0
    try:
        with open_url(asset["browser_download_url"]) as response, open(part, "wb") as f:
            while chunk := response.read(1 << 18):
                f.write(chunk)
                checksum.update(chunk)
                done += len(chunk)
                progress(done * 100 // max(asset["size"], 1))
        expected = (asset.get("digest") or "").removeprefix("sha256:")
        if done != asset["size"] or expected and checksum.hexdigest() != expected:
            raise RuntimeError(f"The {name} download was damaged. Try again.")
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
