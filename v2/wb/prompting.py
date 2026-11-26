# -*- coding: utf-8 -*-
"""提示词拼接：角色出图（多人）、形象卡格子、自由提示词；同框规则检查。

拼接顺序（文档规定）：画风行 → 构图 → 每个角色「参考说明 + 身份段 + Outfit 行」→ 姿势参考说明 → 正面化负面句
"""
import os
import re

from . import library, store

CARD_TPL = store.path("templates", "cards", "simple-8.json")
STYLES_FILE = store.path("templates", "styles.json")


def noun(c):
    ident = (c.get("identity") or "").lower()
    if c.get("gender") == "male" or re.search(r"\b(man|boy|graduate, tall slim man)\b", ident):
        return "the man"
    if c.get("child"):
        return "the little boy" if c.get("gender") == "male" else "the little girl"
    return "the woman"


def outfit_line(c, oid, variant=None):
    o = library.outfit(c, oid)
    if variant:
        v = next((v for v in o.get("variants", []) if v["id"] == variant), None)
        if v:
            return v["line"]
    return o.get("line", "")


def pick_ref(c, oid, panel="face"):
    """-> (abs_path or None, 来源说明, 是否会照搬整张图)

    2026-11-26 在 Mac 上实测（Qwen-Image 2.1 + TextEncodeQwenImage21 参考图）：
    整张图当参考，模型会照搬那张图的衣服、姿势和背景，提示词写"忽略衣服"也没用；
    只给头部截图则能锁脸、又照着提示词画。所以默认只用脸部参考图，整张图要用户明确选。"""
    face = face_ref(c)
    if panel in (None, "", "face"):
        if face:
            return face, "脸部参考图", False
        f = library.panel_file(c["id"], oid, "bust") or library.panel_file(c["id"], oid, "front")
        if f:
            return f, "形象卡（整张）", True
        m = library.mother(c)
        return (m, "母图（整张）", True) if m else (None, "无参考图", False)
    if panel == "mother":
        m = library.mother(c)
        return (m, "母图（整张）", True) if m else (None, "无参考图", False)
    f = library.panel_file(c["id"], oid, panel)
    if f:
        return f, "形象卡 · %s（整张）" % panel, True
    return pick_ref(c, oid, "face")


def ref_mode(c):
    """角色默认参考方式：none（默认，不带参考图）/ face（脸部截图）。
    2026-11-26 三个种子对比实测：截头部当参考会把短发带成长发、偶尔不听场景；
    不带参考图时文字写明的发型等特征最可靠。所以默认不带参考图。"""
    return "face" if c.get("ref_mode") == "face" else "none"


def std_face(c):
    """标准脸（绝对路径）或 None：用户认定的"这个角色长这样"，换脸源也用它"""
    return next((store.absr(r["file"]) for r in c.get("refs", []) if r.get("role") == "std"
                 and os.path.exists(store.absr(r["file"]))), None)


def face_ref(c):
    return next((store.absr(r["file"]) for r in c.get("refs", []) if r.get("role") == "face"
                 and os.path.exists(store.absr(r["file"]))), None)


def check_rules(cast_chars):
    """cast_chars: [(character, outfit_id)] -> (blocked: bool, messages)
    硬规则：画面里有孩子时，其他人只能穿非性感服装（adult_only=False 且没标孩子同框禁用）。"""
    msgs, blocked = [], False
    kids = [c for c, _ in cast_chars if c.get("child")]
    if kids:
        bad = []
        for c, oid in cast_chars:
            if c.get("child"):
                continue
            o = library.outfit(c, oid)
            if o.get("adult_only") or o.get("child_banned"):
                bad.append("%s「%s」" % (c["name"], (o.get("zh") or str(oid))[:14]))
        if bad:
            blocked = True
            msgs.append(("block", "%s（孩子）同框：%s 是性感服装，不能提交。请换成日常服装。" % (kids[0]["name"], "、".join(bad))))
        else:
            msgs.append(("ok", "%s（孩子）同框：所有人都是日常服装" % kids[0]["name"]))
    ids = [c["id"] for c, _ in cast_chars]
    if len(ids) != len(set(ids)):
        msgs.append(("warn", "同一角色出现了两次"))
    return blocked, msgs


