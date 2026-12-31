# Looks whether the plugins still fit the app, build.py runs it first. Plugins get updates of their own and
# other people make them too, so what they use may not change. See core/plugin_api.py and docs/plugins.md
import ast
import json
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
API = "core.plugin_api"
# the ones that are not part of the stable version yet, the app gets them from this branch
EARLY = SRC.parent / "pre-release-plugins"
EARLY_LINK = "https://github.com/maybeJari/Awoovie/tree/pre-release/pre-release-plugins"
# what plugin_api.py has to keep, add new things here as well
PROMISED = """
Busy DATA Moved Offline Pass Plugin Redirect Reply Request SITE account_names app_key app_key_fits app_setting
codec_name converts_live ffmpeg file_id file_link find_original gpu_encoder has_hosting home_address hosted_link hosting_sign
is_intro lang_code languages_for languages_of library_items mark_opened original_of own_link path_of plain play_settings playlist_of plays_directly
poster_file posters probe read_json refresh_library resolution run server_address share_address shown
stream_piece subtitle_files subtitle_text upload_soon video_link visitor website_address write_json
"""
# the same for what page.js and app.js may use from the pages
WEBSITE = """
NATIVE_HLS TYPES aboutLine active addPlugin address ask cameFromHere can checkStatus closeSheet convertersOf copy
copyButton draw el episode everything field fileUrl fillGrid filter gb go group grow heading hidesOthers home hosted
isAdmin jelly jobOf library load now offline open openTab ownTabs party placeKey places play playable playerStop plugins poster
pretty progress route setStatus sharedLink showLoading showPlaying showSheet showSign shownTitle signIn stackForm
stage status store sure tabShown tellPlugins thisPage titleMenu titles toast use video wake watch withGenre withLength
"""
APP = """
addPage addPanel api askPlugin away el onAccounts onBadge pluginIcon say shareUrl showCount sure
"""
STRINGS = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", re.S)
TOP = re.compile(r"^(?:async )?(?:function|const|let|class) (\w+)", re.M)


def early_names():
    # the folders that have to be right. Someone's own plugin can be next to them while they work on it.
    if not EARLY.is_dir():
        return set(), set()
    listed = set(json.loads((EARLY / "plugins.json").read_text("utf-8")))
    ours = set()
    for file in EARLY.glob("*/plugin.json"):
        try:
            link = str(json.loads(file.read_text("utf-8-sig")).get("github", ""))
        except (AttributeError, ValueError):
            continue
        if "github.com/maybejari/awoovie/" in link.lower() + "/":
            ours.add(file.parent.name)
    return listed, ours | {n for n in listed if (EARLY / n).is_dir()}


def plugin_folders():
    return [*(f for f in (SRC / "plugins").iterdir() if f.is_dir()), *(EARLY / n for n in early_names()[1])]


def names_in(folder):
    # what the scripts of a page make for everyone
    found = set()
    for file in (*(SRC / "pages" / folder).glob("*.js"), *(SRC / "pages" / "shared").glob("*.js")):
        code = file.read_text("utf-8")
        found |= set(TOP.findall(code))
        # let one = 1,
        #   two = 2;
        for more in re.findall(r"^(?:const|let) \w+[^;]*?,\n(?:  \S.*\n)+", code, re.M):
            found |= set(re.findall(r"^  (\w+)(?: =|,|;)", more, re.M))
        for line in re.findall(r"^let ([\w, ]+);", code, re.M):
            found |= set(re.findall(r"\w+", line))
    return found


def used_by(file, known):
    code = STRINGS.sub(" ", file.read_text("utf-8"))
    own = set(re.findall(r"\b(?:function|const|let|class) (\w+)", code))
    # not after a dot, and not as the name of something in an object
    return {n for n in re.findall(r"(?<![\w.$])(\w+)\b(?!\s*:)", code) if n in known} - own


