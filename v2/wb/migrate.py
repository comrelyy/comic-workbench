# -*- coding: utf-8 -*-
"""首次使用：把 ~/Documents/comic/ 下现有的文件按作品归位（只复制，原文件不动），并导入角色库。"""
import os
import shutil

from . import files, library, storyboard, store

COMIC = os.path.expanduser("~/Documents/comic")
WORK_ID = "yanyu"
WORK_NAME = "艳遇传说"
CHAPTERS = [("fever-night", "高烧夜·背你去医院", "fever-night-piggyback"),
            ("rent-500", "房租五百", "rent-five-hundred")]


def plan(base=COMIC):
    """-> [(src_abs, 目标说明, (wid|None, dir))]"""
    items = []
    if not os.path.isdir(base):
        return items
    src = os.path.join(base, "rent-five-hundred", "source")
    for n in ("characters.md", "wardrobe.md", "style.md"):
        if os.path.exists(os.path.join(src, n)):
            items.append((os.path.join(src, n), "%s / 设定" % WORK_NAME, (WORK_ID, "设定")))
    for cid, cname, folder in CHAPTERS:
        sb = os.path.join(base, folder, "storyboard.md")
        if os.path.exists(sb):
            items.append((sb, "%s / %s" % (WORK_NAME, cname), (WORK_ID, cid)))
    for n in os.listdir(base):
        p = os.path.join(base, n)
        if n.lower().endswith(".pdf"):
            items.append((p, "%s / 原文" % WORK_NAME, (WORK_ID, "原文")))
        elif n.startswith("分镜脚本") and n.endswith(".md"):
            items.append((p, "%s / 房租五百" % WORK_NAME, (WORK_ID, "rent-500")))
    up = os.path.join(store.ROOT, "uploads")
    if os.path.isdir(up):
        for n in os.listdir(up):
            items.append((os.path.join(up, n), "未归属文件", (None, "")))
    return items


def run(base=COMIC, import_chars=True):
    log = []
    if not library.get_work(WORK_ID):
        library.create_work(WORK_NAME, wid=WORK_ID)
        for cid, cname, _ in CHAPTERS:
            w = library.get_work(WORK_ID)
            w["chapters"].append({"id": cid, "name": cname})
            library.save_work(w)
        log.append("新建作品「%s」及 %d 个篇章" % (WORK_NAME, len(CHAPTERS)))
    for src, label, (wid, d) in plan(base):
        dst_dir = os.path.join(files.FILES, wid, d) if wid else os.path.join(files.FILES, files.UN)
        dst = os.path.join(dst_dir, os.path.basename(src))
        if os.path.exists(dst):
            continue
        os.makedirs(dst_dir, exist_ok=True)
        shutil.copy2(src, dst)
        log.append("复制 %s → %s" % (os.path.relpath(src, base) if src.startswith(base) else os.path.basename(src), label))
    if import_chars:
        src = os.path.join(base, "rent-five-hundred", "source")
        if os.path.isdir(src):
            pv = library.import_preview(src, WORK_ID)
            library.import_apply(pv, WORK_ID)
            log.append("导入角色 %d 个" % len(pv["characters"]))
    # 未归属角色：character-library 下的每个文件夹
    cl = os.path.join(base, "character-library")
    if os.path.isdir(cl):
        for n in os.listdir(cl):
            d = os.path.join(cl, n)
            if not os.path.isdir(d) or library.get_char(n):
                continue
            md = os.path.join(d, "character.md")
            title = open(md, encoding="utf-8").read().splitlines()[0].lstrip("# ").strip() if os.path.exists(md) else n
            c = library.new_char(title, None, cid=n)
            c["notes"] = open(md, encoding="utf-8").read() if os.path.exists(md) else ""
            library.save_char(c)
            ref = os.path.join(d, "reference.png")
            if os.path.exists(ref):
                library.add_ref(n, ref, role="mother")
            log.append("未归属角色：%s" % title)
    # 篇章的 storyboard.md 导入成分镜
    for cid, cname, folder in CHAPTERS:
        sb = os.path.join(base, folder, "storyboard.md")
        if os.path.exists(sb):
            made = storyboard.import_markdown(WORK_ID, cid, sb)
            if made:
                log.append("分镜：%s 导入第 %s 话" % (cname, "、".join(made)))
    for name in library.apply_pending():
        log.append("%s：挂上预先放好的标准脸" % name)
    return log


def legacy_jobs(path, machine):
    """旧版工作台（Windows）的 jobs.json -> 新格式记录：id 加机器前缀，未完成的标为已丢失。
    只在 Windows 上用；Mac 上那份是从 Windows 拷来的，按约定不迁移。"""
    old = store.read_json(path)
    if not isinstance(old, dict):
        raise ValueError("读不了这个文件，或者不是旧版工作台的 jobs.json")
    out = []
    for oid, j in sorted(old.items()):
        if not isinstance(j, dict):
            continue
        st = j.get("status")
        text = j.get("input") or ""
        rec = {"id": "%s-%s" % (machine, oid), "machine": machine, "kind": "free", "legacy": True,
               "label": (text.strip().splitlines() or ["旧版任务"])[0][:40], "zh": text,
               "positive": j.get("full_prompt") or text, "negative": j.get("negative") or "",
               "images": [{"filename": i["filename"], "subfolder": i.get("subfolder") or ""}
                          for i in j.get("images") or [] if i.get("filename")],
               "seed": j.get("seed"), "pick": "none", "work": "", "chap": "", "ep": "",
               "created": j.get("started") or 0, "started": j.get("started"), "completed": j.get("started"),
               "order": j.get("started") or 0}
        if st == "success" and rec["images"]:
            rec["status"] = "success"
        elif st == "error":
            rec.update(status="error", error=str(j.get("error") or "旧版记录：出错"))
        else:
            rec.update(status="lost", error="旧版工作台里没跑完的任务")
        out.append(rec)
    return out
