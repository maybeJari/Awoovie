import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

from website import hosting
from video import media
from core.pluginhost import host
from core.progress import progress
from core.settings import (
    CONTROL_PORT,
    DATA,
    LOGIN_PORT,
    PUBLIC_FILES,
    SITE,
    VERIFY_PORT,
    config,
    log,
)


def local_address():
    if not config["local_network"]:
        return ""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing, only picks the network card
            return f"http://{s.getsockname()[0]}:{int(config['port'])}"
        except OSError:
            return ""


def path(value):
    return '"' + str(Path(value).resolve()).replace("\\", "/") + '"'


def plugin_routes():
    # the folders plugins send files from, only files of the types they name
    text = ""
    for route in host.routes():
        if not route["folder"]:
            continue
        shut = [t for t in route["types"] if t not in route["open"]]
        safe = f"""
                @shut path {" ".join("*" + t for t in shut)}
                header @shut Content-Security-Policy "sandbox; default-src 'none'\""""
        text += f"""
        handle_path /{route["at"]}/* {{
            route {{
                @file path {" ".join("*" + t for t in route["types"])}{safe if shut else ""}
                file_server @file {{
                    root {path(route["folder"])}
                }}
                respond 404
            }}
        }}"""
    return text


def to_app():
    # while the app starts again, requests wait here instead of failing
    return f"""127.0.0.1:{LOGIN_PORT} {{
            lb_try_duration 60s
            lb_try_interval 250ms"""


def caddyfile():
    types = " ".join(
        "*" + e.strip().lower() for e in config["extensions"].split(",") if re.fullmatch(r"\s*\.\w+\s*", e)
    )
    # the hosted website may use the sign-in, any other site only gets the open links
    site = config["hosted_url"].rstrip("/").lower() if hosting.hosted() else "https://none.invalid"
    listen = "0.0.0.0" if config["local_network"] else "127.0.0.1"
    # apps can't use the login page, these have a key in the address
    outside = " ".join(host.outside())
    return f"""{{
    admin off
}}

http://:{int(config['port'])} {{
    bind {listen}
    @site header Origin "{site}"
    header @site {{
        Access-Control-Allow-Origin "{site}"
        Access-Control-Allow-Credentials "true"
        Access-Control-Allow-Methods "GET, HEAD, POST, OPTIONS"
        Access-Control-Allow-Headers "Range, X-Media, Content-Type"
        Access-Control-Expose-Headers "Content-Length, Content-Range, Accept-Ranges"
        Access-Control-Max-Age "600"
        Vary "Origin"
    }}
    @others not header Origin "{site}"
    header @others {{
        Access-Control-Allow-Origin "*"
        Access-Control-Allow-Methods "GET, HEAD, OPTIONS"
        Access-Control-Allow-Headers "Range"
        Access-Control-Expose-Headers "Content-Length, Content-Range, Accept-Ranges"
    }}
    header {{
        X-Content-Type-Options nosniff
        X-Frame-Options DENY
        Referrer-Policy no-referrer
        X-Robots-Tag "noindex, nofollow"
        -Server
    }}
    route {{
        @preflight {{
            method OPTIONS
            header Origin "{site}"
        }}
        respond @preflight 204

        # unfinished conversions
        @tmp path *.tmp.mp4
        respond @tmp 404

        # no login for these, VRChat needs direct links
        @media {{
            path *.mp4 *.srt
            not path /original/* /stream/* {outside}
        }}
        @srt path *.srt
        header @srt Content-Type "text/plain; charset=utf-8"
        # tells the app which videos are being watched
        forward_auth @media {to_app()}
            uri /auth/opened
        }}
        # the folder of a file is not part of its link
        handle @media {{
            root * {path(config['media_dir'])}
            try_files {" ".join("/" + f + "{path}" for f in media.FOLDERS)} {{path}}
            file_server
        }}

        @login path /login /login/ticket /login/signup /signup /logout /stream/* {outside} {" ".join(PUBLIC_FILES)}
        reverse_proxy @login {to_app()}
        }}

        # everything else needs a login
        forward_auth {to_app()}
            uri /auth/check
        }}
        encode gzip
        # only where the app does not say something else, two of them would mean that nothing is kept
        header ?Cache-Control "private, no-cache"
        header /posters/* Cache-Control "private, max-age=2592000"
        header /covers/* Cache-Control "private, max-age=86400"
        @app path /web/* /admin /admin/*
        reverse_proxy @app {to_app()}
        }}
        handle_path /original/* {{
            route {{
                @video path {types or '*.mkv'}
                file_server @video {{
                    root {path(config['source_dir'])}
                }}
                respond 404
            }}
        }}
{plugin_routes()}
        file_server {{
            root {path(SITE)}
        }}
    }}
}}

# password check for the login page
http://:{VERIFY_PORT} {{
    bind 127.0.0.1
    basic_auth {{
        {config['username']} {config['password_hash']}
    }}
    respond 204
}}
"""


