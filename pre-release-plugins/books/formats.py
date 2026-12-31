import base64
import html
import os
import posixpath
import re
import shutil
import struct
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path

from core.plugin_api import run

PICTURES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
BIGGEST = 60_000_000  # for one file inside a book


class Unreadable(Exception):
    pass


def natural(name):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", name.lower())]


def local(tag):
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def find(root, *names):
    return [e for e in root.iter() if local(e.tag) in names]


def text_of(root, name):
    return next((" ".join(e.text.split()) for e in find(root, name) if e.text and e.text.strip()), "")


def number(text):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", text or "")
    return float(m[1]) if m else 0


def year(text):
    m = re.search(r"\b1\d{3}\b|\b20\d\d\b", text or "")
    return int(m[0]) if m else 0


def opf_details(root):
    # calibre writes the same into metadata.opf
    metas = {e.get("name", "").lower(): e.get("content", "") for e in find(root, "meta")}
    names = [e.text.strip() for e in find(root, "creator") if e.text and e.text.strip()]
    return {
        "title": text_of(root, "title"),
        "author": ", ".join(names[:3]),
        "year": year(text_of(root, "date")),
        "series": metas.get("calibre:series", ""),
        "number": number(metas.get("calibre:series_index")),
        "genres": [e.text.strip() for e in find(root, "subject") if e.text and e.text.strip()][:8],
    }


class Zip:
    def __init__(self, path):
        self.path = path
        with zipfile.ZipFile(path) as file:
            self.names = file.namelist()

    def read(self, name):
        # opened each time, windows does not let anyone move a file that stays open
        with zipfile.ZipFile(self.path) as file:
            if file.getinfo(name).file_size > BIGGEST:
                raise ValueError("Too big")
            return file.read(name)


class Rar:
    # windows has a tar that also reads rar files
    def __init__(self, path):
        own = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "tar.exe"
        self.tar = str(own) if own.is_file() else shutil.which("bsdtar")
        self.path = path
        if not self.tar:
            raise Unreadable("Reading .cbr needs a newer Windows")
        self.names = self._run("-tf", path).decode("utf-8", "replace").splitlines()

    def _run(self, *args):
        r = run([self.tar, *args])
        if r.returncode:
            raise Unreadable("This .cbr could not be opened")
        return r.stdout

    def read(self, name):
        if name not in self.names:
            raise KeyError(name)
        # it takes names as patterns
        return self._run("-xOf", self.path, "--", re.sub(r"([\\*?\[\]])", r"\\\1", name))


class Epub(Zip):
    def __init__(self, path):
        super().__init__(path)
        if "META-INF/rights.xml" in self.names:
            raise Unreadable("This book is locked to the store it came from")
        container = ET.fromstring(self.read("META-INF/container.xml"))
        package = find(container, "rootfile")[0].get("full-path")
        self.root, self.folder = ET.fromstring(self.read(package)), posixpath.dirname(package)
        self.items = {e.get("id"): e for e in find(self.root, "item")}

    @staticmethod
    def _place(folder, link):
        return posixpath.normpath(posixpath.join(folder, urllib.parse.unquote(link.partition("#")[0])))

    def details(self):
        return opf_details(self.root)

    def cover(self):
        wanted = next((e.get("content") for e in find(self.root, "meta") if e.get("name") == "cover"), "")
        pictures = [e for e in self.items.values() if (e.get("media-type") or "").startswith("image/")]
        found = [e for e in pictures if "cover-image" in (e.get("properties") or "")]
        found += [e for e in pictures if e.get("id") == wanted]
        found += [e for e in pictures if "cover" in (e.get("href", "") + e.get("id", "")).lower()]
        return self.read(self._place(self.folder, found[0].get("href"))) if found else b""

    def parts(self):
        titles, parts = self._titles(), []
        for e in find(self.root, "itemref"):
            item = self.items.get(e.get("idref"))
            path = self._place(self.folder, item.get("href", "")) if item is not None else ""
            if path in self.names:
                parts.append({"path": path, "title": titles.get(path, "")})
        return parts

    def _titles(self):
        found = {}
        for e in self.items.values():
            is_nav = "nav" in (e.get("properties") or "").split()
            if not is_nav and e.get("media-type") != "application/x-dtbncx+xml":
                continue
            path = self._place(self.folder, e.get("href", ""))
            try:
                links = self._links(ET.fromstring(self.read(path)))
            except (KeyError, ET.ParseError):
                continue  # the book opens without names for its chapters
            for link, title in links:
                if title:
                    found.setdefault(self._place(posixpath.dirname(path), link), title[:120])
        return found

    @staticmethod
    def _links(root):
        if local(root.tag) == "ncx":
            points = [(find(p, "content"), text_of(p, "text")) for p in find(root, "navPoint")]
            return [(c[0].get("src", ""), title) for c, title in points if c]
        toc = next((n for n in find(root, "nav") if "toc" in " ".join(n.attrib.values())), root)
        return [(a.get("href", ""), " ".join("".join(a.itertext()).split())) for a in find(toc, "a")]


