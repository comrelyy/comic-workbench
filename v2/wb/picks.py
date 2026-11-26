# -*- coding: utf-8 -*-
"""选图：选用 / 淘汰；选用的图复制进 library/picks/<作品>/<篇章>/<话>/<镜>_<任务id>.png。
一镜只能选用一张：选新的，旧的自动取消（并删掉仓库里的那份拷贝，原图仍在 ComfyUI 输出目录）。"""
import os
import shutil
import time

from . import jobs, library, storyboard, store

PICKS = os.path.join(store.LIB, "picks")


def _dest(j, src):
    ext = os.path.splitext(src)[1].lower() or ".png"
    if j.get("work") and j.get("chap") and j.get("ep"):
        d = os.path.join(PICKS, j["work"], j["chap"], j["ep"])
        name = "%s_%s%s" % (str(j.get("shot_no") or "x").zfill(2), j["id"], ext)
    else:
        d = os.path.join(PICKS, j.get("work") or "_none", "unsorted")
        name = j["id"] + ext
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name)


def _unpick_file(j):
    p = j.get("picked_path")
    if p:
        ap = store.absr(p)
        # 只有 ComfyUI 输出里还有原图时才删仓库拷贝，免得删掉唯一的一份
        if os.path.exists(ap) and jobs.image_path(dict(j, picked_path=None)):
            os.remove(ap)
            return None
    return p


def set_state(jid, st):
    j = jobs.get(jid)
    if j is None:
        raise KeyError("任务不存在")
    if j.get("machine") != jobs.machine():
        raise PermissionError("这张图是 %s 那台电脑出的，请在那台电脑上选" % j.get("machine"))
    if st == "pick":
        src = jobs.image_path(j)
        if not src:
            raise FileNotFoundError("找不到这张图的文件")
        # 同一镜的其他选用取消
        if j.get("shot"):
            e = storyboard.get(j["work"], j["chap"], j["ep"])
            if e:
                try:
                    _, s = storyboard.find_shot(e, j["shot"])
                    if s.get("pick") and s["pick"] != jid:
                        old = jobs.get(s["pick"])
                        if old and old.get("machine") == jobs.machine():
                            jobs.update(old["id"], pick="none", picked_path=_unpick_file(old))
                    s["pick"] = jid
                    storyboard.save(j["work"], j["chap"], e)
                except KeyError:
                    pass
        dst = _dest(j, src)
        shutil.copy2(src, dst)
        _keep_refs(j)
        return jobs.update(jid, pick="pick", picked_path=store.rel(dst), picked_at=time.time())
    # 淘汰 / 撤销
    path = _unpick_file(j) if j.get("pick") == "pick" else j.get("picked_path")
    if j.get("shot") and j.get("pick") == "pick":
        e = storyboard.get(j["work"], j["chap"], j["ep"])
        if e:
            try:
                _, s = storyboard.find_shot(e, j["shot"])
                if s.get("pick") == jid:
                    s["pick"] = None
                    storyboard.save(j["work"], j["chap"], e)
            except KeyError:
                pass
    return jobs.update(jid, pick=st, picked_path=path)


def _keep_refs(j):
    """选用时把本机临时目录里的参考图（姿势/场景图）复制进 library/refs/，另一台电脑同步后也能看到"""
    refs, changed = [], False
    for r in j.get("refs", []):
        p = jobs._local_ref(r)
        if p and os.path.exists(p) and not store.rel(p).startswith("library/"):
            d = os.path.join(store.LIB, "refs")
            os.makedirs(d, exist_ok=True)
            dst = store.unique_path(os.path.join(d, "%s_%s" % (j["id"], os.path.basename(p))))
            shutil.copy2(p, dst)
            r, changed = store.rel(dst), True
        refs.append(r)
    if changed:
        jobs.update(j["id"], refs=refs)


def set_archive(jid, ep, shot_no):
    return jobs.update(jid, ep=str(ep).zfill(2) if ep else "", shot_no=str(shot_no).zfill(2) if shot_no else "")


def to_mother(jid, cid):
    src = jobs.image_path(jobs.get(jid))
    if not src:
        raise FileNotFoundError("找不到这张图")
    return library.add_ref(cid, src, role="mother", note="来自任务 %s" % jid)


def to_panel(jid, cid, oid, pid):
    src = jobs.image_path(jobs.get(jid))
    if not src:
        raise FileNotFoundError("找不到这张图")
    return library.set_panel(cid, oid, pid, src, jid)


def tree(wid):
    """选用图按 篇章 → 话 → 镜 排列"""
    w = library.get_work(wid) or {"chapters": []}
    picked = [j for j in jobs.all_jobs() if j.get("work") == wid and j.get("pick") == "pick" and j.get("picked_path")]
    out = []
    for ch in w["chapters"]:
        eps = {}
        for e in storyboard.list_eps(wid, ch["id"]):
            full = storyboard.get(wid, ch["id"], e["no"])
            eps[e["no"]] = {"no": e["no"], "title": e["title"],
                            "shots": [{"i": i + 1, "sid": s["id"], "pick": s.get("pick")} for i, s in enumerate(full["shots"])]}
        for j in picked:
            if j.get("chap") == ch["id"] and j.get("ep") and j["ep"] not in eps:
                eps[j["ep"]] = {"no": j["ep"], "title": "", "shots": []}
        extra = {}
        for j in picked:
            if j.get("chap") == ch["id"] and j.get("ep") in eps and not j.get("shot"):
                extra.setdefault(j["ep"], []).append(j["id"])
        out.append({"chap": ch["id"], "name": ch["name"],
                    "eps": [dict(v, extra=extra.get(k, [])) for k, v in sorted(eps.items())]})
    unsorted = [j["id"] for j in picked if not j.get("chap") or not j.get("ep")]
    return {"chapters": out, "unsorted": unsorted}
