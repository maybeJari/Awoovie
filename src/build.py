import ast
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

APP_URL = "http://127.0.0.1:8765/"
SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
NAME, OLD_NAMES = "Awoovie", ("Pawcorn", "MediaServer")
EXE = f"{NAME}.exe"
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


def ask_app(action=None):
    try:
        with urllib.request.urlopen(APP_URL, timeout=5) as response:
            page = response.read().decode("utf-8")
        token = re.search(r"data-token=\"([^\"]+)\"|'X-Token': '([^']+)'", page)
        if not token:
            return None
        headers = {"X-Token": token[1] or token[2]}
        request = urllib.request.Request(f"{APP_URL}api/{action or 'status'}", b"{}", headers)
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


def close_app():
    print(f"Closing {NAME}...")
    ask_app("quit")
    for _ in range(40):
        if not ask_app():
            return
        time.sleep(0.5)
    if os.name == "nt":
        for exe in (EXE, *[f"{old}.exe" for old in OLD_NAMES], "caddy.exe", "cloudflared.exe"):
            subprocess.run(["taskkill", "/f", "/im", exe], capture_output=True, check=False)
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
    status = ask_app()
    if status:
        confirm_close(status)
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        if sys.version_info >= (3, 10)
        else tempfile.TemporaryDirectory()
    ) as work:
        exe = build(work)
        # close it as late as possible so the website is only offline for a moment
        running = ask_app()
        if running:
            close_app()
        install(exe)
    tidy()
    try:
        refresh_icons()
    except OSError:
        pass
    if running:
        print(f"\nDone. Starting {NAME} again.")
        command = [str(ROOT / EXE)]
        if running["services"].get("caddy") == "running":
            command.append("--start-server")
        quiet = subprocess.DEVNULL
        subprocess.Popen(command, cwd=ROOT, stdin=quiet, stdout=quiet, stderr=quiet)
    else:
        print("\nDone. Start", ROOT / EXE)


if __name__ == "__main__":
    main()