class Comic:
    def __init__(self, path):
        # many .cbr files are really zip files, and the other way around
        self.file = Zip(path) if zipfile.is_zipfile(path) else Rar(path)
        self.read = self.file.read
        pages = [n for n in self.file.names if Path(n).suffix.lower() in PICTURES and "__MACOSX" not in n]
        self.pages = sorted(pages, key=natural)

    def details(self):
        name = next((n for n in self.file.names if n.lower().endswith("comicinfo.xml")), "")
        if not name:
            return {}
        root = ET.fromstring(self.read(name))
        return {
            "title": text_of(root, "Title"),
            "author": text_of(root, "Writer"),
            "series": text_of(root, "Series"),
            "number": number(text_of(root, "Number")),
            "year": year(text_of(root, "Year")),
            "genres": [g.strip() for g in text_of(root, "Genre").split(",") if g.strip()],
        }

    def cover(self):
        return self.read(self.pages[0]) if self.pages else b""

    def parts(self):
        return [{"path": n, "title": ""} for n in self.pages]


class Text:
    def __init__(self, path):
        data = Path(path).read_bytes()[:BIGGEST]
        try:
            self.text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.text = data.decode("cp1252", "replace")

    def details(self):
        return {}

    def cover(self):
        return b""

    def parts(self):
        return [{"path": "text.txt", "title": ""}]

    def read(self, name):
        return self.text.encode()


class Pages:
    # books that are one long text, cut into chapters
    def __init__(self):
        self.pages, self.pictures = [], {}

    def parts(self):
        return [{"path": f"{n}.html", "title": self._title(p)} for n, p in enumerate(self.pages)]

    @staticmethod
    def _title(page):
        m = re.search(r"<h([1-3])\b[^>]*>(.*?)</h\1>", page, re.S | re.I)
        text = html.unescape(re.sub(r"<[^>]+>", " ", m[2])) if m else ""
        return " ".join(text.split())[:120]

    def read(self, name):
        stem, ending = posixpath.splitext(name)
        if ending == ".html" and stem.isdigit() and int(stem) < len(self.pages):
            return self.pages[int(stem)].encode()
        return self.pictures[name]


class Fb2(Pages):
    TAGS = {
        "p": "p",
        "v": "p",
        "subtitle": "h3",
        "emphasis": "em",
        "strong": "strong",
        "strikethrough": "s",
        "sub": "sub",
        "sup": "sup",
        "code": "code",
        "cite": "blockquote",
        "epigraph": "blockquote",
        "table": "table",
        "tr": "tr",
        "td": "td",
        "th": "th",
    }

    def __init__(self, path):
        super().__init__()
        self.root = ET.parse(path).getroot()
        for e in find(self.root, "binary"):
            self.pictures[e.get("id", "") + ".jpg"] = base64.b64decode(e.text or "")
        for body in find(self.root, "body"):
            sections = [e for e in body if local(e.tag) == "section"]
            opening = "".join(self._html(e) for e in body if local(e.tag) != "section")
            self.pages += [opening] if opening else []
            self.pages += [self._html(e) for e in sections]

    def _html(self, e):
        kind = local(e.tag)
        if kind == "image":
            name = next((v for k, v in e.attrib.items() if local(k) == "href"), "").lstrip("#")
            return f'<img src="{html.escape(urllib.parse.quote(name))}.jpg"/>'
        if kind == "empty-line":
            return "<br/>"
        if kind == "title":
            lines = (" ".join("".join(p.itertext()).split()) for p in e)
            return f"<h2>{html.escape(' '.join(x for x in lines if x))}</h2>"
        inner = html.escape(e.text or "")
        for child in e:
            inner += self._html(child) + html.escape(child.tail or "")
        tag = self.TAGS.get(kind, "div")
        return f"<{tag}>{inner}</{tag}>"

    def details(self):
        about = next(iter(find(self.root, "title-info")), self.root)
        writer = next(iter(find(about, "author")), None)
        names = [text_of(writer, n) for n in ("first-name", "last-name")] if writer is not None else []
        series = next(iter(find(about, "sequence")), None)
        return {
            "title": text_of(about, "book-title"),
            "author": " ".join(n for n in names if n),
            "year": year(text_of(about, "date")),
            "series": series.get("name", "") if series is not None else "",
            "number": number(series.get("number")) if series is not None else 0,
        }

    def cover(self):
        page = next(iter(find(self.root, "coverpage")), None)
        image = next(iter(find(page, "image")), None) if page is not None else None
        link = (
            next((v for k, v in image.attrib.items() if local(k) == "href"), "") if image is not None else ""
        )
        return self.pictures.get(link.lstrip("#") + ".jpg", b"")


def unpack(data):
    # the compression of palm documents
    out, i = bytearray(), 0
    while i < len(data):
        c = data[i]
        i += 1
        if 1 <= c <= 8:
            out += data[i : i + c]
            i += c
        elif c < 128:
            out.append(c)
        elif c >= 192:
            out += bytes((32, c ^ 128))
        elif i < len(data):
            pair = (c << 8 | data[i]) & 0x3FFF
            i += 1
            back, count = pair >> 3, (pair & 7) + 3
            if not 0 < back <= len(out):
                raise ValueError("Damaged")
            for _ in range(count):
                out.append(out[-back])
    return bytes(out)


