import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from plugin_check import check
from version import VERSION

APP_URL = "http://127.0.0.1:8765/"
SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
NAME, OLD_NAMES = "Awoovie", ("Pawcorn", "MediaServer")
EXE, SETUP = f"{NAME}.exe", f"{NAME}-Setup.exe"
# to use a newer one, change all three. The checksum is on its release page on GitHub
INNO = "6.7.3"
INNO_URL = (
    f"https://github.com/jrsoftware/issrc/releases/download/is-{INNO.replace('.', '_')}/innosetup-{INNO}.exe"
)
INNO_SHA256 = "9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732"
SERVER_FILES = ("caddy.exe", "cloudflared.exe", "config.yml", "Caddyfile")
OLD_FILES = (
    "app.py",
    "media.py",
    "login.py",
    "ui.html",
    "web.html",
    "login.html",
    "icon.svg",
    "build-exe.bat",
    "Start Media Server.bat",
    "MediaServer.spec",
    "MediaServer.exe",
    "Pawcorn.exe",
    "MediaServer for Friends.zip",
    "README.txt",
)


def ask_app(action=None, data=None):
    try:
        with urllib.request.urlopen(APP_URL, timeout=5) as response:
            page = response.read().decode("utf-8")
        token = re.search(r"data-token=\"([^\"]+)\"|'X-Token': '([^']+)'", page)
        if not token:
            return None
        headers = {"X-Token": token[1] or token[2]}
        request = urllib.request.Request(
            f"{APP_URL}api/{action or 'status'}", json.dumps(data or {}).encode(), headers
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def confirm_close(status):
    busy = [j for j in status["jobs"] if j["state"] in ("queued", "running")]
    if not busy:
        return
    print(f"\n{len(busy)} conversion(s) are not finished. They stop when the app is closed.")
    try:
        answer = input("Continue anyway? (y/n) ")
    except EOFError:
        answer = "y"
    if not answer.lower().startswith("y"):
        sys.exit("Nothing was changed.")


def stop_server():
    if os.name == "nt":
        for exe in ("caddy.exe", "cloudflared.exe"):
            subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, check=False)


def close_app(keep):
    # the web server stays when the new one starts it, so whoever is watching only has to wait a moment
    print(f"Closing {NAME}...")
    ask_app("quit", {"keep": keep})
    for _ in range(40):
        if not ask_app():
            return
        time.sleep(0.5)
    if os.name == "nt":
        for exe in (EXE, *[f"{old}.exe" for old in OLD_NAMES]):
            subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, check=False)
        stop_server()
        time.sleep(1)


def plugin_imports():
    # plugins are read from their files, so PyInstaller does not see by itself what they need
    names = set()
    for file in (SRC / "plugins").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module)
    # and what other people's plugins are likely to use
    names |= {"asyncio", "configparser", "csv", "decimal", "fractions", "gzip", "imaplib", "mimetypes"}
    names |= {"queue", "random", "smtplib", "sqlite3", "statistics", "string", "tarfile", "uuid", "wave"}
    options = [f"--hidden-import={name}" for name in sorted(names)]
    return options + [f"--collect-submodules={name}" for name in ("email", "html", "http", "urllib", "xml")]


def build(work):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onefile",
            "--noconsole",
            "--noconfirm",
            "--name",
            NAME,
            "--icon",
            str(SRC / "pages" / "shared" / "icon.ico"),
            "--add-data",
            f"{SRC / 'pages'}{os.pathsep}pages",
            "--add-data",
            f"{SRC / 'plugins'}{os.pathsep}plugins",
            *plugin_imports(),
            "--distpath",
            f"{work}/dist",
            "--workpath",
            f"{work}/build",
            "--specpath",
            str(work),
            str(SRC / "app.py"),
        ],
        check=True,
    )
    return next(Path(work, "dist").iterdir())


