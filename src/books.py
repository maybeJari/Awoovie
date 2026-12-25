import json
import os
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import media
from formats import KINDS, PICTURES, PROBLEMS, Unreadable, open_book, opf_details

# the last one can only be downloaded
TYPES = (*KINDS, ".pdf", ".djvu")


def from_name(path, root):
    # Author/Title/file.epub, or Author - Title (2001).epub
    folders = Path(path).parent.parts[len(Path(root).parts) :]
    stem = re.sub(r"[_]+", " ", Path(path).stem).strip()
    m = re.fullmatch(r"(.*?)\s*[(\[](\d{4})[)\]]", stem)
    stem, year = (m[1], int(m[2])) if m and m[1] else (stem, 0)
    author, dash, title = stem.partition(" - ")
    if dash and not re.search(r"\d", author):
        return {"title": title, "author": author, "year": year}
    return {"title": stem, "author": folders[0] if folders else "", "year": year}


class Books:
    def __init__(self, data, site, get_cfg, log):
        self.file, self.list_file = data / "books.json", site / "books.json"
        self.covers = site / "covers"
        self.covers.mkdir(exist_ok=True)
        self.get_cfg, self.log = get_cfg, log
        self.known = media.read_json(self.file, {})
        self.books, self.text = {}, ""
        self.wake = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.refresh()
            except Exception as error:
                self.log("Could not read the books folder", "warning", error)
            self.wake.wait(60)
            self.wake.clear()

    def refresh(self):
        root = self.get_cfg()["books_dir"]
        files = self._files(root) if root else {}
        new = [p for p, stamp in files.items() if self.known.get(p, {}).get("stamp") != stamp]
        for start in range(0, len(new), 50):
            part = new[start : start + 50]
            with ThreadPoolExecutor(4) as pool:
                found = list(pool.map(lambda p: self._read(p, files[p], root), part))
            self.known.update({p: {**about, "stamp": files[p]} for p, about in zip(part, found)})
            media.write_json(self.file, self.known)
            self._publish(files, root)
        # an unplugged drive looks empty, what is known about it stays
        gone = [p for p in self.known if p not in files] if files or not root else []
        for path in gone:
            del self.known[path]
        if gone:
            media.write_json(self.file, self.known)
        if new:
            self.log(f"Found {len(new)} new book(s)", "done")
        self._publish(files, root)

    @staticmethod
    def _files(root):
        found = {}
        for folder, _, names in os.walk(root):
            for name in names:
                if name.lower().endswith(TYPES) and not name.startswith("."):
                    path = os.path.join(folder, name)
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue
                    found[path] = [stat.st_size, int(stat.st_mtime)]
        return found

    def _read(self, path, stamp, root):
        about, cover, reads = from_name(path, root), b"", Path(path).suffix.lower() != ".djvu"
        beside = Path(path).with_name("metadata.opf")
        try:
            if beside.is_file():
                about.update({k: v for k, v in opf_details(ET.parse(beside).getroot()).items() if v})
        except PROBLEMS:
            pass
        try:
            if Path(path).suffix.lower() in KINDS:
                book = open_book(path, tuple(stamp))
                about.update({k: v for k, v in book.details().items() if v})
                cover = book.cover()
        except PROBLEMS as error:
            reads = False
            name = Path(path).name
            self.log(f"{name} can only be downloaded", "warning", error, simple=isinstance(error, Unreadable))
        return {**about, "reads": reads, "cover": self._make_cover(path, cover)}

    def _make_cover(self, path, picture):
        name = media.file_id("book|" + path)
        target, temp = self.covers / f"{name}.jpg", self.covers / f"{name}.tmp"
        file = Path(path)
        beside = [file.with_suffix(e) for e in (".jpg", ".jpeg", ".png")]
        # one book in a folder of its own, like calibre does it
        if len({p.stem.lower() for p in file.parent.iterdir() if p.suffix.lower() in TYPES}) == 1:
            beside += [file.with_name("cover" + e) for e in (".jpg", ".jpeg", ".png")]
        try:
            if picture:
                temp.write_bytes(picture)
            source = temp if picture else next((p for p in beside if p.is_file()), None)
            if not source:
                return False
            args = ["-y", "-nostdin", "-loglevel", "error", "-i", str(source), "-frames:v", "1"]
            size = ["-vf", "scale='min(420,iw)':-2", "-q:v", "4", str(target)]
            return not media.run([self.get_cfg()["ffmpeg"], *args, *size]).returncode and target.exists()
        except OSError:
            return False
        finally:
            temp.unlink(missing_ok=True)

    def _publish(self, files, root):
        start, books = os.path.join(root, ""), {}
        for path, stamp in files.items():
            known = self.known.get(path)
            if not known:
                continue
            code, kind = media.file_id("book|" + path), Path(path).suffix.lower()
            parts = path[len(start) :].split(os.sep)
            books[code] = {
                "id": code,
                "path": path,
                "title": known["title"],
                "author": known["author"],
                "year": known["year"],
                "series": known.get("series", ""),
                "number": known.get("number", 0),
                "type": kind[1:],
                "reads": known["reads"],
                "size": stamp[0],
                "added": stamp[1],
                "cover": f"covers/{code}.jpg" if known["cover"] else None,
                "url": "books/" + "/".join(urllib.parse.quote(p) for p in parts),
            }
        self.books = books
        public = [{k: v for k, v in b.items() if k != "path"} for b in books.values()]
        public.sort(key=lambda b: (b["title"].lower(), b["id"]))
        text = json.dumps(public)
        if text != self.text or not self.list_file.exists():
            media.write_json(self.list_file, public)
            self.text = text

    def name_of(self, wanted):
        book = self.books.get(wanted)
        return " by ".join(x for x in (book["title"], book["author"]) if x) if book else ""

    def _open(self, wanted):
        book = self.books.get(wanted)
        if not book or Path(book["path"]).suffix.lower() not in KINDS:
            raise LookupError("This book is not here anymore")
        return open_book(book["path"], (book["size"], book["added"]))

    def parts(self, wanted):
        # what the reader shows, one after the other
        try:
            return {"parts": self._open(wanted).parts()}
        except PROBLEMS as error:
            raise LookupError("This book could not be opened") from error

    def part(self, wanted, name):
        # a file from inside the book. Pages are sent as plain text, so nothing in them can run.
        kind = PICTURES.get(Path(name).suffix.lower(), "text/plain; charset=utf-8")
        try:
            return self._open(wanted).read(name), kind
        except PROBLEMS as error:
            raise LookupError("Not found") from error