def without_extras(data, flags):
    # every piece of text can have other things behind it
    for _ in range(bin(flags >> 1).count("1")):
        size = shift = 0
        for byte in data[-1:-5:-1]:
            size |= (byte & 127) << shift
            shift += 7
            if byte & 128:
                break
        data = data[: len(data) - size]
    if flags & 1 and data:
        data = data[: len(data) - (data[-1] & 3) - 1]
    return data


class Mobi(Pages):
    # .mobi, .azw and .azw3
    def __init__(self, path):
        super().__init__()
        data = Path(path).read_bytes()
        count = struct.unpack_from(">H", data, 76)[0]
        starts = [struct.unpack_from(">I", data, 78 + n * 8)[0] for n in range(count)] + [len(data)]
        self.records = [data[a:b] for a, b in zip(starts, starts[1:])]
        head = self.head = self.records[0]
        packed, _, _, pieces, _, locked = struct.unpack_from(">HHIHHH", head)
        if head[16:20] != b"MOBI" or packed not in (1, 2):
            raise Unreadable("This kind of Kindle book can only be downloaded")
        if locked:
            raise Unreadable("This book is locked to the store it came from")
        size, _, encoding = struct.unpack_from(">III", head, 20)
        self.encoding = "utf-8" if encoding == 65001 else "cp1252"
        self.first_picture = struct.unpack_from(">I", head, 108)[0]
        flags = struct.unpack_from(">H", head, 242)[0] if size >= 228 else 0
        self.extra = self._extra(16 + size) if struct.unpack_from(">I", head, 128)[0] & 64 else {}
        self.source = (packed, pieces, flags, struct.unpack_from(">I", head, 36)[0] == 8)

    def _extra(self, at):
        found = {}
        if self.head[at : at + 4] != b"EXTH":
            return found
        count, at = struct.unpack_from(">I", self.head, at + 8)[0], at + 12
        for _ in range(count):
            kind, size = struct.unpack_from(">II", self.head, at)
            found.setdefault(kind, self.head[at + 8 : at + size])
            at += max(8, size)
        return found

    def _say(self, kind):
        return html.unescape(self.extra.get(kind, b"").decode(self.encoding, "replace")).strip()

    def details(self):
        at, size = struct.unpack_from(">II", self.head, 84)
        title = self._say(503) or self.head[at : at + size].decode(self.encoding, "replace")
        return {"title": title.strip(), "author": self._say(100), "year": year(self._say(106))}

    def _picture(self, number):
        at = self.first_picture + number
        return self.records[at] if 0 <= at < len(self.records) else b""

    def cover(self):
        mark = self.extra.get(201, b"")
        return self._picture(struct.unpack(">I", mark)[0]) if len(mark) == 4 else b""

    def parts(self):
        if not self.pages:
            self._load()
        return super().parts()

    def _load(self):
        packed, pieces, flags, new = self.source
        texts = [without_extras(r, flags) for r in self.records[1 : pieces + 1]]
        text = b"".join(unpack(t) if packed == 2 else t for t in texts)
        if new:
            # styles and drawings come after the text
            at = struct.unpack_from(">I", self.head, 192)[0]
            if at < len(self.records) and self.records[at][:4] == b"FDST":
                text = text[: struct.unpack_from(">I", self.records[at], 16)[0]]
        text = text.decode(self.encoding, "replace")
        text = re.sub(r'\brecindex="?(\d+)"?', lambda m: f'src="{int(m[1]) - 1}.jpg"', text)
        text = re.sub(r"kindle:embed:([0-9A-V]{4})[^\"']*", lambda m: f"{int(m[1], 32) - 1}.jpg", text)
        cut = r"(?=<\?xml|<html\b)" if new else r"<mbp:pagebreak[^>]*>"
        self.pages = [p for p in re.split(cut, text) if re.search(r"<img|>[^<]*\w[^<]*<", p)] or [text]

    def read(self, name):
        if name.endswith(".jpg") and name[:-4].isdigit():
            return self._picture(int(name[:-4]))
        self.parts()
        return super().read(name)


KINDS = {
    ".epub": Epub,
    ".cbz": Comic,
    ".cbr": Comic,
    ".mobi": Mobi,
    ".azw": Mobi,
    ".azw3": Mobi,
    ".fb2": Fb2,
    ".txt": Text,
}
PROBLEMS = (
    OSError,
    ValueError,
    LookupError,
    AttributeError,
    RuntimeError,
    NotImplementedError,
    ET.ParseError,
    struct.error,
    zipfile.BadZipFile,
    Unreadable,
)


@lru_cache(4)
def open_book(path, stamp):
    # stamp makes a changed file count as another one. Kept, because a reader asks for many parts.
    return KINDS[Path(path).suffix.lower()](path)
