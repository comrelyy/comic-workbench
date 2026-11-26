# -*- coding: utf-8 -*-
"""角色库：作品（含篇章）、角色、服装、参考图、形象卡；以及从角色文档导入。

目录：
  library/projects/<作品id>/project.json
  library/characters/<角色id>/character.json   + refs/
  library/cards/<角色id>/<服装id>/card.json      + panels/
"""
import os
import re
import shutil
import time

from . import store

PROJ = os.path.join(store.LIB, "projects")
CHARS = os.path.join(store.LIB, "characters")
CARDS = os.path.join(store.LIB, "cards")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")

# 文档里没有拼音时用的对照（角色 id、英文名、分镜里的常见称呼）
KNOWN = {
    "许蓉": ("xurong", "Xu Rong", ["蓉姐", "许蓉", "她"]),
    "李伟杰": ("liweijie", "Li Weijie", ["阿杰", "伟杰", "李伟杰", "他"]),
    "苏可可": ("sukeke", "Su Keke", ["可可", "苏可可"]),
    "沈梦离": ("shenmengli", "Shen Mengli", ["梦离", "沈梦离"]),
    "林若彤": ("linruotong", "Lin Ruotong", ["若彤", "林若彤"]),
    "露露": ("lulu", "Lulu", ["露露"]),
    "柳玉": ("liuyu", "Liu Yu", ["柳玉", "玉姐"]),
    "诗诗": ("shishi", "Shishi", ["诗诗"]),
}
OUTFIT_LABEL = {"signature": "设定服装", "office": "职业装", "home": "家居服"}


# ---------------------------------------------------------------- 作品 / 篇章
def list_works():
    out = []
    if os.path.isdir(PROJ):
        for d in sorted(os.listdir(PROJ)):
            w = store.read_json(os.path.join(PROJ, d, "project.json"))
            if w:
                out.append(w)
    return out


def get_work(wid):
    return store.read_json(os.path.join(PROJ, wid, "project.json"))


def save_work(w):
    store.write_json(os.path.join(PROJ, w["id"], "project.json"), w)
    return w


def create_work(name, first_chapter="", copy_from=None, wid=None):
    wid = wid or store.slug(name)
    if get_work(wid):
        raise ValueError("作品已存在：%s" % name)
    src = get_work(copy_from) if copy_from else None
    w = {"id": wid, "name": name,
         "style_line": src["style_line"] if src else "",
         "negative": src["negative"] if src else "",
         "positive_negative_sentence": (src or {}).get("positive_negative_sentence",
                                                      "No outlines, no film grain, no text or watermark, clean rendering, vivid warm colors, natural hands with five fingers."),
         "dialogue_rule": (src or {}).get("dialogue_rule", ""),
         "default_size": (src or {}).get("default_size", [768, 1344]),
         "chapters": [], "created": time.time()}
    if first_chapter:
        w["chapters"].append({"id": store.slug(first_chapter), "name": first_chapter})
    return save_work(w)


def add_chapter(wid, name):
    w = get_work(wid)
    cid = store.slug(name)
    if any(c["id"] == cid for c in w["chapters"]):
        raise ValueError("篇章已存在：%s" % name)
    w["chapters"].append({"id": cid, "name": name})
    return save_work(w)


# ---------------------------------------------------------------- 角色
def list_characters(wid=None, include_unassigned=True):
    out = []
    if os.path.isdir(CHARS):
        for d in sorted(os.listdir(CHARS)):
            c = store.read_json(os.path.join(CHARS, d, "character.json"))
            if not c:
                continue
            if wid is None or c.get("project") == wid or (include_unassigned and not c.get("project")):
                out.append(c)
    out.sort(key=lambda c: (c.get("order", 999), c["id"]))
    return out


def get_char(cid):
    return store.read_json(os.path.join(CHARS, cid, "character.json"))


def save_char(c):
    store.write_json(os.path.join(CHARS, c["id"], "character.json"), c)
    return c


def new_char(name, wid, cid=None, en_name="", identity=""):
    cid = cid or KNOWN.get(name, (store.slug(name),))[0]
    if get_char(cid):
        raise ValueError("角色已存在：%s" % name)
    return save_char({"id": cid, "name": name, "en_name": en_name or KNOWN.get(name, ("", name))[1],
                      "project": wid, "identity": identity, "aliases": [name], "notes": "",
                      "gender": "", "refs": [], "rules": [], "imported": {},
                      "outfits": [{"id": "default", "zh": "默认（不额外指定服装）", "line": "", "note": "", "adult_only": False,
                                   "neg_required": [], "neg_suggested": [], "variants": []}]})