def role_prompt(work, cast, composition_en, pose_ref=False, neg_ok=True, extra_negative=None):
    """cast: [{"cid","outfit","variant"?,"ref": panel id or 'mother' or 'none'}]
    -> dict(positive, negative, refs=[abs], ref_notes, checks, blocked)"""
    chars = [(library.get_char(r["cid"]), str(r.get("outfit") or "")) for r in cast]
    if any(c is None for c, _ in chars):
        raise ValueError("角色不存在")
    blocked, checks = check_rules(chars)
    parts = [work.get("style_line", ""), composition_en.strip()]
    refs, notes = [], []
    for (c, oid), r in zip(chars, cast):
        oid = oid or library.default_outfit(c)
        ref = r.get("ref") or "auto"
        if ref == "auto":
            ref = ref_mode(c)
        path, src, leak = (None, "不用参考图", False) if ref == "none" else pick_ref(c, oid, ref)
        lead = ""
        if path:
            refs.append(path)
            n = len(refs)
            who = c.get("en_name") or c["name"]
            lead = "%s is %s in image %d — same face, same hair. " % (who, noun(c), n)
            notes.append({"cid": c["id"], "name": c["name"], "image": n, "source": src, "leak": leak, "file": store.rel(path)})
            if leak:
                checks.append(("warn", "%s 用的是整张图当参考（%s），模型会照搬那张图的衣服、姿势和背景；"
                                       "建议在角色库「从母图截取脸部」，只用脸部参考" % (c["name"], src)))
        else:
            notes.append({"cid": c["id"], "name": c["name"], "image": None, "source": src, "leak": False, "file": None})
        parts.append((lead + (c.get("identity") or "") + " " + outfit_line(c, oid, r.get("variant"))).strip())
    if pose_ref:
        parts.append("Use image %d only as a reference for pose and scene layout, not for faces or clothing." % (len(refs) + 1))
    if not neg_ok:
        parts.append(work.get("positive_negative_sentence", ""))
    neg = [work.get("negative", "")]
    for c, oid in chars:
        neg += library.outfit(c, oid or library.default_outfit(c)).get("neg_required", [])
    neg += list(extra_negative or [])
    return {"positive": "\n".join(p for p in parts if p), "negative": ", ".join(t for t in neg if t),
            "refs": refs, "ref_notes": notes, "checks": checks, "blocked": blocked}


def card_template():
    return store.read_json(CARD_TPL)


def card_panel_prompt(work, c, oid, pid, neg_ok=True):
    tpl = card_template()
    p = next(p for p in tpl["panels"] if p["id"] == pid)
    ident = c.get("identity") or ""
    if p.get("drop_expression"):
        ident = re.split(r"\s*Expression:", ident)[0]
    face = face_ref(c)
    ref = (face or library.mother(c)) if ref_mode(c) == "face" else None
    leak = bool(ref) and not face
    lead = ("%s is %s in the reference image — same face, same hair.\n" % (c.get("en_name") or c["name"], noun(c))) if ref else ""
    parts = [work.get("style_line", ""),
             "Character reference sheet panel, a single figure only, %s, %s." % (tpl["background"], p["view"]),
             lead + ident, outfit_line(c, oid)]
    if not neg_ok:
        parts.append(work.get("positive_negative_sentence", ""))
    neg = ", ".join([work.get("negative", "")] + library.outfit(c, oid).get("neg_required", []))
    return {"positive": "\n".join(x for x in parts if x), "negative": neg, "refs": [ref] if ref else [],
            "w": p["w"], "h": p["h"], "leak": leak}


# ---------------------------------------------------------------- 自由提示词
def styles():
    return store.read_json(STYLES_FILE, {})


def free_prompt(text, style_key, work=None, neg_ok=True):
    t = (text or "").strip()
    low = t.lower()
    sigs = ["semi-realistic 2.5d", "2.5d semi-realistic"] + [v["head"].split(",")[0].strip().lower()
                                                            for v in styles().values() if v.get("head")]
    if style_key == "none" or any(s and s in low for s in sigs):
        head, tail = "", ""
    elif style_key == "project" and work:
        head, tail = work.get("style_line", "") + "\n", ""
    else:
        st = styles().get(style_key) or {}
        head, tail = st.get("head", ""), st.get("tail", "")
    pos = head + t + tail
    if not neg_ok and work:
        pos += "\n" + work.get("positive_negative_sentence", "")
    if style_key == "project" and work:
        neg = work.get("negative", "")
    else:
        neg = (styles().get(style_key) or {}).get("negative", "")
    return {"positive": pos, "negative": neg, "wrapped": bool(head)}