class Kept:
    # a program that the app before this one started, with what subprocess can do
    def __init__(self, pid, exe):
        import ctypes
        from ctypes import wintypes

        self.pid, self.api = pid, ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.api.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.api.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            wintypes.LPDWORD,
        ]
        # may ask, stop and wait for it
        self.handle = self.api.OpenProcess(0x1000 | 0x0001 | 0x100000, False, pid)
        name, size = ctypes.create_unicode_buffer(1000), wintypes.DWORD(1000)
        known = self.handle and self.api.QueryFullProcessImageNameW(self.handle, 0, name, ctypes.byref(size))
        # its number could be of another program by now
        if not known or not os.path.samefile(name.value, exe) or self.poll() is not None:
            raise OSError("It does not run anymore")

    def poll(self):
        return None if self.api.WaitForSingleObject(self.handle, 0) == 0x102 else 0

    def wait(self, seconds):
        if self.api.WaitForSingleObject(self.handle, int(seconds * 1000)) == 0x102:
            raise subprocess.TimeoutExpired("", seconds)

    def terminate(self):
        self.api.TerminateProcess(self.handle, 1)

    kill = terminate


class Services:
    HANDED = DATA / "handover.json"

    def __init__(self):
        self.processes = {}
        self.error = ""
        self.address = ""
        self.wanted = self.starting = False
        self.lock = threading.RLock()

    def status(self):
        # a copy, starting adds to it in the meantime
        found = list(self.processes.items())
        return {name: ("running" if p.poll() is None else "stopped") for name, p in found}

    def _launch(self, name, args, cwd, read_line=None):
        process = subprocess.Popen(
            args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=media.NO_WINDOW,
        )
        self.processes[name] = process

        def read():
            for line in process.stdout:
                text = line.decode("utf-8", "replace").strip()
                if not read_line or read_line(text):
                    log(f"{name}: {text[:300]}", simple=False)
            log(f"{name} stopped", detail=f"Exit code {process.wait()}", simple=False)

        threading.Thread(target=read, daemon=True).start()

    def start(self):
        self.starting = True
        try:
            self._start()
            self.error = ""
        except Exception as error:
            self.error = str(error)
            raise
        finally:
            self.starting = False

    def _start(self):
        with self.lock:
            self.stop()
            kept = self._take_over()
            try:
                self._check()
            except RuntimeError:
                self._end(kept)
                raise
            if os.name == "nt":
                for name, exe in (("caddy", "caddy.exe"), ("tunnel", "cloudflared.exe")):
                    other = ["/fi", f"PID ne {kept[name].pid}"] if name in kept else []
                    media.run(["taskkill", "/f", "/im", exe, *other])
            Path(config["media_dir"]).mkdir(parents=True, exist_ok=True)
            progress.starting("Starting the Web Server", 75)
            if "caddy" in kept:
                self.processes["caddy"] = kept["caddy"]
            else:
                self._run_caddy()
            if "tunnel" in kept:
                self.processes["tunnel"] = kept["tunnel"]
            else:
                self.address = ""
                if config["tunnel_mode"] != "off":
                    progress.starting("Opening the Tunnel", 95)
                self._open_tunnel()
            self.wanted = True
            log("Server started", "done", "It kept running while the app started again" if kept else "")

    def _check(self):
        if not config["password_hash"]:
            raise RuntimeError("Set a web password in Settings before starting the server")
        if int(config["port"]) in (CONTROL_PORT, LOGIN_PORT, VERIFY_PORT):
            raise RuntimeError(f"Local port {config['port']} is used by the app itself. Choose another.")
        needed = {"off": (), "quick": ("cloudflared",), "named": ("cloudflared", "tunnel_config")}
        for key in ("caddy", *needed[config["tunnel_mode"]]):
            if not Path(config[key]).is_file():
                raise RuntimeError(f"File not found: {config[key]}")

    def _run_caddy(self):
        generated = DATA / "Caddyfile"
        generated.write_text(caddyfile(), "utf-8")
        self._launch(
            "caddy", [config["caddy"], "run", "--config", str(generated), "--adapter", "caddyfile"], DATA
        )
        time.sleep(2)
        if self.processes["caddy"].poll() is not None:
            raise RuntimeError("Caddy did not start. See the log.")

    def renew(self, name="caddy"):
        # starts one of them again, for a new version or other settings, and leaves the other one alone
        with self.lock:
            old = {name: self.processes[name]} if name in self.processes else {}
            if name == "caddy":
                self._end(old)
                return self._run_caddy()
            if config["tunnel_mode"] == "named" and self.status().get(name) == "running":
                # two can be open at the same time, so nobody has to wait for the new one
                self._open_tunnel()
                time.sleep(5)
                if self.status()[name] == "running":
                    return self._end(old)
            self._end(old)
            self.address = ""
            self._open_tunnel()

    def end(self, name):
        with self.lock:
            self._end({name: self.processes[name]} if name in self.processes else {})

    @staticmethod
    def _tunnel_settings():
        keys = ("tunnel_mode", "cloudflared", "tunnel_config", "tunnel_name", "port")
        return {key: config[key] for key in keys}

    def hand_over(self):
        # the app starts again right away and goes on with these
        with self.lock:
            if os.name != "nt" or not self.wanted or not self.healthy():
                return self.stop()
            about = {
                "time": time.time(),
                "programs": {name: process.pid for name, process in self.processes.items()},
                "caddy": config["caddy"],
                "tunnel": self._tunnel_settings(),
                "address": self.address,
            }
            media.write_json(self.HANDED, about)
            self.wanted, self.processes = False, {}

    def _take_over(self):
        # the programs that still run from before and fit the settings
        about, kept = media.read_json(self.HANDED, {}), {}
        self.HANDED.unlink(missing_ok=True)
        if not 0 <= time.time() - about.get("time", 0) < 600:
            return kept
        fits = {
            "caddy": about["caddy"] == config["caddy"] and not self.changed(),
            "tunnel": about["tunnel"] == self._tunnel_settings(),
        }
        for name, exe in (("caddy", config["caddy"]), ("tunnel", config["cloudflared"])):
            try:
                if name in about["programs"] and fits[name]:
                    kept[name] = Kept(about["programs"][name], exe)
            except OSError:
                pass  # it stopped, so it is started again
        self.address = about["address"] if "tunnel" in kept else ""
        return kept

    def healthy(self):
        # nothing runs at all after a start that failed
        return bool(self.processes) and all(p.poll() is None for p in self.processes.values())

    def repair(self):
        # a tunnel that stopped is no reason to interrupt people who watch at home
        with self.lock:
            if self.status().get("caddy") == "running":
                self.address = ""
                self._open_tunnel()
                return
            try:
                self.start()
            finally:
                self.wanted = True  # or it would not be tried again

    def _open_tunnel(self):
        if config["tunnel_mode"] == "named":
            self._named_tunnel()
        elif config["tunnel_mode"] == "quick":
            self._quick_tunnel()

    def _named_tunnel(self):
        settings = config["tunnel_config"]
        args = [
            "tunnel",
            "--config",
            settings,
            "--loglevel",
            "error",
            "--no-autoupdate",
            "run",
            config["tunnel_name"],
        ]
        self._launch("tunnel", [config["cloudflared"], *args], Path(settings).parent)

    def _quick_tunnel(self):
        args = ["tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{int(config['port'])}"]
        if (Path.home() / ".cloudflared" / "config.yml").exists():
            empty = DATA / "quick-tunnel.yml"
            empty.write_text("", "utf-8")
            args[1:1] = ["--config", str(empty)]

        def read_line(text):
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", text)
            if m and not self.address:
                self.address = m[0]
                log(f"Website address: {m[0]}")
            return " ERR " in text

        self._launch("tunnel", [config["cloudflared"], *args], DATA, read_line)

    def outdated(self):
        # whether something changed that the running web server does not know about
        return self.wanted and self.changed()

    @staticmethod
    def changed():
        try:
            return (DATA / "Caddyfile").read_text("utf-8") != caddyfile()
        except OSError:
            return True

    def stop(self):
        with self.lock:
            self.wanted = False
            self.address = ""
            self._end(self.processes)
            self.processes = {}

    @staticmethod
    def _end(processes):
        for name, process in processes.items():
            if name == "tunnel":
                progress.closing("Closing the Tunnel", 75)
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()


services = Services()


def website():
    if config["tunnel_mode"] == "named":
        return config["public_url"].rstrip("/")
    if config["tunnel_mode"] == "quick":
        return services.address
    return f"http://127.0.0.1:{int(config['port'])}"


def front():
    # where the website opens, which can be on other hosting than the videos
    only_there = hosting.hosted() and config["website_mode"] == "hosted"
    return config["hosted_url"].rstrip("/") + "/" if only_there else website()


def share_address():
    # the hosted one also answers while this pc is off
    return config["hosted_url"].rstrip("/") if hosting.hosted() else website()


def watchdog():
    tried, problem = False, ""
    while True:
        time.sleep(10)
        with services.lock:
            if not services.wanted or services.healthy():
                tried, problem = False, ""
                continue
            # it keeps trying, but the log only says so once
            log(
                "The web server or tunnel stopped unexpectedly. Starting it again.",
                "warning",
                simple=not tried,
            )
            tried = True
            try:
                services.repair()
            except Exception as error:
                log("Could not start the server again", "error", error, simple=str(error) != problem)
                problem = str(error)
        time.sleep(20)
