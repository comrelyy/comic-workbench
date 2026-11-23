"""Reference composition, page versions and PDF export."""
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from wb import store


def compose_refs(paths: list, dest: Path, height: int = 1024) -> Path:
    tiles = []
    for p in paths:
        with Image.open(p) as im:
            im = im.convert("RGB")
            w = max(1, round(im.width * height / im.height))
            tiles.append(im.resize((w, height), Image.LANCZOS))
    canvas = Image.new("RGB", (sum(t.width for t in tiles), height))
    x = 0
    for t in tiles:
        canvas.paste(t, (x, 0))
        x += t.width
    dest = Path(dest)
    canvas.save(dest)
    return dest


def page_stem(page: dict) -> str:
    return f"{page['no']:02d}-page-{page['name']}"


def _page(state: dict, no: int) -> dict:
    for p in state["pages"]:
        if p["no"] == no:
            return p
    raise ValueError(f"no_such_page: {no}")


def add_versions(state: dict, no: int, files: list, seed: int, params: dict = None) -> None:
    page = _page(state, no)
    d = store.comic_root() / state["slug"]
    now = datetime.now()
    # never overwrite: if this second's names are taken, move to the next second
    while any((d / f"{page_stem(page)}-v{now:%Y%m%d-%H%M%S}-{k}.png").exists()
              for k in range(1, len(files) + 1)):
        now += timedelta(seconds=1)
    ts = now.strftime("%Y%m%d-%H%M%S")
    first_new = None
    for k, src in enumerate(files, 1):
        name = f"{page_stem(page)}-v{ts}-{k}.png"
        dest = d / name
        shutil.move(str(src), dest)
        page.setdefault("versions", []).append(
            {"file": name, "seed": seed, "created": now.isoformat(timespec="seconds"), **(params or {})})
        if first_new is None:
            first_new = name
    if first_new and not page.get("current"):
        set_current(state, state["slug"], no, first_new)


def set_current(state: dict, slug: str, no: int, file: str) -> None:
    page = _page(state, no)
    if file not in [v["file"] for v in page.get("versions", [])]:
        raise ValueError(f"unknown_version: {file}")
    d = store.comic_root() / slug
    target = d / f"{page_stem(page)}.png"
    store.backup(target)
    shutil.copyfile(d / file, target)
    page["current"] = file


def build_pdf(state: dict, slug: str) -> Path:
    pages = sorted(state["pages"], key=lambda p: p["no"])
    missing = [p["no"] for p in pages if not p.get("current")]
    if missing:
        raise ValueError(f"pages_without_current: {missing}")
    if not pages:
        raise ValueError("no_pages")
    d = store.comic_root() / slug
    imgs = []
    try:
        for p in pages:
            imgs.append(Image.open(d / f"{page_stem(p)}.png").convert("RGB"))
        out = d / f"{slug}.pdf"
        store.backup(out)
        imgs[0].save(out, save_all=True, append_images=imgs[1:])
    finally:
        for im in imgs:
            im.close()
    return out
