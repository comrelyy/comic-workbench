# -*- coding: utf-8 -*-
"""分镜：library/storyboards/<作品>/<篇章>/<话>.json

{"no": "02", "title": "...", "outfits": {角色id: 服装id}, "shots": [
   {"id", "zh", "dlg", "cz", "en", "who": [角色id], "ov": {角色id: 服装id}, "cands": [任务id], "pick": 任务id|null}]}
"""
import json
import os
import re
import threading
import time
import uuid

from . import config, jobs, library, net, store

SB = os.path.join(store.LIB, "storyboards")
TEMPLATES = store.path("templates")


def _p(wid, chap, ep):
    return os.path.join(SB, wid, chap, "%s.json" % ep)


def list_eps(wid, chap):
    d = os.path.join(SB, wid, chap)
    out = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith(".json"):
                e = store.read_json(os.path.join(d, f))
                if e:
                    shots = e.get("shots", [])
                    out.append({"no": e["no"], "title": e.get("title", ""), "shots": len(shots),
                                "picked": sum(1 for s in shots if s.get("pick")), "machine": e.get("machine", "")})
    return out


def usage(wid):
    """按分镜统计：{cid: {"chapters": [篇章名], "outfits": {服装id: ["篇章名 第N话"]}}}"""
    work = library.get_work(wid) or {}
    out = {}
    for ch in work.get("chapters", []):
        for ep in list_eps(wid, ch["id"]):
            e = get(wid, ch["id"], ep["no"])
            for s in e.get("shots", []):
                for cid in s.get("who", []):
                    u = out.setdefault(cid, {"chapters": [], "outfits": {}})
                    if ch["name"] not in u["chapters"]:
                        u["chapters"].append(ch["name"])
                    tag = "%s 第%s话" % (ch["name"], e["no"])
                    eps = u["outfits"].setdefault(outfit_for(e, s, cid), [])
                    if tag not in eps:
                        eps.append(tag)
    return out


def get(wid, chap, ep):
    return store.read_json(_p(wid, chap, ep))


def save(wid, chap, e):
    store.write_json(_p(wid, chap, e["no"]), e)
    return e


def new_shot(**kw):
    s = {"id": uuid.uuid4().hex[:8], "zh": "", "dlg": "", "cz": "", "en": "", "who": [], "ov": {}, "cands": [], "pick": None}
    s.update(kw)
    return s


def create(wid, chap, no, title="", shots=None):
    no = str(no).zfill(2)
    if get(wid, chap, no):
        raise ValueError("第 %s 话已存在" % no)
    return save(wid, chap, {"no": no, "title": title, "outfits": {}, "shots": shots or [],
                            "machine": jobs.machine(), "created": time.time()})


def outfit_for(e, shot, cid):
    c = library.get_char(cid)
    return str(shot.get("ov", {}).get(cid) or e.get("outfits", {}).get(cid) or (library.default_outfit(c) if c else ""))


def find_shot(e, sid):
    for i, s in enumerate(e["shots"]):
        if s["id"] == sid:
            return i, s
    raise KeyError("镜头不存在")


# ---------------------------------------------------------------- Ollama
def _ollama(prompt, system="", fmt=None, timeout=900):
    c = config.load()["ollama"]
    payload = {"model": c["model"], "prompt": prompt, "system": system, "stream": False, "think": False,
               "keep_alive": "%dm" % int(c.get("keep_alive_min", 30)),
               "options": {"temperature": 0.6, "num_ctx": 8192, "num_predict": 4096}}
    if fmt:
        payload["format"] = fmt
    r = net.post_json(c["url"] + "/api/generate", payload, timeout=timeout)
    return (r.get("response") or "").strip()


def translate(zh):
    """中文构图 -> 英文构图"""
    sys_p = ("You translate Chinese comic panel descriptions into concise English composition descriptions for an "
             "image generation model. Keep camera framing, who is where, actions and expressions. Use the given "
             "English names for characters. Do not add art style or clothing. Output only the English text.")
    names = "; ".join("%s = %s" % (c["name"], c.get("en_name") or c["name"]) for c in library.list_characters())
    out = _ollama("Character names: %s\n\nChinese:\n%s" % (names, zh), sys_p, timeout=300)
    return out.strip().strip('"')


