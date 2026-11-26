# -*- coding: utf-8 -*-
"""把各模块串起来的业务操作：建出图任务、形象卡、批量、基于这张改、任务成功后的回调。"""
import base64
import os
import re
import time

from . import comfy, config, jobs, library, prompting, storyboard, store

UPLOADS = os.path.join(store.LOCAL, "uploads")


# ---------------------------------------------------------------- 档位（full / lora8 / turbo …）
def tiers():
    cfg = config.load()["comfyui"]
    t = dict(cfg.get("tiers") or {})
    if not t and cfg.get("workflow_role"):       # 旧配置兼容
        t = {"default": {"label": "默认", "workflow": cfg["workflow_role"]}}
    return t


def default_tier():
    t = tiers()
    d = config.load()["comfyui"].get("default_tier")
    return d if d in t else (next(iter(t)) if t else "")


def resolve_tier(b):
    """出图时选的 → 本话 → 篇章 → 作品 → 本机默认；返回 (tier, 来源说明)"""
    t = tiers()
    if b.get("tier") in t:
        return b["tier"], "这次选的"
    if b.get("work") and b.get("chap") and b.get("ep"):
        e = storyboard.get(b["work"], b["chap"], b["ep"])
        if e and e.get("tier") in t:
            return e["tier"], "本话"
    w = library.get_work(b.get("work")) if b.get("work") else None
    if w and b.get("chap"):
        ch = next((c for c in w["chapters"] if c["id"] == b["chap"]), None)
        if ch and ch.get("tier") in t:
            return ch["tier"], "篇章默认"
    if w and w.get("default_tier") in t:
        return w["default_tier"], "作品默认"
    return default_tier(), "本机默认"


def workflow_path(tier=None):
    t = tiers()
    tier = tier if tier in t else default_tier()
    return (t.get(tier) or {}).get("workflow", "")


def capability(tier=None):
    wf = workflow_path(tier)
    tpl = store.read_json(store.absr(wf)) if wf else None
    if tpl is None:
        return {"ok": False, "error": "工作流模板不存在：%s（在本机设置里选）" % wf}
    try:
        api = comfy.to_api(tpl, config.load()["comfyui"]["url"])
    except Exception as e:
        return {"ok": False, "error": str(e)}
    d = comfy.describe(comfy.detect(api))
    d.update(ok=True, workflow=wf, tier=tier or default_tier())
    return d


def save_upload_b64(name, data_b64, sub="uploads"):
    d = os.path.join(store.LOCAL, sub)
    os.makedirs(d, exist_ok=True)
    p = store.unique_path(os.path.join(d, os.path.basename(name) or "upload.png"))
    with open(p, "wb") as f:
        f.write(base64.b64decode(data_b64.split(",", 1)[-1]))
    return p


def _refs_store(paths):
    return [store.rel(p) if p.startswith(store.ROOT) else p for p in paths]


# ---------------------------------------------------------------- 角色出图
def preview_role(b):
    work = library.get_work(b["work"])
    tier, tier_src = resolve_tier(b)
    cap = capability(tier)
    r = prompting.role_prompt(work, b.get("cast", []), b.get("en", ""), bool(b.get("pose")),
                              neg_ok=cap.get("negative", False) if cap.get("ok") else True)
    checks = list(r["checks"])
    if cap.get("ok"):
        if not cap["negative"]:
            checks.append(("warn", "%s，已在末尾追加正面化负面句" % cap["negative_why"]))
        n = len(r["refs"]) + (1 if b.get("pose") else 0)
        if n and not cap["refs"]:
            checks.append(("block", "当前工作流不支持参考图"))
        elif n:
            checks.append(("ok", "工作流支持参考图（images.image_1..%d）" % n))
    else:
        checks.append(("block", cap["error"]))
    blocked = r["blocked"] or any(k == "block" for k, _ in checks)
    return dict(r, checks=checks, blocked=blocked, refs=_refs_store(r["refs"]), capability=cap,
                seed_hints=seed_hints(b.get("cast", [])),
                tier=tier, tier_src=tier_src, tier_label=(tiers().get(tier) or {}).get("label", tier))


