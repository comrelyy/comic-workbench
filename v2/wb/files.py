# -*- coding: utf-8 -*-
"""文件库：library/files/<作品>/<目录>/...；未归属在 library/files/_unassigned/；公共模板 = templates/。"""
import os
import shutil
import time

from . import config, library, store

FILES = os.path.join(store.LIB, "files")
UN = "_unassigned"
TEXT_EXT = (".txt", ".md", ".json", ".csv", ".log")
MAX_TEXT = 4 * 1024 * 1024


def _entry(p):
    st = os.stat(p)
    return {"name": os.path.basename(p), "path": store.rel(p), "size": st.st_size,
            "time": time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime))}


def _list(d):
    if not os.path.isdir(d):
        return []
    return [_entry(os.path.join(d, f)) for f in sorted(os.listdir(d))
            if not f.startswith(".") and os.path.isfile(os.path.join(d, f))]


def dirs_for(wid):
    w = library.get_work(wid) or {"chapters": []}
    base = os.path.join(FILES, wid)
    extra = sorted(x for x in os.listdir(base) if os.path.isdir(os.path.join(base, x))) if os.path.isdir(base) else []
    names = ["原文", "设定"] + [c["id"] for c in w["chapters"]]
    return names + [x for x in extra if x not in names]


def tree(wid):
    w = library.get_work(wid) or {"chapters": []}
    chap_names = {c["id"]: c["name"] for c in w["chapters"]}
    return {"dirs": [{"dir": d, "label": chap_names.get(d, d), "chapter": d in chap_names,
                      "files": _list(os.path.join(FILES, wid, d))} for d in dirs_for(wid)],
            "unassigned": _list(os.path.join(FILES, UN)),
            "templates": [e for e in _list(store.path("templates")) if e["name"].endswith((".txt", ".md"))]}


def read(relpath):
    p = store.absr(relpath)
    if not p.lower().endswith(TEXT_EXT):
        tip = "PDF 不能直接预览；要生成分镜，先把需要的章节文字复制出来粘贴到「分镜」里。" if p.lower().endswith(".pdf") else ""
        return {"content": "（%s 不是文本文件，%.1f MB）\n%s" % (os.path.basename(p), os.path.getsize(p) / 2 ** 20, tip), "binary": True}
    if os.path.getsize(p) > MAX_TEXT:
        return {"content": "（文件太大，超过 4MB，不能预览）", "binary": True}
    raw = open(p, "rb").read()
    try:
        return {"content": raw.decode("utf-8")}
    except UnicodeDecodeError:
        return {"content": raw.decode("gbk", errors="replace")}


def write_text(relpath, content):
    p = store.absr(relpath)
    if not (p.startswith(FILES) or p.startswith(store.path("templates"))):
        raise PermissionError("只能编辑文件库和模板里的文件")
    with open(p, "w", encoding="utf-8") as f:
        f.write(content)


def save_upload(wid, d, name, data):
    base = os.path.join(FILES, UN) if not wid else os.path.join(FILES, wid, store.slug(d))
    os.makedirs(base, exist_ok=True)
    p = store.unique_path(os.path.join(base, os.path.basename(name)))
    with open(p, "wb") as f:
        f.write(data)
    return store.rel(p)


def move(relpath, wid, d):
    src = store.absr(relpath)
    dst_dir = os.path.join(FILES, wid, store.slug(d))
    os.makedirs(dst_dir, exist_ok=True)
    dst = store.unique_path(os.path.join(dst_dir, os.path.basename(src)))
    shutil.move(src, dst)
    return store.rel(dst)


def delete(relpath):
    p = store.absr(relpath)
    if not p.startswith(FILES):
        raise PermissionError("只能删除文件库里的文件")
    os.remove(p)


def make_dir(wid, d):
    os.makedirs(os.path.join(FILES, wid, store.slug(d)), exist_ok=True)


# ---------------------------------------------------------------- 本机目录（只读浏览）
def roots():
    return [config.expand(d) for d in config.load().get("browse_dirs", []) if os.path.isdir(config.expand(d))]


def _allowed(p):
    p = os.path.realpath(p)
    return any(p == r or p.startswith(os.path.realpath(r) + os.sep) for r in map(os.path.realpath, roots()))


def browse(p=""):
    if not p:
        return {"roots": roots()}
    if not _allowed(p):
        return {"error": "只能浏览本机设置里列出的目录"}
    if os.path.isdir(p):
        items = []
        for n in sorted(os.listdir(p)):
            if n.startswith("."):
                continue
            fp = os.path.join(p, n)
            items.append({"name": n, "path": fp, "dir": os.path.isdir(fp),
                          "size": os.path.getsize(fp) if os.path.isfile(fp) else 0})
        items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
        return {"path": p, "parent": os.path.dirname(p), "items": items}
    return {"error": "不是目录"}


def browse_file(p):
    """本机目录里的文件（用于预览图片 / 文本）"""
    if not _allowed(p) or not os.path.isfile(p):
        raise PermissionError("不允许")
    return p


def copy_in(p, wid, d):
    if not _allowed(p):
        raise PermissionError("只能从本机设置里列出的目录复制")
    dst_dir = os.path.join(FILES, wid, store.slug(d)) if wid else os.path.join(FILES, UN)
    os.makedirs(dst_dir, exist_ok=True)
    dst = store.unique_path(os.path.join(dst_dir, os.path.basename(p)))
    shutil.copy2(p, dst)
    return store.rel(dst)
