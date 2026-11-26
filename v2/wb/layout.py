# -*- coding: utf-8 -*-
"""形象卡拼版（简版 8 格）：左侧 4 张全身，右上半身大像，右下 3 张小图；灰底、不写字。需要 Pillow。"""
import os

from . import library, store

G = 14          # 格间距
FULL = (420, 735)
BG = (141, 141, 143)


def available():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


def _cover(im, w, h):
    from PIL import Image
    r = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * r)), max(h, int(im.height * r))), Image.LANCZOS)
    x = (im.width - w) // 2
    y = 0 if im.height > h * 1.15 else (im.height - h) // 2   # 竖图优先保留头部
    return im.crop((x, y, x + w, y + h))


def render(cid, oid):
    from PIL import Image, ImageDraw
    fw, fh = FULL
    sq = int((fh - G - 2 * G * 1152 / 896) / (1 + 3 * 1152 / 896))
    bw = 3 * sq + 2 * G
    bh = fh - G - sq
    W = G + 4 * (fw + G) + bw + G
    H = G * 2 + fh
    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    slots = {}
    x = G
    for pid in ("front", "side", "back", "tq"):
        slots[pid] = (x, G, fw, fh)
        x += fw + G
    slots["bust"] = (x, G, bw, bh)
    for i, pid in enumerate(("smile", "profile", "detail")):
        slots[pid] = (x + i * (sq + G), G + bh + G, sq, sq)
    missing = []
    for pid, (px, py, w, h) in slots.items():
        f = library.panel_file(cid, oid, pid)
        if f:
            canvas.paste(_cover(Image.open(f).convert("RGB"), w, h), (px, py))
        else:
            missing.append(pid)
            draw.rectangle([px, py, px + w, py + h], fill=(163, 163, 165))
    out = os.path.join(library.card_dir(cid, oid), "card.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    canvas.save(out)
    card = library.get_card(cid, oid)
    card["sheet"] = store.rel(out)
    library.save_card(cid, oid, card)
    return {"file": store.rel(out), "missing": missing}