def generate_role(b):
    pv = preview_role(b)
    if pv["blocked"]:
        raise ValueError("；".join(m for k, m in pv["checks"] if k == "block"))
    refs = list(pv["refs"])
    if b.get("pose_b64"):
        refs.append(save_upload_b64(b.get("pose_name", "pose.png"), b["pose_b64"]))
    w, h = _size(b)
    names = " + ".join("%s%s" % (n["name"], "") for n in pv["ref_notes"])
    ids = []
    seed = _int(b.get("seed"))
    for k in range(max(1, int(b.get("n", 1)))):
        j = jobs.add({"kind": "image", "label": names or "角色出图", "work": b["work"], "chap": b.get("chap", ""),
                      "ep": b.get("ep", ""), "shot": b.get("shot", ""), "shot_no": b.get("shot_no", ""),
                      "cast": b.get("cast", []), "zh": b.get("zh", ""), "en": b.get("en", ""),
                      "positive": pv["positive"], "negative": pv["negative"], "refs": refs, "ref_notes": pv["ref_notes"],
                      "width": w, "height": h, "workflow": workflow_path(pv["tier"]), "tier": pv["tier"],
                      "seed": (seed + k) if seed else None, "reactor": bool(b.get("reactor"))})
        ids.append(j["id"])
    if b.get("shot"):
        e = storyboard.get(b["work"], b["chap"], b["ep"])
        if e:
            _, s = storyboard.find_shot(e, b["shot"])
            s["cands"] = s.get("cands", []) + ids
            storyboard.save(b["work"], b["chap"], e)
    return ids


def _int(v):
    try:
        return int(v) or None
    except (TypeError, ValueError):
        return None


def seed_hints(cast):
    """每个出场角色最近一张选用图的种子（同种子+相近构图，脸更可能接近）。
    从任务记录里算，不写进角色文件——两台电脑各写各的 jobs/<机器>.json，同步不会冲突。"""
    picked = sorted((j for j in jobs.all_jobs() if j.get("pick") == "pick" and j.get("seed") and j.get("kind") == "image"),
                    key=lambda j: j.get("picked_at") or j.get("completed") or 0, reverse=True)
    out = []
    for r in cast:
        c = library.get_char(r.get("cid"))
        j = next((j for j in picked if any(x.get("cid") == r.get("cid") for x in j.get("cast", []))), None) if c else None
        if j:
            out.append({"cid": c["id"], "name": c["name"], "seed": j["seed"], "job": j["id"], "tier": j.get("tier", "")})
    return out


def _size(b):
    work = library.get_work(b.get("work")) if b.get("work") else None
    dw, dh = (work or {}).get("default_size", [768, 1344])
    try:
        return int(b.get("width") or dw), int(b.get("height") or dh)
    except (TypeError, ValueError):
        return dw, dh


def shot_request(wid, chap, ep, sid, n=2, tier=None):
    e = storyboard.get(wid, chap, ep)
    i, s = storyboard.find_shot(e, sid)
    cast = [{"cid": cid, "outfit": storyboard.outfit_for(e, s, cid), "ref": "auto"} for cid in s.get("who", [])]
    return {"work": wid, "chap": chap, "ep": ep, "shot": sid, "shot_no": str(i + 1).zfill(2), "cast": cast,
            "en": s.get("en") or s.get("cz") or s.get("zh"), "zh": s.get("cz") or s.get("zh"), "n": n, "tier": tier}


# ---------------------------------------------------------------- 自由提示词 / 批量
def preview_free(b):
    work = library.get_work(b["work"]) if b.get("work") else None
    tier, tier_src = resolve_tier(b)
    cap = capability(tier)
    r = prompting.free_prompt(b.get("text", ""), b.get("style", "project"), work, neg_ok=cap.get("negative", False))
    if b.get("negative") is not None and b.get("negative") != "":
        r["negative"] = b["negative"]
    r.update(capability=cap, tier=tier, tier_src=tier_src)
    return r


def generate_free(b):
    r = preview_free(b)
    w, h = _size(b)
    ids = []
    for _ in range(max(1, int(b.get("n", 1)))):
        ids.append(jobs.add({"kind": "free", "label": (b.get("text", "")[:40] or "自由提示词"), "work": b.get("work", ""),
                             "chap": b.get("chap", ""), "ep": b.get("ep", ""), "zh": b.get("text", ""),
                             "positive": r["positive"], "negative": r["negative"], "refs": [], "width": w, "height": h,
                             "workflow": workflow_path(r["tier"]), "tier": r["tier"]})["id"])
    return ids


_LINE = re.compile(r"^((?:@\S+\s*)+)\|\s*(.*)$")


def parse_batch(wid, text):
    chars = {c["name"]: c for c in library.list_characters(wid, include_unassigned=False)}
    items = []
    for line in [l.strip() for l in (text or "").splitlines() if l.strip()]:
        m = _LINE.match(line)
        if not m:
            items.append({"free": True, "text": line})
            continue
        cast, bad = [], []
        for name, oid in re.findall(r"@([^#\s]+)(?:#(\S+))?", m.group(1)):
            c = chars.get(name)
            if not c:
                bad.append(name)
                continue
            cast.append({"cid": c["id"], "name": name, "outfit": oid or library.default_outfit(c), "ref": "auto"})
        blocked, msgs = prompting.check_rules([(library.get_char(x["cid"]), x["outfit"]) for x in cast])
        items.append({"free": False, "cast": cast, "text": m.group(2), "unknown": bad, "blocked": blocked})
    return items