def _parse_json(s):
    s = s.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:]
    try:
        return json.loads(s)
    except ValueError:
        a, b = s.find("{"), s.rfind("}")
        if a >= 0 and b > a:
            return json.loads(s[a:b + 1])
        raise


def generate(wid, chap, no, text, template="storyboard-webtoon.txt", chunk=1200, title=""):
    """后台生成分镜；进度记在任务列表里（kind=storyboard）"""
    j = jobs.add({"kind": "storyboard", "status": "running", "label": "分镜 · %s 第 %s 话" % (chap, no),
                  "work": wid, "chap": chap, "ep": str(no).zfill(2), "started": time.time()})

    def work():
        try:
            tpl = open(os.path.join(TEMPLATES, template), encoding="utf-8").read()
            chars = library.list_characters(wid, include_unassigned=False)
            table = "\n".join("- %s（英文名 %s；称呼：%s）" % (c["name"], c.get("en_name", ""), "、".join(c.get("aliases", [])))
                              for c in chars)
            system = tpl + "\n\n角色表：\n" + table
            paras = [p.strip() for p in text.split("\n") if p.strip()]
            chunks, cur = [], ""
            for p in paras:
                if cur and len(cur) + len(p) > chunk:
                    chunks.append(cur)
                    cur = p
                else:
                    cur = cur + "\n" + p if cur else p
            if cur:
                chunks.append(cur)
            shots, got_title = [], title
            for i, ch in enumerate(chunks, 1):
                obj = _parse_json(_ollama("【小说片段】\n" + ch, system, fmt="json"))
                got_title = got_title or obj.get("title", "")
                for s in obj.get("shots", []):
                    names = s.get("who") or []
                    who = [c["id"] for c in chars if c["name"] in names]
                    for cid in library.find_by_alias((s.get("zh", "") + s.get("dlg", "")), chars):
                        if cid not in who:
                            who.append(cid)
                    shots.append(new_shot(zh=s.get("zh", ""), dlg=s.get("dlg", ""), cz=s.get("cz", ""),
                                          en=s.get("en", ""), who=who))
                jobs.update(j["id"], progress="%d/%d 块" % (i, len(chunks)))
            e = get(wid, chap, str(no).zfill(2))
            if e:
                e["shots"] += shots
                save(wid, chap, e)
            else:
                create(wid, chap, no, got_title, shots)
            jobs.update(j["id"], status="success", completed=time.time(), label="分镜 · %s 第 %s 话 · %d 镜" % (chap, no, len(shots)))
        except Exception as ex:
            jobs.update(j["id"], status="error", error="分镜生成失败", why=str(ex)[:300], completed=time.time())
    threading.Thread(target=work, daemon=True).start()
    return j


def import_markdown(wid, chap, path):
    """把现有 storyboard.md（# P1 标题 / 1 画面…）导入成每页一话"""
    text = open(path, encoding="utf-8").read()
    chars = library.list_characters(wid, include_unassigned=False)
    made = []
    cur = None
    head_re = re.compile(r"^#\s*(?:P(\d+)|第\s*(\d+)\s*[页话])\s*[·\-—:：]?\s*(.*)$")
    line_re = re.compile(r"^(\d+)[.、]?\s+(.*)$")
    for line in text.splitlines():
        m = head_re.match(line.strip())
        if m:
            cur = {"no": (m.group(1) or m.group(2)).zfill(2), "title": m.group(3).strip(), "shots": []}
            made.append(cur)
            continue
        m = line_re.match(line.strip())
        if cur is not None and m:
            body = m.group(2).strip()
            zh, dlg = body, ""
            if "「" in body:
                zh = body.split("「")[0].rstrip("：:，, ")
                dlg = "／".join(x.split("」")[0] for x in body.split("「")[1:])
            cur["shots"].append(new_shot(zh=zh, dlg=dlg, cz=zh, who=library.find_by_alias(body, chars)))
    out = []
    for e in made:
        if not get(wid, chap, e["no"]):
            create(wid, chap, e["no"], e["title"], e["shots"])
            out.append(e["no"])
    return out
