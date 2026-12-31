import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from website import hosting
from website import login
from core.actions import action, api, autostart, close_everything, plugins_changed, set_autostart
from video.library import background, converter, details, report_gpu, tidy, watch_downloads
from core.pluginhost import host
from core.progress import progress
from website.services import front, services, watchdog
from core.settings import (
    APP_DIR,
    CONTROL_PORT,
    LOGIN_PORT,
    PROGRAMS,
    RESOURCES,
    SITE,
    TOKEN,
    VERIFY_PORT,
    VERSION,
    config,
    find_server_files,
    import_old_password,
    log,
)
from core.templates import control_page, publish, start_page
from core.tray import MF_CHECKED, MF_GRAYED, Tray
from core.updates import clean_environment, remove_old, swap, tell_windows, updates
from website.web import WebActions, accounts, links, look_for_intros, sessions, streams, viewers

# the titles pages/app/app.js gives the window
OPEN, CLOSING = "Awoovie App", "Awoovie is closing"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # pythonw has no console

    def _send(self, code, body, content_type="application/json", cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def _local(self):
        # block dns rebinding
        return self.headers.get("Host") in (f"127.0.0.1:{CONTROL_PORT}", f"localhost:{CONTROL_PORT}")

    def do_GET(self):
        if not self._local():
            return self._send(404, b"{}")
        poster = re.fullmatch(r"/posters/([0-9a-f]{16}\.(jpg|png|webp))", self.path)
        if poster and (SITE / "posters" / poster[1]).is_file():
            return self._send(
                200,
                (SITE / "posters" / poster[1]).read_bytes(),
                "image/" + poster[2].replace("jpg", "jpeg"),
                "private, max-age=86400",
            )
        if self.path == "/progress":
            return self._send(200, json.dumps(progress.overview()).encode())
        if self.path != "/":
            return self._send(404, b"{}")
        if progress.phase == "starting":
            return self._send(200, start_page().encode(), "text/html")
        self._send(200, control_page(remote=False).encode(), "text/html")

    def do_POST(self):
        if not self._local() or not secrets.compare_digest(
            self.headers.get("X-Token", "").encode(), TOKEN.encode()
        ):
            return self._send(403, b'{"error":"Reload the window"}')
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            result = api(self.path.removeprefix("/api/"), data)
            self._send(200, json.dumps(result).encode())
        except Exception as error:
            log(error, "error", f"{type(error).__name__} in {self.path}")
            self._send(400, json.dumps({"error": str(error)}).encode())


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def find_window(wanted):
    # exact match so normal browser windows stay out of it
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    found = []

    def check(window, _):
        title = ctypes.create_unicode_buffer(100)
        user32.GetWindowTextW(window, title, 100)
        if title.value == wanted:
            found.append(window)
        return True

    user32.EnumWindows(callback(check), 0)
    return found[0] if found else None


def close_window():
    window = find_window(CLOSING)
    if window:
        import ctypes
        from ctypes import wintypes

        post = ctypes.WinDLL("user32").PostMessageW
        post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        post(window, 0x0010, 0, 0)  # WM_CLOSE


def bring_to_front():
    window = find_window(OPEN)
    if not window:
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    for function in (user32.IsIconic, user32.SetForegroundWindow):
        function.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # SW_RESTORE
    user32.SetForegroundWindow(window)
    return True


def shut_down():
    try:
        close_window()
    finally:
        server.shutdown()


@action
def quit(data):
    # the window follows it with /progress
    if progress.close():
        threading.Thread(target=close_app, args=(data.get("keep") is True,), daemon=True).start()


def close_app(keep):
    window = find_window(OPEN) or find_window(CLOSING)
    try:
        close_everything(keep)
    finally:
        progress.closed()
        # time for the window to notice and say goodbye
        if window and progress.seen.wait(3):
            time.sleep(1.6)
        else:
            time.sleep(0.4)
        shut_down()


def restart(exe, fresh):
    # the new version waits until this one has closed, the window opens the page again by itself
    running = services.wanted
    close_everything(keep=running)
    try:
        swap(fresh, exe)
    except OSError:
        host.start()
        if running:
            services.start()
        raise
    command = [str(exe), "--updated", "--no-window", *(["--start-server"] if running else [])]
    quiet = subprocess.DEVNULL
    subprocess.Popen(
        command, cwd=exe.parent, env=clean_environment(), stdin=quiet, stdout=quiet, stderr=quiet
    )
    threading.Timer(0.7, server.shutdown).start()


def quiet():
    # a good moment for updates that nobody pressed a button for
    return not (viewers.items or streams.busy() or converter.busy())


def tell_updates(names):
    log("Updates are available: " + ", ".join(names))
    tray.tell("Updates are available", ", ".join(names) + ". Open the app to install them.")


@action
def hide(data):
    # the window goes away, the server and the icon next to the clock stay
    hide.pressed = time.monotonic()
    threading.Timer(0.4, close_window).start()
    if not hide.told:
        hide.told = True
        tray.tell("Awoovie is still running", "Click this icon to open it again.")


hide.told, hide.pressed = False, -60


def watch_window():
    # closing the window quits the app, unless Hide to Tray closed it
    seen, missing = False, 0
    while True:
        time.sleep(1)
        if find_window(OPEN) or find_window(CLOSING):
            seen, missing = True, 0
        elif seen:
            missing += 1  # reloading the page may lose the title for a moment
            if missing == 2:
                seen = False
                if time.monotonic() - hide.pressed > 5:
                    return api("quit", {})


def tray_menu():
    running = services.status().get("caddy") == "running"
    starts = autostart()
    return [
        ("Open Awoovie", open_window, 0),
        ("Open Website", lambda: webbrowser.open(front()), 0 if running and front() else MF_GRAYED),
        ("", None, 0),
        ("Stop Server", lambda: api("stop", {}), 0) if running else ("Start Server", services.start, 0),
        ("Start with Windows", lambda: set_autostart(not starts), MF_CHECKED if starts else 0),
        ("", None, 0),
        ("Quit", lambda: api("quit", {}), 0),
    ]


@contextmanager
def one_at_a_time():
    # also counts for an Awoovie.exe that was started again, it only opens the window of this one
    if os.name != "nt":
        yield
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.ReleaseMutex.argtypes = kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    mutex = kernel32.CreateMutexW(None, False, f"Local\\AwoovieWindow{CONTROL_PORT}")
    kernel32.WaitForSingleObject(mutex, 15000)
    try:
        yield
    finally:
        kernel32.ReleaseMutex(mutex)
        kernel32.CloseHandle(mutex)


def open_window():
    with one_at_a_time():
        if bring_to_front() or not _new_window():
            return
        # it has no title at first, someone who clicks again would get a second one
        for _ in range(100):
            if find_window(OPEN):
                return
            time.sleep(0.1)


def _new_window():
    # false when it is a tab in a browser, those can't be found again
    url = f"http://127.0.0.1:{CONTROL_PORT}/"
    for root in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        edge = Path(os.environ.get(root, "")) / r"Microsoft\Edge\Application\msedge.exe"
        if os.name == "nt" and edge.is_file():
            subprocess.Popen([str(edge), f"--app={url}", "--window-size=1100,800"])
            return True
    webbrowser.open(url)
    return False


def still_closing():
    # whether the Awoovie that has the port is on its way out
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CONTROL_PORT}/progress", timeout=5) as response:
            return json.loads(response.read())["phase"] in ("closing", "closed")
    except (OSError, ValueError, KeyError):
        return False