def outfit(c, oid):
    oid = str(oid)
    for o in c.get("outfits", []):
        if str(o["id"]) == oid:
            return o
    return c["outfits"][0] if c.get("outfits") else {"id": "", "zh": "（未设置服装）", "line": "", "adult_only": False,
                                                       "neg_required": [], "neg_suggested": [], "variants": []}


def default_outfit(c):
    return str(c["outfits"][0]["id"]) if c.get("outfits") else ""


def mother(c):
    """母图（绝对路径）或 None"""
    for r in c.get("refs", []):
        if r.get("role") == "mother" and os.path.exists(store.absr(r["file"])):
            return store.absr(r["file"])
    return None


def add_ref(cid, src_path, role="ref", note=""):
    """把一张图复制进角色的 refs/；role=mother 时取代原母图"""
    c = get_char(cid)
    ext = os.path.splitext(src_path)[1].lower()
    if ext not in IMG_EXT:
        raise ValueError("只支持 PNG/JPG/WebP")
    d = os.path.join(CHARS, cid, "refs")
    os.makedirs(d, exist_ok=True)
    dst = store.unique_path(os.path.join(d, os.path.basename(src_path)))
    shutil.copy2(src_path, dst)
    if role in SOLO_ROLES:
        for r in c["refs"]:
            if r.get("role") == role:
                r["role"] = "ref"
    c["refs"].append({"file": store.rel(dst), "role": role, "note": note or os.path.basename(src_path)})
    save_char(c)
    if role == "mother" and not any(r.get("role") == "face" for r in c["refs"]):
        auto_face(cid, dst)
    return get_char(cid)


def remember_seed(cid, job):
    """选用一张图时记下它的种子，下次出这个角色时推荐（最近的在前，最多 5 个）"""
    c = get_char(cid)
    if not c or not job.get("seed"):
        return
    oid = next((str(r.get("outfit") or "") for r in job.get("cast", []) if r.get("cid") == cid), "")
    seeds = [s for s in c.get("seeds", []) if s.get("seed") != job["seed"]]
    seeds.insert(0, {"seed": job["seed"], "job": job["id"], "tier": job.get("tier", ""), "outfit": oid})
    c["seeds"] = seeds[:5]
    save_char(c)


PENDING = os.path.join(store.LIB, "_pending_refs.json")


def apply_pending():
    """把预先放好的参考图（按角色名）在角色建好后挂上去，挂上一条删一条"""
    items = store.read_json(PENDING, [])
    if not items:
        return []
    left, done = [], []
    by_name = {c["name"]: c for c in list_characters()}
    for it in items:
        c = by_name.get(it["name"])
        src = store.absr(it["file"])
        if not c or not os.path.exists(src):
            left.append(it)
            continue
        add_ref(c["id"], src, role=it.get("role", "ref"), note=it.get("note", ""))
        os.remove(src)
        done.append(it["name"])
    if left:
        store.write_json(PENDING, left)
    else:
        os.remove(PENDING)
    return done


def auto_face(cid, src):
    """设了母图、还没有脸部参考图时，按图的比例粗略截一张头部（用户可在界面上重新框选）"""
    try:
        from PIL import Image
    except ImportError:
        return None
    im = Image.open(src).convert("RGB")
    w, h = im.size
    if w < 64 or h < 64:
        return None
    box = (0.16, 0.0, 0.5, 0.28) if h / w > 1.45 else (0.18, 0.0, 0.64, 0.55)   # 全身竖图 / 半身或方图
    crop = im.crop((int(box[0] * w), int(box[1] * h), int((box[0] + box[2]) * w), int((box[1] + box[3]) * h)))
    d = os.path.join(CHARS, cid, "refs")
    dst = store.unique_path(os.path.join(d, "face-auto.png"))
    crop.save(dst)
    c = get_char(cid)
    c["refs"].append({"file": store.rel(dst), "role": "face", "note": "从母图自动截的头部（可重新框选）", "auto": True})
    return save_char(c)


SOLO_ROLES = ("mother", "std")   # 每个角色只能有一张


def set_ref_role(cid, file, role):
    c = get_char(cid)
    for r in c["refs"]:
        if role in SOLO_ROLES and r.get("role") == role:
            r["role"] = "ref"
    for r in c["refs"]:
        if r["file"] == file:
            r["role"] = role
    return save_char(c)


def assign(cid, wid):
    c = get_char(cid)
    c["project"] = wid
    return save_char(c)


def find_by_alias(text, chars):
    """在一段中文里找出现的角色（按称呼最长优先），返回 id 列表"""
    hits = []
    for c in chars:
        for a in sorted(set(c.get("aliases", []) + [c["name"]]), key=len, reverse=True):
            if a and a in text:
                hits.append(c["id"])
                break
    return hits


# ---------------------------------------------------------------- 形象卡
def card_dir(cid, oid):
    return os.path.join(CARDS, cid, str(oid))


