"""사용자가 올린 캐릭터 zip(clawd-on-desk 테마, Codex Pet)을 풀고 검증하고, 사용량 상태에 맞는 그림을 HTML 한 장으로 만든다."""
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from xml.etree import ElementTree

from . import accounts
from .i18n import t

CHARACTERS_DIR = accounts.CONFIG_DIR / "characters"
ORB = "orb"
MAX_ZIP_BYTES = 80 * 1024 * 1024
MAX_UNZIPPED_BYTES = 160 * 1024 * 1024
MAX_MANIFEST_BYTES = 512 * 1024
MANIFESTS = ("theme.json", "pet.json")
IMAGE_TYPES = {".svg", ".png", ".apng", ".gif", ".webp", ".jpg", ".jpeg"}

# 앞이 더 나쁜 상태다. 보이는 계정 중 가장 나쁜 것 하나를 그린다.
MOODS = ("login", "exhausted", "error", "low", "refreshing", "normal")
THEME_STATES = {"normal": "idle", "refreshing": "thinking", "low": "working", "exhausted": "sleeping", "login": "notification", "error": "error"}
PET_STATES = {"normal": "idle", "refreshing": "running", "low": "review", "exhausted": "waiting", "login": "waving", "error": "failed"}

# Codex Pet 시트 규격(codex-pets 아틀라스). v2 는 같은 9행 아래에 행 2개를 덧붙인다.
PET_CELL = (192, 208)
PET_SHEETS = {1: (1536, 1872), 2: (1536, 2288)}
PET_ROWS = {
    "idle": (0, (280, 110, 110, 140, 140, 320)),
    "waving": (3, (140, 140, 140, 280)),
    "failed": (5, (140, 140, 140, 140, 140, 140, 140, 240)),
    "waiting": (6, (150, 150, 150, 150, 150, 260)),
    "running": (7, (120, 120, 120, 120, 120, 220)),
    "review": (8, (150, 150, 150, 150, 150, 280)),
}

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
CSS_IMPORT = re.compile(r"@import[^;]*;?", re.IGNORECASE)
CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)


def mood(items, loading, threshold):
    """items 는 보이는 계정마다 (상태, 대표 한도 사용률 또는 None)."""
    found = {"refreshing"} if loading else set()
    for status, used in items:
        if status == "expired":
            found.add("login")
        elif status == "error":
            found.add("error")
        elif used is not None and used >= 100:
            found.add("exhausted")
        elif used is not None and used >= threshold:
            found.add("low")
    return next(name for name in MOODS if name in found or name == "normal")


def safe_parts(name):
    """zip 항목이나 매니페스트 경로를 안전한 상대 경로 조각으로. 밖으로 나가는 경로는 None."""
    if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [part for part in name.split("/") if part]
    if not parts or any(part in (".", "..") or "\x00" in part for part in parts):
        return None
    return parts


def manifest_root(names):
    """(최상위 폴더 접두사, 매니페스트 이름). 매니페스트는 zip 루트나 최상위 폴더 하나 안에 정확히 하나여야 한다."""
    found = [parts for parts in (name.split("/") for name in names)
             if parts[-1] in MANIFESTS and len(parts) <= 2 and not parts[0].startswith("__MACOSX")]
    if len(found) != 1:
        raise ValueError(t("zip 안에 theme.json 이나 pet.json 이 루트나 폴더 하나 안에 정확히 하나 있어야 합니다."))
    parts = found[0]
    return ("/".join(parts[:-1]) + "/" if len(parts) == 2 else ""), parts[-1]


def character_id(text):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip(".-")[:80]
    if not cleaned:
        raise ValueError(t("캐릭터 이름을 zip 에서 정할 수 없습니다."))
    return cleaned


