"""Chapter storage under COMIC_ROOT."""
import json
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# serialises load->modify->save of chapter state across HTTP handlers and job finish
CHAPTER_LOCK = threading.RLock()
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

DEFAULTS = {
    "width": 832, "height": 1472, "steps": 40, "cfg": 5.0,
    "sampler": "er_sde", "scheduler": "simple", "denoise": 1.0,
    "seed": 20261121, "mode": "turbo", "count": 1,
    "style": "", "negative": "",
}


def comic_root() -> Path:
    return Path(os.environ.get("COMIC_ROOT") or "~/Documents/comic").expanduser()


def backup(path: Path):
    path = Path(path)
    if not path.exists():
        return None
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:
        suffix = "" if n == 1 else f"-{n}"
        dest = path.with_name(f"{path.stem}-backup-{ts}{suffix}{path.suffix}")
        if not dest.exists():
            break
        n += 1
    shutil.copy2(path, dest)
    return dest


def _write_state(d: Path, state: dict) -> None:
    """Write to a temp file in the same dir, then os.replace: workbench.json is never left half-written."""
    data = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".workbench-", suffix=".tmp")
    try:
        target = d / "workbench.json"
        os.chmod(tmp, target.stat().st_mode & 0o777 if target.exists() else 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        os.unlink(tmp)  # our own temp file only; workbench.json is untouched
        raise


def create_chapter(slug: str, title: str, text: str) -> dict:
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise ValueError("bad_slug")
    d = comic_root() / slug
    if d.exists():
        raise FileExistsError(slug)
    d.mkdir(parents=True)
    (d / "source.txt").write_text(text, encoding="utf-8")
    state = {"slug": slug, "title": title, "characters": [], "pages": [],
             "defaults": dict(DEFAULTS)}
    _write_state(d, state)
    return state


def load_chapter(slug: str) -> dict:
    return json.loads(
        (comic_root() / slug / "workbench.json").read_text(encoding="utf-8"))


def save_chapter(state: dict) -> None:
    d = comic_root() / state["slug"]
    backup(d / "workbench.json")
    _write_state(d, state)


def list_chapters() -> list:
    root = comic_root()
    out = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name == "character-library":
            continue
        wb = d / "workbench.json"
        if wb.exists():
            try:
                state = json.loads(wb.read_text(encoding="utf-8"))
                title = state.get("title", d.name)
            except (ValueError, AttributeError):  # truncated/invalid JSON must not take the whole list down
                out.append({"slug": d.name, "title": d.name, "editable": False, "error": "corrupt"})
                continue
            out.append({"slug": d.name, "title": title, "editable": True})
        else:
            out.append({"slug": d.name, "title": d.name, "editable": False})
    return out


def legacy_files(slug: str) -> dict:
    d = comic_root() / slug
    images, pdfs = [], []
    for p in sorted(d.iterdir()):
        if not p.is_file() or "-backup-" in p.name:
            continue
        ext = p.suffix.lower()
        if ext in IMAGE_EXTS:
            images.append(p.name)
        elif ext == ".pdf":
            pdfs.append(p.name)
    return {"images": images, "pdfs": pdfs}


def list_library() -> list:
    lib = comic_root() / "character-library"
    out = []
    if not lib.is_dir():
        return out
    for d in sorted(lib.iterdir()):
        if not (d / "reference.png").is_file():
            continue
        md = d / "character.md"
        out.append({
            "name": d.name,
            "description": md.read_text(encoding="utf-8") if md.exists() else "",
            "image": f"character-library/{d.name}/reference.png",
        })
    return out