def get_card(cid, oid):
    return store.read_json(os.path.join(card_dir(cid, oid), "card.json"), {"panels": {}})


def save_card(cid, oid, card):
    store.write_json(os.path.join(card_dir(cid, oid), "card.json"), card)


def set_panel(cid, oid, pid, src_abs, job_id=None):
    d = os.path.join(card_dir(cid, oid), "panels")
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, pid + os.path.splitext(src_abs)[1].lower())
    shutil.copy2(src_abs, dst)
    card = get_card(cid, oid)
    p = card["panels"].setdefault(pid, {"history": []})
    p["file"] = store.rel(dst)
    p["job"] = job_id
    p["updated"] = time.time()
    save_card(cid, oid, card)
    return card


def panel_file(cid, oid, pid):
    p = get_card(cid, oid)["panels"].get(pid) or {}
    f = p.get("file")
    return store.absr(f) if f and os.path.exists(store.absr(f)) else None


# ---------------------------------------------------------------- 从文档导入
def _sections(text, level="## "):
    out, cur, buf = [], None, []
    for line in text.splitlines():
        if line.startswith(level) and not line.startswith(level + "#"):
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = line[len(level):].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


def _neg_terms(s):
    return [t.strip() for t in re.split(r"[,，]", s) if re.match(r"^[A-Za-z][A-Za-z \-']*$", t.strip())]


def parse_style(text):
    def after(head):
        if head not in text:
            return ""
        rest = text.split(head, 1)[1].lstrip("\n")
        return rest.split("\n")[0].strip()
    return {"style_line": after("# 风格块（全作通用）"),
            "dialogue_rule": after("# 文字规则（压成一句）"),
            "negative": after("# Negative prompt（全作通用，否定项只放这里）")}


def parse_characters(text):
    chars = []
    for name, body in _sections(text):
        name = name.split("（")[0].strip()
        ident = ""
        if "### 身份（逐字复用）" in body:
            ident = body.split("### 身份（逐字复用）", 1)[1].strip().split("\n")[0].strip()
        else:
            first = body.strip().split("\n")[0].strip() if body.strip() else ""
            if re.match(r"^[A-Za-z]", first) or re.match(r"^\d+-year-old", first):
                ident = first
        notes = body.split("###")[0].strip()
        outfits = []
        if "### 设定图专用细节" in body:
            for line in body.split("### 设定图专用细节", 1)[1].splitlines():
                m = re.match(r"^(Signature outfit|Office outfit|Home outfit|Outfit)[^:：]*[:：]\s*(.+)$", line.strip())
                if m:
                    key = {"Office outfit": "office", "Home outfit": "home"}.get(m.group(1), "signature")
                    outfits.append({"id": key, "zh": OUTFIT_LABEL[key], "line": "Outfit: " + m.group(2).strip(),
                                    "adult_only": True if key != "signature" else None, "neg_required": [], "neg_suggested": [],
                                    "variants": [], "note": ""})
        void = re.findall(r"characters/([\w\-]+\.(?:png|jpg|jpeg))", " ".join(l for l in notes.splitlines() if "作废" in l))
        rules = []
        if re.search(r"不使用衣橱里的性感服装|性感服装与孩子不同框", body):
            rules.append({"type": "modest_with_child", "text": "孩子同框时所有人只能穿日常（非性感）服装"})
        en = ""
        m = re.match(r"^([A-Z][a-z]+(?: [A-Z][a-z]+)*),", ident)
        if m:
            en = m.group(1)
        # 孩子：身份段里年龄 < 14，或备注开头写着「N 岁小女孩/小男孩」
        m_age = re.search(r"(\d+)-year-old", ident)
        child = bool(m_age and int(m_age.group(1)) < 14) or bool(re.search(r"\d+\s*岁小(女|男)孩", notes.split("\n")[0] if notes else ""))
        chars.append({"name": name, "identity": ident, "notes": notes, "outfits": outfits, "void": void,
                      "rules": rules, "en_name": en, "child": child})
    return chars