def check_python(problems):
    promised = set(PROMISED.split())
    tree = ast.parse((SRC / "core" / "plugin_api.py").read_text("utf-8"))
    listed = next(
        {e.value for e in n.value.elts}
        for n in tree.body
        if isinstance(n, ast.Assign) and n.targets[0].id == "__all__"
    )
    made = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            made |= {a.asname or a.name for a in node.names}
    problems += [f"plugin_api.py lost {n}, plugins need it" for n in sorted(promised - (listed & made))]
    problems += [f"{n} is new in plugin_api.py, add it to plugin_check.py" for n in sorted(listed - promised)]
    inside = {p.stem for p in SRC.glob("*.py")} | {p.name for p in SRC.iterdir() if p.is_dir()}
    for file in sorted(f for place in plugin_folders() for f in place.rglob("*.py")):
        name = file.relative_to(SRC.parent).as_posix()
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                wrong = [a.name for a in node.names if a.name.split(".")[0] in inside]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                wrong = [node.module] if node.module.split(".")[0] in inside and node.module != API else []
                if node.module == API:
                    wrong = [a.name for a in node.names if a.name not in promised]
            else:
                continue
            problems += [f"{name} uses {w}, plugins may only use {API}" for w in wrong]


def check_pages(problems):
    for folder, script, promised in (("website", "page.js", WEBSITE), ("app", "app.js", APP)):
        known, promised = names_in(folder), set(promised.split())
        problems += [f"pages/{folder} lost {n}, plugins need it" for n in sorted(promised - known)]
        for file in sorted(f for place in plugin_folders() for f in place.glob(script)):
            name = file.relative_to(SRC.parent).as_posix()
            extra = sorted(used_by(file, known) - promised)
            problems += [f"{name} uses {n}, add it to plugin_check.py so it stays" for n in extra]


def numbers(version):
    return [int(n) for n in re.findall(r"\d+", version)]


def check_early(problems):
    # what the app can't find, shows wrong or should not give to everyone
    app = re.search(r'"(.+?)"', (SRC / "version.py").read_text("utf-8"))[1]
    for file in sorted((SRC / "plugins").glob("*/plugin.json")):
        version = json.loads(file.read_text("utf-8-sig")).get("version", "")
        if "-" in version and "-" not in app:
            problems.append(f"{file.parent.name} is {version}, a stable Awoovie needs a stable version of it")
    listed, folders = early_names()
    problems += [f"{n} is in plugins.json but has no folder" for n in sorted(listed - folders)]
    problems += [f"{n} is not in pre-release-plugins/plugins.json" for n in sorted(folders - listed)]
    for name in sorted(folders):
        try:
            about = json.loads((EARLY / name / "plugin.json").read_text("utf-8-sig"))
        except (OSError, ValueError):
            problems.append(f"plugin.json of {name} could not be read")
            continue
        if about.get("id") != name:
            problems.append(f"The id of {name} has to be the same as its folder")
        if about.get("github") != f"{EARLY_LINK}/{name}":
            problems.append(f"github of {name} has to be {EARLY_LINK}/{name}")
        if not re.fullmatch(r"\d+(\.\d+){0,3}-pre_release(\.\d+)?", str(about.get("version"))):
            problems.append(
                f"The version of {name} has to look like 1.0.0-pre_release or 1.0.0-pre_release.2"
            )
        if (SRC / "plugins" / name).is_dir():
            stable = json.loads((SRC / "plugins" / name / "plugin.json").read_text("utf-8-sig"))
            if numbers(str(about.get("version")).partition("-")[0]) <= numbers(stable["version"]):
                problems.append(f"The pre-release of {name} is older than the stable one, raise or delete it")


def check():
    problems = []
    check_early(problems)
    check_python(problems)
    check_pages(problems)
    return problems


if __name__ == "__main__":
    found = check()
    print("\n".join(found) or "All plugins fit the app.")
    sys.exit(bool(found))