def run_batch(b):
    ids, skipped = [], 0
    for it in parse_batch(b["work"], b.get("text", "")):
        base = {"work": b["work"], "chap": b.get("chap", ""), "ep": b.get("ep", ""), "n": b.get("n", 1),
                "width": b.get("width"), "height": b.get("height"), "tier": b.get("tier")}
        try:
            if it["free"]:
                ids += generate_free(dict(base, text=it["text"], style="project"))
            elif it["blocked"] or it["unknown"]:
                skipped += 1
            else:
                ids += generate_role(dict(base, cast=it["cast"], en=it["text"]))
        except ValueError:
            skipped += 1
    return ids, skipped


# ---------------------------------------------------------------- 基于这张改
def tweak(jid, extra_en, n=2, lock_seed=True):
    j = jobs.get(jid)
    pos = j["positive"]
    if extra_en:
        if j.get("en") and j["en"] in pos:
            pos = pos.replace(j["en"], j["en"].rstrip(". ") + ". " + extra_en.strip(), 1)
        else:
            lines = pos.split("\n")
            lines.insert(min(2, len(lines)), extra_en.strip())
            pos = "\n".join(lines)
    ids = []
    for k in range(max(1, int(n))):
        nj = jobs.retry(jid, positive=pos, en=(j.get("en", "") + " " + (extra_en or "")).strip(),
                        seed=(j.get("seed") + k) if lock_seed and j.get("seed") else None, tweak_of=jid)
        ids.append(nj["id"])
    if j.get("shot"):
        e = storyboard.get(j["work"], j["chap"], j["ep"])
        if e:
            _, s = storyboard.find_shot(e, j["shot"])
            s["cands"] = s.get("cands", []) + ids
            storyboard.save(j["work"], j["chap"], e)
    return ids


# ---------------------------------------------------------------- 形象卡
def card_generate(wid, cid, oid, panels, tier=None):
    work = library.get_work(wid)
    tier, _ = resolve_tier({"tier": tier, "work": wid})
    c = library.get_char(cid)
    if prompting.ref_mode(c) == "face" and not library.mother(c) and not prompting.face_ref(c):
        raise ValueError("%s 设成了用脸部参考图，但还没有母图或脸部截图" % c["name"])
    cap = capability(tier)
    ids = []
    card = library.get_card(cid, oid)
    for pid in panels:
        pp = prompting.card_panel_prompt(work, c, oid, pid, neg_ok=cap.get("negative", False))
        j = jobs.add({"kind": "card", "label": "%s · %s · %s" % (c["name"], library.outfit(c, oid).get("zh", oid)[:10], pid),
                      "work": wid, "card": {"cid": cid, "oid": str(oid), "pid": pid},
                      "positive": pp["positive"], "negative": pp["negative"], "refs": _refs_store(pp["refs"]),
                      "width": pp["w"], "height": pp["h"], "workflow": workflow_path(tier), "tier": tier})
        card["panels"].setdefault(pid, {"history": []})["history"].append(j["id"])
        ids.append(j["id"])
    library.save_card(cid, oid, card)
    return ids


def on_job_success(j):
    if j.get("kind") == "card" and j.get("card"):
        c = j["card"]
        if not library.panel_file(c["cid"], c["oid"], c["pid"]):
            src = jobs.image_path(j)
            if src:
                library.set_panel(c["cid"], c["oid"], c["pid"], src, j["id"])


jobs.on_success(on_job_success)


def card_state(cid, oid):
    tpl = prompting.card_template()
    card = library.get_card(cid, oid)
    out = []
    for p in tpl["panels"]:
        info = card["panels"].get(p["id"], {})
        hist = [jobs.get(x) for x in info.get("history", [])]
        hist = [{"id": h["id"], "status": h["status"], "error": h.get("error")} for h in hist if h]
        running = any(h["status"] in jobs.ACTIVE for h in hist)
        out.append({"id": p["id"], "label": p["label"], "file": info.get("file") if info.get("file") and
                    os.path.exists(store.absr(info["file"])) else None, "job": info.get("job"),
                    "history": hist, "running": running, "key": p["id"] in tpl["key_panels"]})
    return {"panels": out, "sheet": card.get("sheet"), "key_panels": tpl["key_panels"]}


def key_ready(cid, oid):
    tpl = prompting.card_template()
    return all(library.panel_file(cid, oid, p) for p in tpl["key_panels"])