def parse_wardrobe(text):
    """-> {角色名: [outfit,...]}"""
    out = {}
    for head, body in _sections(text):
        name = head.split("（")[0].strip()
        notes = {}
        for no, note in re.findall(r"^> (\d+) 号(.+)$", body, re.M):
            notes.setdefault(no, []).append(note)
        items = []
        for no, zh, line in re.findall(r"^\| (\d+) \| (.+?) \| (Outfit: .+?) \|\s*$", body, re.M):
            note = " ".join(notes.get(no, []))
            o = {"id": no, "zh": zh.strip(), "line": line.strip(), "note": note,
                 "neg_required": [], "neg_suggested": [], "variants": [], "adult_only": None}
            for kind, terms in re.findall(r"(必须追加负面词|建议追加负面词|追加负面词)[：:]\s*([A-Za-z ,\-']+)", note):
                (o["neg_required"] if "必须" in kind else o["neg_suggested"]).extend(_neg_terms(terms))
            m = re.search(r"在 Outfit 行最前面加[：:]\s*([^）)]+)", note)
            if m:
                o["variants"].append({"id": "v1", "name": "修改版（文档备注）", "line": "Outfit: " + m.group(1).strip().rstrip("。") + ", " + line[len("Outfit: "):]})
            m = re.search(r"诗诗同框时把领口改为\**\s*`([^`]+)`", note)
            if m:
                o["variants"].append({"id": "child", "name": "孩子同框版", "line": re.sub(r"deep V neckline|low neckline|V neckline", m.group(1), line)})
            if re.search(r"诗诗同框禁用|诗诗同框时不用这套", note):
                o["child_banned"] = True
            if re.search(r"日常装|日常戏", note):
                o["adult_only"] = False
            items.append(o)
        out[name] = items
    return out


def import_preview(src_dir, wid):
    """读 src_dir 下的 characters.md / wardrobe.md / style.md，返回将要写入的内容和与现有数据的差异"""
    def rd(n):
        p = os.path.join(src_dir, n)
        return open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    style = parse_style(rd("style.md"))
    chars = parse_characters(rd("characters.md"))
    ward = parse_wardrobe(rd("wardrobe.md"))
    rows = []
    for pc in chars:
        cid, en_known, aliases = KNOWN.get(pc["name"], (store.slug(pc["name"]), pc["name"], [pc["name"]]))
        outfits = ward.get(pc["name"], []) + pc["outfits"]
        if not outfits:
            outfits = [{"id": "default", "zh": "默认（不额外指定服装）", "line": "", "note": "", "adult_only": False,
                        "neg_required": [], "neg_suggested": [], "variants": []}]
        for o in outfits:
            if o["adult_only"] is None:
                # 默认：衣橱里的都算性感服装（需要用户在预览里确认）；男性 / 小孩的设定服装算日常
                o["adult_only"] = pc["name"] not in ("李伟杰", "诗诗")
        cur = get_char(cid)
        change = "新角色" if not cur else ("无变化" if cur.get("imported", {}).get("identity") == pc["identity"] and
                                            len(cur.get("outfits", [])) >= len(outfits) else "有更新")
        rows.append({"id": cid, "name": pc["name"], "en_name": pc["en_name"] or en_known, "aliases": aliases,
                     "identity": pc["identity"], "notes": pc["notes"], "outfits": outfits, "rules": pc["rules"],
                     "void": pc["void"], "child": pc["child"], "change": change})
    return {"work": wid, "style": style, "characters": rows}


def import_apply(preview, wid, adult_overrides=None):
    """写入。用户在工作台改过的字段（与上次导入值不同）不覆盖。"""
    w = get_work(wid)
    for k, v in preview["style"].items():
        if v and (not w.get(k) or w.get("imported", {}).get(k) == w.get(k)):
            w[k] = v
    w.setdefault("imported", {}).update({k: v for k, v in preview["style"].items() if v})
    save_work(w)
    adult_overrides = adult_overrides or {}
    report = []
    for idx, r in enumerate(preview["characters"]):
        c = get_char(r["id"]) or {"id": r["id"], "name": r["name"], "project": wid, "refs": [], "outfits": [],
                                  "rules": [], "aliases": r["aliases"], "en_name": r["en_name"], "identity": "",
                                  "notes": "", "gender": "", "imported": {}}
        imp = c.setdefault("imported", {})
        kept = []
        for field in ("identity", "notes", "en_name"):
            if not c.get(field) or c.get(field) == imp.get(field):
                c[field] = r[field]
            elif r[field] != c.get(field):
                kept.append(field)
            imp[field] = r[field]
        have = {str(o["id"]): o for o in c["outfits"]}
        for o in r["outfits"]:
            key = "%s:%s" % (r["id"], o["id"])
            if key in adult_overrides:
                o["adult_only"] = bool(adult_overrides[key])
            old = have.get(str(o["id"]))
            if old is None:
                c["outfits"].append(o)
            else:
                prev = imp.get("outfit:" + str(o["id"]))
                if prev is None or old.get("line") == prev:
                    old.update({k: v for k, v in o.items() if k != "adult_only" or key in adult_overrides})
                else:
                    kept.append("服装 %s" % o["id"])
            imp["outfit:" + str(o["id"])] = o["line"]
        if r["rules"] and not c["rules"]:
            c["rules"] = r["rules"]
        c["child"] = r.get("child", False)
        c.setdefault("order", idx)
        c["void_refs"] = r["void"]
        if not c.get("project"):
            c["project"] = wid
        save_char(c)
        report.append({"id": r["id"], "name": r["name"], "kept": kept})
    return report