def import_zip(path, root=CHARACTERS_DIR):
    """zip 을 검증해 root/<id> 에 풀고 id 를 돌려준다. 실패하면 아무것도 남기지 않는다."""
    path = Path(path)
    if path.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError(t("zip 이 너무 큽니다(최대 {v0}MB).", v0=MAX_ZIP_BYTES // 1048576))
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as error:
        raise ValueError(t("zip 파일이 아닙니다: {v0}", v0=error)) from error
    with archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        prefix, manifest = manifest_root([entry.filename for entry in entries])
        entries = [entry for entry in entries if entry.filename.startswith(prefix)]
        if sum(entry.file_size for entry in entries) > MAX_UNZIPPED_BYTES:
            raise ValueError(t("압축을 푼 크기가 너무 큽니다(최대 {v0}MB).", v0=MAX_UNZIPPED_BYTES // 1048576))
        if archive.getinfo(prefix + manifest).file_size > MAX_MANIFEST_BYTES:
            raise ValueError(t("{v0} 가 너무 큽니다.", v0=manifest))
        for entry in entries:
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(t("zip 안의 심볼릭 링크는 받지 않습니다: {v0}", v0=entry.filename))
            if not safe_parts(entry.filename[len(prefix):]):
                raise ValueError(t("zip 안에 안전하지 않은 경로가 있습니다: {v0}", v0=entry.filename))
        name = character_id(prefix.rstrip("/") or path.stem)
        if name.lower() == ORB or (root / name).exists():
            raise ValueError(t("같은 이름의 캐릭터가 이미 있습니다: {v0}", v0=name))
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".import-", dir=root))
        try:
            for entry in entries:
                target = staging.joinpath(*safe_parts(entry.filename[len(prefix):]))
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, open(target, "wb") as output:
                    shutil.copyfileobj(source, output)
            for svg in staging.rglob("*.svg"):
                svg.write_bytes(clean_svg(svg.read_bytes()))
            load(staging)
            staging.rename(root / name)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return name


def clean_svg(data):
    """스크립트·이벤트 속성·외부 참조를 지운다. 표시도 <img> 로만 해서 스크립트가 돌지 않지만 한 번 더 막는다."""
    ElementTree.register_namespace("", SVG_NS)
    ElementTree.register_namespace("xlink", XLINK_NS)
    try:
        tree = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise ValueError(t("SVG 를 읽을 수 없습니다: {v0}", v0=error)) from error
    for parent in tree.iter():
        for child in list(parent):
            if child.tag.rsplit("}", 1)[-1] in ("script", "foreignObject"):
                parent.remove(child)
        for key in list(parent.attrib):
            local = key.rsplit("}", 1)[-1]
            value = parent.attrib[key].strip()
            if local.lower().startswith("on") or (local == "href" and not value.startswith(("#", "data:image/"))):
                del parent.attrib[key]
            elif local == "style":
                parent.attrib[key] = clean_css(value)
        if parent.tag.rsplit("}", 1)[-1] == "style" and parent.text:
            parent.text = clean_css(parent.text)
    return ElementTree.tostring(tree)


def clean_css(text):
    text = CSS_IMPORT.sub("", text)
    return CSS_URL.sub(lambda match: match.group(0) if match.group(2).startswith(("#", "data:image/")) else "none", text)


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(t("{v0} 를 읽을 수 없습니다: {v1}", v0=path.name, v1=error)) from error
    if not isinstance(data, dict):
        raise ValueError(t("{v0} 형식이 올바르지 않습니다.", v0=path.name))
    return data


def asset(folder, name):
    parts = safe_parts(name) if isinstance(name, str) else None
    if not parts or Path(parts[-1]).suffix.lower() not in IMAGE_TYPES:
        raise ValueError(t("그림 파일 이름이 올바르지 않습니다: {v0}", v0=name))
    path = folder.joinpath(*parts)
    if not path.is_file():
        raise ValueError(t("그림 파일이 없습니다: {v0}", v0=name))
    return "/".join(parts)


def theme_file(states, state, seen=()):
    """상태의 첫 그림 이름. 없으면 fallbackTo 를 따라가고, 그래도 없으면 None."""
    binding = states.get(state)
    if isinstance(binding, list):
        return binding[0] if binding else None
    if isinstance(binding, dict):
        if binding.get("files"):
            return binding["files"][0]
        target = binding.get("fallbackTo")
        if isinstance(target, str) and target not in seen:
            return theme_file(states, target, (*seen, state))
    return None


def box(value):
    keys = ("x", "y", "width", "height")
    if isinstance(value, dict) and all(isinstance(value.get(key), (int, float)) for key in keys) and value["width"] > 0 and value["height"] > 0:
        return tuple(float(value[key]) for key in keys)
    return None


def load(folder):
    """풀린 캐릭터 폴더를 검증해 그리는 데 필요한 정보만 돌려준다."""
    folder = Path(folder)
    if (folder / "theme.json").is_file():
        return load_theme(folder)
    if (folder / "pet.json").is_file():
        return load_pet(folder)
    raise ValueError(t("theme.json 이나 pet.json 이 없습니다."))


def display_name(value, fallback):
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def load_theme(folder):
    data = read_json(folder / "theme.json")
    states = data.get("states")
    if not isinstance(states, dict) or not theme_file(states, "idle"):
        raise ValueError(t("theme.json 에 idle 상태 그림이 없습니다."))
    files = {}
    for name, state in THEME_STATES.items():
        found = theme_file(states, state)
        files[name] = "assets/" + asset(folder / "assets", found) if found else None
    files = {name: found or files["normal"] for name, found in files.items()}
    view, content = box(data.get("viewBox")), box((data.get("layout") or {}).get("contentBox"))
    return {"kind": "theme", "folder": folder, "name": display_name(data.get("name"), folder.name), "files": files,
            "crop": crop(view, content) if view and content else None}


def crop(view, content):
    """viewBox 안에서 contentBox 가 차지하는 비율 (x, y, 너비, 높이)와 viewBox 의 세로/가로 비."""
    vx, vy, vw, vh = view
    cx, cy, cw, ch = content
    return (cx - vx) / vw, (cy - vy) / vh, cw / vw, ch / vh, vh / vw


def load_pet(folder):
    data = read_json(folder / "pet.json")
    version = data.get("spriteVersionNumber", 1)
    if version not in PET_SHEETS:
        raise ValueError(t("pet.json 의 spriteVersionNumber 는 1 이나 2 여야 합니다."))
    sheet = data.get("spritesheetPath")
    if not isinstance(sheet, str) or Path(sheet).suffix.lower() not in (".png", ".webp"):
        raise ValueError(t("pet.json 의 spritesheetPath 는 .png 나 .webp 여야 합니다."))
    sheet = asset(folder, sheet)
    if image_size(folder / sheet) != PET_SHEETS[version]:
        raise ValueError(t("스프라이트 시트 크기가 {v0}x{v1} 이어야 합니다.", v0=PET_SHEETS[version][0], v1=PET_SHEETS[version][1]))
    return {"kind": "pet", "folder": folder, "name": display_name(data.get("displayName"), folder.name), "sheet": sheet,
            "size": PET_SHEETS[version]}


def image_size(path):
    """PNG·WebP 헤더에서 (너비, 높이). 모르는 형식이면 None. GTK 가 없는 맥에서도 쓰려고 직접 읽는다."""
    with open(path, "rb") as file:
        head = file.read(30)
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    if len(head) == 30 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        chunk = head[12:16]
        if chunk == b"VP8 ":
            return int.from_bytes(head[26:28], "little") & 0x3FFF, int.from_bytes(head[28:30], "little") & 0x3FFF
        if chunk == b"VP8L":
            bits = int.from_bytes(head[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        if chunk == b"VP8X":
            return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
    return None


def installed(root=CHARACTERS_DIR):
    """(사용 가능한 캐릭터 {id: 정보}, 깨진 캐릭터 {id: 이유})."""
    good, broken = {}, {}
    for folder in sorted(root.iterdir()) if root.is_dir() else ():
        if folder.is_dir() and not folder.name.startswith("."):
            try:
                good[folder.name] = load(folder)
            except ValueError as error:
                broken[folder.name] = str(error)
    return good, broken


def remove(name, root=CHARACTERS_DIR):
    folder = root / name
    if name == ORB or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", name) or not folder.is_dir():
        raise ValueError(t("지울 수 없는 캐릭터입니다: {v0}", v0=name))
    shutil.rmtree(folder)


def page(character, state, size):
    """state 그림을 size x size 투명 페이지로. JS 없이 <img> 나 CSS 스프라이트 애니메이션만 쓴다."""
    body = theme_body(character, state, size) if character["kind"] == "theme" else pet_body(character, state, size)
    return (f'<!DOCTYPE html><html><head><style>html,body{{margin:0;width:{size}px;height:{size}px;overflow:hidden;background:transparent}}'
            f'</style></head><body>{body}</body></html>')


def url(name):
    # quote 가 따옴표와 꺾쇠까지 바꿔서 HTML 속성과 CSS url() 양쪽에 그대로 넣을 수 있다.
    return quote(name)


def theme_body(character, state, size):
    source = url(character["files"][state])
    if not character["crop"]:
        return f'<img src="{source}" style="width:{size}px;height:{size}px;object-fit:contain">'
    left, top, width, height, ratio = character["crop"]
    # contentBox 가 창에 꽉 차게 그림 전체를 키우고 옮긴다. 그림은 viewBox 비율이라고 본다(clawd 규칙).
    image_width = min(size / width, size / (height * ratio))
    image_height = image_width * ratio
    x = size / 2 - (left + width / 2) * image_width
    y = size / 2 - (top + height / 2) * image_height
    return (f'<img src="{source}" style="position:absolute;left:{x:.2f}px;top:{y:.2f}px;'
            f'width:{image_width:.2f}px;height:{image_height:.2f}px">')


def pet_body(character, state, size):
    row, durations = PET_ROWS[PET_STATES[state]]
    cell_width, cell_height = PET_CELL
    scale = min(size / cell_width, size / cell_height)
    width, height = cell_width * scale, cell_height * scale
    total = sum(durations)
    frames, elapsed = [], 0
    for index, duration in enumerate(durations):
        frames.append(f"{elapsed * 100 / total:.3f}%{{background-position:{-index * width + 0:.2f}px {-row * height + 0:.2f}px}}")
        elapsed += duration
    frames.append(f"100%{{background-position:{-(len(durations) - 1) * width + 0:.2f}px {-row * height + 0:.2f}px}}")
    return (f'<style>@keyframes pet{{{"".join(frames)}}}'
            f'.pet{{position:absolute;left:{(size - width) / 2:.2f}px;top:{(size - height) / 2:.2f}px;width:{width:.2f}px;height:{height:.2f}px;'
            f'background-image:url("{url(character["sheet"])}");background-size:{character["size"][0] * scale:.2f}px auto;'
            f'animation:pet {total}ms step-end infinite}}</style><div class="pet"></div>')