def quit_running():
    # for the installer. True when no Awoovie is running anymore, also asks versions before this one
    address, asked = f"http://127.0.0.1:{CONTROL_PORT}/", False
    for _ in range(60):
        try:
            with urllib.request.urlopen(address, timeout=5) as response:
                token = re.search(r'data-token="([^"]+)"', response.read().decode("utf-8", "replace"))
            if token and not asked:
                request = urllib.request.Request(address + "api/quit", b"{}", {"X-Token": token[1]})
                urllib.request.urlopen(request, timeout=30).close()
                asked = True
        except OSError:
            if asked:
                time.sleep(2)  # its files are in use a little longer
            return True
        time.sleep(0.5)
    return False


def make_server(tries):
    for left in reversed(range(tries)):
        try:
            return Server(("127.0.0.1", CONTROL_PORT), Handler)
        except OSError:
            if left:
                time.sleep(0.5)
    return None


if __name__ == "__main__":
    if "--check" in sys.argv:  # from the version before this one, see updates.py
        sys.exit(sys.argv[-1] != VERSION)
    if "--quit" in sys.argv:
        sys.exit(not quit_running())
    show, updated = "--no-window" not in sys.argv, "--updated" in sys.argv
    server = make_server(120 if updated else 1)
    if not server and show and still_closing():
        server = make_server(120)
    if not server:  # already running
        if show:
            open_window()
        sys.exit()
    # the window opens right away and shows how far the rest is
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    if show:
        threading.Thread(target=open_window, daemon=True).start()
    if os.name == "nt":
        threading.Thread(target=watch_window, daemon=True).start()
    progress.starting("Loading Plugins", 10)
    host.load()
    find_server_files()
    import_old_password()
    progress.starting("Starting Plugins", 25)
    host.start()
    # only now, the web server lets visitors wait until this answers
    progress.starting("Preparing the Sign-In", 45)
    try:
        login_server = Server(
            ("127.0.0.1", LOGIN_PORT),
            login.make_handler(sessions, accounts, WebActions(api), links, VERIFY_PORT, log),
        )
        threading.Thread(target=login_server.serve_forever, daemon=True).start()
    except OSError as error:
        log(f"The sign-in page could not start on port {LOGIN_PORT}", "error", error)
    if autostart():
        set_autostart(True)  # the exe may have moved
    tray = Tray("Awoovie", RESOURCES / "shared" / "icon.ico", open_window, tray_menu, log)
    tray.start()
    updates.restart, updates.found = restart, tell_updates
    updates.quiet, updates.plugins_changed = quiet, plugins_changed
    remove_old(PROGRAMS)
    cleaning = threading.Timer(20, remove_old, (APP_DIR,))  # the old one may still be closing
    cleaning.daemon = True  # or quitting waits for it
    cleaning.start()
    if updated:
        log(f"Awoovie was updated to {VERSION}", "done")
        tell_windows()
    progress.starting("Preparing the Website", 55)
    publish()
    progress.starting("Tidying Up", 65)
    tidy()
    threading.Thread(target=hosting.keep_current, daemon=True).start()
    threading.Thread(target=hosting.watch_online, daemon=True).start()
    threading.Thread(target=background, daemon=True).start()
    threading.Thread(target=details, daemon=True).start()
    threading.Thread(target=watch_downloads, daemon=True).start()
    threading.Thread(target=look_for_intros, daemon=True).start()
    threading.Thread(target=report_gpu, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=updates.watch, daemon=True).start()
    wanted = (config["start_servers"] or "--start-server" in sys.argv) and config["setup_done"]
    if wanted and not progress.leaving():
        try:
            services.start()
        except Exception as error:
            log(f"Server not started: {error}", "error")
    progress.ready()
    try:
        while serving.is_alive():
            serving.join(1)
    finally:
        tray.stop()
        close_everything()