def inno_setup():
    # makes the installer. It is only unpacked into .tools, nothing gets installed on this PC
    folder = ROOT / ".tools" / f"innosetup-{INNO}"
    compiler = folder / "ISCC.exe"
    if compiler.is_file():
        return compiler
    print("Downloading Inno Setup, for making the installer...")
    with urllib.request.urlopen(INNO_URL, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != INNO_SHA256:
        raise RuntimeError("The Inno Setup download was damaged")
    folder.mkdir(parents=True, exist_ok=True)
    setup = folder / "download.exe"
    setup.write_bytes(data)
    try:
        options = ["/PORTABLE=1", "/CURRENTUSER", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
        subprocess.run([str(setup), *options, f"/DIR={folder}"], check=True, timeout=300)
    finally:
        setup.unlink(missing_ok=True)
    if not compiler.is_file():
        raise RuntimeError("Inno Setup could not be unpacked")
    return compiler


def make_setup(exe, out):
    # four numbers is all Windows takes: 1.2.0-beta.3 is 1.2.0.3
    numbers = (re.findall(r"\d+", VERSION) + ["0"] * 4)[:4]
    values = {"Version": VERSION, "Numbers": ".".join(numbers), "Exe": exe, "Out": out}
    options = [f"/D{name}={value}" for name, value in values.items()]
    subprocess.run([str(inno_setup()), "/Q", *options, str(SRC / "installer.iss")], check=True)
    return Path(out) / SETUP


def try_setup(exe, work):
    # the app itself is fine without it
    if os.name != "nt":
        return False
    try:
        shutil.move(str(make_setup(exe, Path(work) / "setup")), str(ROOT / SETUP))
        return True
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        (ROOT / SETUP).unlink(missing_ok=True)  # an old one could be taken for this version
        print(f"\n{SETUP} was not made: {error}")
        return False


def install(exe):
    new = ROOT / (exe.name + ".new")
    shutil.move(str(exe), str(new))
    for attempt in range(20):
        try:
            os.replace(new, ROOT / exe.name)
            return
        except PermissionError:
            if attempt == 19:
                raise SystemExit(f"{EXE} is still in use. Close it and run build.bat again.") from None
            time.sleep(0.5)


def refresh_icons():
    # windows keeps showing the old exe icon otherwise
    if os.name != "nt":
        return
    import ctypes

    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x1000, None, None)
    subprocess.run(["ie4uinit.exe", "-show"], check=False)


def tidy():
    old_data, data = ROOT / "dist" / "data", ROOT / "data"
    if old_data.is_dir() and not data.exists():
        shutil.move(str(old_data), str(data))
        print("Moved settings to", data)

    server = ROOT / "server"
    server.mkdir(exist_ok=True)
    for name in SERVER_FILES:
        if (ROOT / name).is_file() and not (server / name).exists():
            shutil.move(str(ROOT / name), str(server / name))

    for name in ("archive.py", "pages/ui.html"):
        (SRC / name).unlink(missing_ok=True)
    for name in OLD_FILES:
        (ROOT / name).unlink(missing_ok=True)
    shutil.rmtree(ROOT / "__pycache__", ignore_errors=True)
    for old in OLD_NAMES:
        shutil.rmtree(ROOT / "build" / old, ignore_errors=True)
        (ROOT / "dist" / f"{old}.exe").unlink(missing_ok=True)
    for name in ("build", "dist"):
        folder = ROOT / name
        if folder.is_dir():
            if any(folder.iterdir()):
                print("Left alone because it still has files in it:", folder)
            else:
                folder.rmdir()


def main():
    problems = check()
    if problems:
        sys.exit("The plugins do not fit the app anymore:\n" + "\n".join(problems))
    status = ask_app()
    if status:
        confirm_close(status)
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        if sys.version_info >= (3, 10)
        else tempfile.TemporaryDirectory()
    ) as work:
        exe = build(work)
        setup = try_setup(exe, work)
        # close it as late as possible so the website is only offline for a moment
        running = ask_app()
        serving = bool(running) and running["services"].get("caddy") == "running"
        if running:
            close_app(serving)
        try:
            install(exe)
        except BaseException:
            if serving:
                stop_server()  # nothing is behind it
            raise
    tidy()
    try:
        refresh_icons()
    except OSError:
        pass
    if running:
        print(f"\nDone. Starting {NAME} again.")
        command = [str(ROOT / EXE)]
        if serving:
            command.append("--start-server")
        quiet = subprocess.DEVNULL
        subprocess.Popen(command, cwd=ROOT, stdin=quiet, stdout=quiet, stderr=quiet)
    else:
        print("\nDone. Start", ROOT / EXE)
    if setup:
        print("To install it on another PC, use", ROOT / SETUP)
    elif os.name == "nt":
        sys.exit(2)  # build.bat stays open, so the reason can be read


if __name__ == "__main__":
    main()
