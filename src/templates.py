import base64
import hashlib
import html
import json
import re

from settings import RESOURCES, SITE, TOKEN, VERSION, config


def read(name):
    return (RESOURCES / name).read_text("utf-8").strip()


def web_manifest():
    title = config["site_name"]
    data = json.loads(read("manifest.webmanifest"))
    return json.dumps({**data, "name": title, "short_name": title}).encode()


def render(name, **values):
    icon = base64.b64encode((RESOURCES / "icon.svg").read_bytes()).decode()
    values = {k: html.escape(v) for k, v in values.items()}
    values.update(
        name=html.escape(config["site_name"]),
        logo=read("icon.svg"),
        icon=f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{icon}" />',
    )
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m[1]], read(name + ".html"))
    page = re.sub(
        r'<link rel="stylesheet" href="(\w+\.css)" />', lambda m: f"<style>\n{read(m[1])}\n</style>", page
    )
    page = re.sub(r'<script src="(\w+\.js)"></script>', lambda m: f"<script>\n{read(m[1])}\n</script>", page)
    return page.replace("<head>", f"<head>\n    {policy(page)}", 1)


def policy(page):
    # only our own scripts run, whatever ends up in a page
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    known = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in scripts
    )
    rules = (
        "default-src 'none'",
        f"script-src 'self' 'wasm-unsafe-eval' {known}",
        "worker-src 'self' blob:",
        "style-src 'unsafe-inline'",
        "font-src data: blob:",
        "manifest-src 'self'",
        # shared Jellyfins and external films can be anywhere
        "img-src * data: blob:",
        "media-src * blob:",
        "connect-src * blob:",
        "form-action 'self' https:",
        "base-uri 'none'",
    )
    return f'<meta http-equiv="Content-Security-Policy" content="{"; ".join(rules)}" />'


def control_page(remote, home=""):
    # home is set when the admin page is hosted somewhere else
    return render(
        "app", token="" if remote else TOKEN, remote="yes" if remote else "", home=home, version=VERSION
    )


def publish():
    (SITE / "index.html").write_text(render("web", home="", tabs="", admin=""), "utf-8")
