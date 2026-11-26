# -*- coding: utf-8 -*-
"""HTTP 服务：静态页面 + /api/* + /img/*。只监听 127.0.0.1。"""
import json
import mimetypes
import os
import re
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import (actions, comfy, config, files, jobs, layout, library, migrate, picks, prompting, services,
               storyboard, store, sync)

STATIC = store.path("static")
ROUTES = []


def route(method, pattern):
    def deco(f):
        ROUTES.append((method, re.compile("^" + pattern + "$"), f))
        return f
    return deco


class HttpError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def job_view(j):
    if not j:
        return None
    v = {k: j.get(k) for k in ("id", "kind", "label", "status", "machine", "work", "chap", "ep", "shot", "shot_no",
                               "cast", "zh", "en", "seed", "width", "height", "error", "why", "fix", "pick",
                               "picked_path", "created", "started", "completed", "card", "progress", "ref_notes",
                               "tweak_of", "positive", "negative", "tier")}
    v["img"] = "/img/job/%s/0" % j["id"] if (j.get("images") or j.get("picked_path")) else None
    v["has_file"] = bool(jobs.image_path(j)) if v["img"] else False
    return v


# ================================================================= 状态 / 服务 / 设置
@route("GET", "/api/state")
def api_state(q, b):
    cfg = config.load()
    mem = services.memory()
    qv = jobs.queue_view()
    return {"machine": cfg["machine"], "has_local": cfg["_has_local"], "system": config.system(),
            "services": {"comfy": services.status("comfy"), "ollama": services.status("ollama")},
            "memory": mem, "queue": {"paused": qv["paused"], "avg": qv["avg"], "basis": qv["basis"]},
            "sync": sync.status(), "notify": cfg.get("notify", {}), "layout": layout.available()}


@route("POST", "/api/service/(comfy|ollama)/(start|stop)")
def api_service(q, b, name, act):
    return services.start(name) if act == "start" else services.stop(name)


@route("GET", "/api/service/(comfy|ollama)/log")
def api_log(q, b, name):
    return {"log": services.tail(name)}


@route("POST", "/api/service/(comfy|ollama)/test")
def api_test(q, b, name):
    st = services.status(name)
    return {"start": services.test_start_cmd(name), "online": st["online"], "version": st.get("version")}


@route("POST", "/api/ollama/pull")
def api_pull(q, b):
    services.pull_model()
    return {"ok": True}


@route("GET", "/api/config")
def api_config(q, b):
    cfg = config.load()
    return {"config": cfg, "workflows": list_workflows()}


@route("POST", "/api/config")
def api_config_save(q, b):
    return {"config": config.save(b["config"])}


def list_workflows():
    out = []
    for m in sorted(os.listdir(store.path("workflows"))) if os.path.isdir(store.path("workflows")) else []:
        d = store.path("workflows", m)
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if f.endswith(".json"):
                out.append("workflows/%s/%s" % (m, f))
    return out


@route("POST", "/api/workflows/detect")
def api_wf_detect(q, b):
    tpl = store.read_json(store.absr(b["path"]))
    api = comfy.to_api(tpl, config.load()["comfyui"]["url"])
    return comfy.describe(comfy.detect(api))


@route("POST", "/api/workflows/import")
def api_wf_import(q, b):
    """把 ComfyUI 里保存的工作流（界面格式也行）转成 API 格式放进 workflows/<机器>/"""
    src = config.expand(b["path"])
    tpl = store.read_json(src)
    if tpl is None:
        raise HttpError(400, "读不了：%s" % src)
    api = comfy.to_api(tpl, config.load()["comfyui"]["url"])
    name = store.slug(b.get("name") or os.path.splitext(os.path.basename(src))[0]) + ".json"
    dst = store.path("workflows", config.load()["machine"], name)
    store.write_json(dst, api)
    return {"path": store.rel(dst), "capability": comfy.describe(comfy.detect(api))}


# ================================================================= 作品 / 角色
@route("GET", "/api/works")
def api_works(q, b):
    return {"works": library.list_works()}


@route("POST", "/api/works")
def api_work_new(q, b):
    return library.create_work(b["name"], b.get("first_chapter", ""), b.get("copy_from"))


@route("POST", "/api/works/([^/]+)")
def api_work_save(q, b, wid):
    w = library.get_work(wid)
    for k in ("name", "style_line", "negative", "positive_negative_sentence", "dialogue_rule", "default_size", "default_tier"):
        if k in b:
            w[k] = b[k]
    return library.save_work(w)


@route("POST", "/api/works/([^/]+)/chapters")
def api_chapter_new(q, b, wid):
    return library.add_chapter(wid, b["name"])


@route("POST", "/api/works/([^/]+)/chapters/([^/]+)")
def api_chapter_save(q, b, wid, cid):
    w = library.get_work(wid)
    ch = next(c for c in w["chapters"] if c["id"] == cid)
    for k in ("name", "tier"):
        if k in b:
            ch[k] = b[k]
    return library.save_work(w)


@route("GET", "/api/characters")
def api_chars(q, b):
    wid = q.get("work")
    chars = library.list_characters(wid) if wid else library.list_characters()
    out = []
    use = storyboard.usage(wid) if wid else {}
    for c in chars:
        c = dict(c)
        c["usage"] = use.get(c["id"], {"chapters": [], "outfits": {}})
        m = library.mother(c)
        c["mother_url"] = "/img/lib/" + store.rel(m) if m else None
        sf = prompting.std_face(c)
        c["std_url"] = "/img/lib/" + store.rel(sf) if sf else None
        c["outfit_cards"] = {str(o["id"]): {"key": actions.key_ready(c["id"], o["id"]),
                                           "done": len([p for p in library.get_card(c["id"], o["id"])["panels"].values()
                                                        if p.get("file")])} for o in c.get("outfits", [])}
        out.append(c)
    return {"characters": out}


@route("POST", "/api/characters")
def api_char_new(q, b):
    return library.new_char(b["name"], b.get("work"), en_name=b.get("en_name", ""), identity=b.get("identity", ""))


@route("POST", "/api/characters/([^/]+)")
def api_char_save(q, b, cid):
    c = library.get_char(cid)
    for k in ("name", "en_name", "identity", "aliases", "notes", "outfits", "rules", "project", "mother_outfit", "gender", "ref_mode"):
        if k in b:
            c[k] = b[k]
    return library.save_char(c)


@route("POST", "/api/characters/([^/]+)/refs")
def api_char_ref(q, b, cid):
    if b.get("job"):
        src = jobs.image_path(jobs.get(b["job"]))
    elif b.get("out"):
        out = config.expand(config.load()["comfyui"]["output_dir"])
        src = os.path.normpath(os.path.join(out, b["out"]))
        if not src.startswith(os.path.normpath(out)):
            raise HttpError(403, "越界")
    elif b.get("path"):
        src = files.browse_file(b["path"]) if os.path.isabs(b["path"]) else store.absr(b["path"])
    else:
        src = actions.save_upload_b64(b["name"], b["data"])
    if not src:
        raise HttpError(400, "找不到图片")
    return library.add_ref(cid, src, b.get("role", "ref"))


@route("POST", "/api/characters/([^/]+)/facecrop")
def api_char_facecrop(q, b, cid):
    """从某张参考图（默认母图）裁出脸部，存成「脸部参考图」。box = [x, y, w, h]，0~1 的比例"""
    if not layout.available():
        raise HttpError(400, "这台电脑没装 Pillow，不能裁图")
    from PIL import Image
    c = library.get_char(cid)
    src = store.absr(b["file"]) if b.get("file") else library.mother(c)
    if not src:
        raise HttpError(400, "还没有母图")
    x, y, w, h = [float(v) for v in b.get("box", [0.18, 0.0, 0.44, 0.27])]
    im = Image.open(src).convert("RGB")
    W, H = im.size
    crop = im.crop((int(x * W), int(y * H), int((x + w) * W), int((y + h) * H)))
    tmp = os.path.join(store.LOCAL, "uploads", "%s-face.png" % cid)
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    crop.save(tmp)
    for r in c["refs"]:
        if r.get("role") == "face":
            r["role"] = "ref"
    library.save_char(c)
    return library.add_ref(cid, tmp, role="face", note="从母图裁出的脸部")


@route("POST", "/api/characters/([^/]+)/refrole")
def api_char_refrole(q, b, cid):
    return library.set_ref_role(cid, b["file"], b["role"])


@route("GET", "/api/import/preview")
def api_import_preview(q, b):
    return library.import_preview(config.expand(q.get("src") or os.path.join(migrate.COMIC, "rent-five-hundred", "source")), q["work"])


@route("POST", "/api/import/apply")
def api_import_apply(q, b):
    pv = library.import_preview(config.expand(b.get("src") or os.path.join(migrate.COMIC, "rent-five-hundred", "source")), b["work"])
    return {"report": library.import_apply(pv, b["work"], b.get("adult_overrides"))}


# ================================================================= 形象卡
@route("GET", "/api/cards/([^/]+)/([^/]+)")
def api_card(q, b, cid, oid):
    return actions.card_state(cid, oid)


@route("POST", "/api/cards/([^/]+)/([^/]+)/generate")
def api_card_gen(q, b, cid, oid):
    st = actions.card_state(cid, oid)
    want = b.get("panels")
    if want == "key":
        want = st["key_panels"]
    elif want == "missing" or not want:
        want = [p["id"] for p in st["panels"] if not p["file"] and not p["running"]]
    want = [p for p in want if not any(x["id"] == p and x["running"] for x in st["panels"])] if b.get("skip_running", True) else want
    return {"jobs": actions.card_generate(b["work"], cid, oid, want, b.get("tier"))}


@route("POST", "/api/cards/([^/]+)/([^/]+)/panel")
def api_card_panel(q, b, cid, oid):
    return picks.to_panel(b["job"], cid, oid, b["pid"])


@route("POST", "/api/cards/([^/]+)/([^/]+)/layout")
def api_card_layout(q, b, cid, oid):
    if not layout.available():
        raise HttpError(400, "这台电脑没装 Pillow，不能拼版（pip install pillow）")
    return layout.render(cid, oid)


# ================================================================= 出图
@route("POST", "/api/preview/role")
def api_preview_role(q, b):
    pv = actions.preview_role(b)
    pv["ref_urls"] = ["/img/lib/" + r if not os.path.isabs(r) else "/img/browse?p=" + r for r in pv["refs"]]
    return pv


@route("POST", "/api/generate/role")
def api_gen_role(q, b):
    return {"jobs": actions.generate_role(b)}


@route("POST", "/api/preview/free")
def api_preview_free(q, b):
    return actions.preview_free(b)


@route("POST", "/api/generate/free")
def api_gen_free(q, b):
    return {"jobs": actions.generate_free(b)}


@route("POST", "/api/batch/parse")
def api_batch_parse(q, b):
    return {"items": actions.parse_batch(b["work"], b.get("text", ""))}


@route("POST", "/api/batch/run")
def api_batch_run(q, b):
    ids, skipped = actions.run_batch(b)
    return {"jobs": ids, "skipped": skipped}


@route("POST", "/api/translate")
def api_translate(q, b):
    if not services.status("ollama")["online"]:
        raise HttpError(409, "分镜模型没在运行，先启动它")
    return {"en": storyboard.translate(b["zh"])}


@route("GET", "/api/styles")
def api_styles(q, b):
    return {"styles": [{"key": k, "name": v.get("name", k)} for k, v in prompting.styles().items()]}


@route("GET", "/api/capability")
def api_capability(q, b):
    return actions.capability(q.get("tier"))


@route("GET", "/api/tiers")
def api_tiers(q, b):
    out = []
    for k, v in actions.tiers().items():
        wf = v.get("workflow", "")
        avg, n = jobs.avg_seconds(k)
        out.append({"key": k, "label": v.get("label", k), "workflow": wf,
                    "exists": bool(wf) and os.path.exists(store.absr(wf)), "avg": avg, "measured": n})
    return {"tiers": out, "default": actions.default_tier()}


# ================================================================= 分镜
@route("GET", "/api/storyboards")
def api_sb_list(q, b):
    return {"eps": storyboard.list_eps(q["work"], q["chap"])}


def _ep_view(wid, chap, e):
    for s in e["shots"]:
        s["cand_jobs"] = [job_view(jobs.get(x)) for x in s.get("cands", []) if jobs.get(x)]
    who = []
    for s in e["shots"]:
        for cid in s.get("who", []):
            if cid not in who:
                who.append(cid)
    e["tier_inherit"] = actions.resolve_tier({"work": wid, "chap": chap})   # 不设本话档位时用哪档
    e["cast_status"] = {cid: {"outfit": storyboard.outfit_for(e, {"ov": {}}, cid),
                              "key": actions.key_ready(cid, storyboard.outfit_for(e, {"ov": {}}, cid))} for cid in who}
    return e


@route("GET", "/api/storyboards/([^/]+)/([^/]+)/([^/]+)")
def api_sb_get(q, b, wid, chap, ep):
    e = storyboard.get(wid, chap, ep)
    if not e:
        raise HttpError(404, "没有这一话")
    return _ep_view(wid, chap, e)


@route("POST", "/api/storyboards/([^/]+)/([^/]+)/([^/]+)")
def api_sb_save(q, b, wid, chap, ep):
    e = storyboard.get(wid, chap, ep)
    if not e:
        e = storyboard.create(wid, chap, ep, b.get("title", ""))
    if "title" in b:
        e["title"] = b["title"]
    if "outfits" in b:
        e["outfits"] = b["outfits"]
    if "tier" in b:
        e["tier"] = b["tier"] or ""
    if "shots" in b:
        old = {s["id"]: s for s in e["shots"]}
        new = []
        for s in b["shots"]:
            base = old.get(s.get("id")) or storyboard.new_shot()
            for k in ("zh", "dlg", "cz", "en", "who", "ov"):
                if k in s:
                    base[k] = s[k]
            new.append(base)
        e["shots"] = new
    storyboard.save(wid, chap, e)
    return _ep_view(wid, chap, e)


@route("POST", "/api/storyboards/([^/]+)/([^/]+)/([^/]+)/shoot")
def api_sb_shoot(q, b, wid, chap, ep):
    sids = b.get("shots")
    e = storyboard.get(wid, chap, ep)
    if sids == "todo":
        sids = []
        for s in e["shots"]:
            st = [jobs.get(x) for x in s.get("cands", [])]
            busy = any(j and j["status"] in jobs.ACTIVE for j in st)
            waiting = any(j and j["status"] == "success" and j.get("pick") == "none" for j in st)
            if not s.get("pick") and not busy and not waiting and s.get("who") is not None:
                sids.append(s["id"])
    ids, errs = [], []
    for sid in sids:
        try:
            ids += actions.generate_role(actions.shot_request(wid, chap, ep, sid, b.get("n", 2), b.get("tier")))
        except ValueError as ex:
            errs.append(str(ex))
    return {"jobs": ids, "errors": errs, "shots": len(sids)}


@route("POST", "/api/storyboards/generate")
def api_sb_generate(q, b):
    if not services.status("ollama")["online"]:
        raise HttpError(409, "分镜模型没在运行，先启动它")
    text = b.get("text") or ""
    if b.get("file") and not text:
        text = files.read(b["file"]).get("content", "")
    return job_view(storyboard.generate(b["work"], b["chap"], b["no"], text, b.get("template", "storyboard-webtoon.txt")))


# ================================================================= 任务 / 选图
@route("GET", "/api/jobs")
def api_jobs(q, b):
    qv = jobs.queue_view()
    items = sorted(jobs.all_jobs(), key=lambda j: j.get("created", 0), reverse=True)
    if q.get("work"):
        items = [j for j in items if j.get("work") in (q["work"], "", None)]
    out = []
    for j in items[: int(q.get("limit", 300))]:
        v = job_view(j)
        v["eta"] = qv["eta"].get(j["id"])
        out.append(v)
    return {"jobs": out, "paused": qv["paused"], "avg": qv["avg"], "basis": qv["basis"], "now": time.time()}


@route("POST", "/api/jobs/([^/]+)/(cancel|front|retry|pick|archive|tweak)")
def api_job_act(q, b, jid, act):
    if act == "cancel":
        return {"ok": jobs.cancel(jid)}
    if act == "front":
        jobs.move_front(jid)
        return {"ok": True}
    if act == "retry":
        return job_view(jobs.retry(jid))
    if act == "pick":
        return job_view(picks.set_state(jid, b["st"]))
    if act == "archive":
        return job_view(picks.set_archive(jid, b.get("ep"), b.get("shot_no")))
    if act == "tweak":
        return {"jobs": actions.tweak(jid, b.get("en", ""), b.get("n", 2), b.get("lock_seed", True))}


@route("POST", "/api/queue/(pause|resume|clear|retry-failed)")
def api_queue(q, b, act):
    if act == "pause":
        jobs.set_paused(True)
    elif act == "resume":
        jobs.set_paused(False)
    elif act == "clear":
        jobs.clear_queue()
    else:
        for j in list(jobs.all_jobs()):
            if j["status"] in ("error", "lost") and j.get("machine") == jobs.machine() and j.get("kind") != "storyboard":
                jobs.retry(j["id"])
    return {"ok": True}


@route("POST", "/api/fix/stop_ollama")
def api_fix(q, b):
    services.stop("ollama")
    if b.get("job"):
        return job_view(jobs.retry(b["job"]))
    return {"ok": True}


@route("GET", "/api/gallery")
def api_gallery(q, b):
    items = [j for j in jobs.all_jobs() if j.get("kind") in ("image", "free", "card") and j["status"] in ("success",)]
    if q.get("work"):
        items = [j for j in items if j.get("work") == q["work"]]
    if q.get("chap"):
        items = [j for j in items if j.get("chap") == q["chap"]]
    if q.get("char"):
        items = [j for j in items if any(c.get("cid") == q["char"] for c in j.get("cast", []))
                 or (j.get("card") or {}).get("cid") == q["char"]]
    if q.get("st"):
        items = [j for j in items if j.get("pick", "none") == q["st"]]
    if q.get("machine"):
        items = [j for j in items if j.get("machine") == q["machine"]]
    if q.get("ep"):
        items = [j for j in items if j.get("ep") == q["ep"]]
    items.sort(key=lambda j: j.get("completed") or 0, reverse=True)
    return {"items": [job_view(j) for j in items[:400]]}


@route("GET", "/api/outputs")
def api_outputs(q, b):
    """ComfyUI 输出目录里的全部图（选母图用）"""
    out = config.expand(config.load()["comfyui"]["output_dir"])
    items = []
    if os.path.isdir(out):
        for root, _, fs in os.walk(out):
            for f in fs:
                if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    p = os.path.join(root, f)
                    items.append({"name": os.path.relpath(p, out).replace(os.sep, "/"), "mtime": os.path.getmtime(p)})
    kw = (q.get("q") or "").lower()
    items = [i for i in items if kw in i["name"].lower()]
    items.sort(key=lambda i: i["mtime"], reverse=True)
    return {"items": [dict(i, url="/img/out/" + i["name"]) for i in items[:300]], "dir": out}


@route("GET", "/api/picks")
def api_picks(q, b):
    t = picks.tree(q["work"])
    t["jobs"] = {j["id"]: job_view(j) for j in jobs.all_jobs() if j.get("work") == q["work"] and j.get("pick") == "pick"}
    return t


# ================================================================= 文件库
@route("GET", "/api/files")
def api_files(q, b):
    return files.tree(q["work"])


@route("GET", "/api/files/read")
def api_file_read(q, b):
    return files.read(q["path"])


@route("POST", "/api/files/(upload|move|delete|mkdir|write)")
def api_file_act(q, b, act):
    import base64
    if act == "upload":
        return {"path": files.save_upload(b.get("work"), b.get("dir", ""), b["name"], base64.b64decode(b["data"].split(",", 1)[-1]))}
    if act == "move":
        return {"path": files.move(b["path"], b["work"], b["dir"])}
    if act == "delete":
        files.delete(b["path"])
    if act == "mkdir":
        files.make_dir(b["work"], b["dir"])
    if act == "write":
        files.write_text(b["path"], b["content"])
    return {"ok": True}


@route("GET", "/api/browse")
def api_browse(q, b):
    return files.browse(q.get("p", ""))


@route("POST", "/api/browse/copy")
def api_browse_copy(q, b):
    return {"path": files.copy_in(b["path"], b.get("work"), b.get("dir", ""))}


# ================================================================= 同步 / 向导
@route("GET", "/api/sync")
def api_sync_status(q, b):
    return sync.status()


@route("POST", "/api/sync")
def api_sync(q, b):
    return sync.run()


@route("POST", "/api/sync/init")
def api_sync_init(q, b):
    if b.get("mode") == "clone":
        return sync.clone_into_existing(b["remote"])
    return {"ok": True, "log": sync.init(b.get("remote", ""))}


@route("GET", "/api/migrate/plan")
def api_mig_plan(q, b):
    return {"items": [{"src": s, "to": t} for s, t, _ in migrate.plan()]}


@route("POST", "/api/migrate/legacy_jobs")
def api_migrate_legacy_jobs(q, b):
    if config.system() == "mac":
        raise HttpError(400, "Mac 上的旧 jobs.json 是从 Windows 拷来的，按约定不迁移")
    path = config.expand(b.get("path") or "")
    if not os.path.isfile(path):
        raise HttpError(400, "找不到文件：%s" % path)
    recs = migrate.legacy_jobs(path, jobs.machine())
    return {"found": len(recs), "added": jobs.import_records(recs)}


@route("POST", "/api/migrate/run")
def api_mig_run(q, b):
    return {"log": migrate.run(import_chars=b.get("import_chars", True))}


# ================================================================= HTTP 基础
def _img_path(path, q):
    if path.startswith("/img/job/"):
        jid, n = path[len("/img/job/"):].split("/")
        return jobs.image_path(jobs.get(jid), int(n))
    if path.startswith("/img/lib/"):
        return store.absr(unquote(path[len("/img/lib/"):]))
    if path.startswith("/img/out/"):
        out = config.expand(config.load()["comfyui"]["output_dir"])
        p = os.path.normpath(os.path.join(out, unquote(path[len("/img/out/"):])))
        if not p.startswith(os.path.normpath(out)):
            raise HttpError(403, "越界")
        return p
    if path == "/img/browse":
        return files.browse_file(q["p"])
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, p):
        if not p or not os.path.isfile(p):
            return self._json({"error": "文件不存在"}, 404)
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(p, "rb") as f:
            self._send(200, f.read(), ctype)

    def _dispatch(self, method):
        u = urlparse(self.path)
        path = unquote(u.path) if not u.path.startswith("/img/") else u.path
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if method == "GET" and path in ("/", "/index.html"):
                return self._file(os.path.join(STATIC, "index.html"))
            if method == "GET" and path.startswith("/static/"):
                p = os.path.normpath(os.path.join(STATIC, path[len("/static/"):]))
                if not p.startswith(STATIC):
                    raise HttpError(403, "越界")
                return self._file(p)
            if method == "GET" and path.startswith("/img/"):
                return self._file(_img_path(path, q))
            body = {}
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw or b"{}")
            for m, rx, f in ROUTES:
                if m == method:
                    mt = rx.match(path)
                    if mt:
                        res = f(q, body, *[unquote(g) for g in mt.groups()])
                        return self._json(res if res is not None else {"ok": True})
            raise HttpError(404, "没有这个接口：%s %s" % (method, path))
        except HttpError as e:
            self._json({"error": str(e)}, e.code)
        except (ValueError, KeyError, PermissionError, FileNotFoundError, RuntimeError) as e:
            self._json({"error": str(e) or e.__class__.__name__}, 400)
        except Exception as e:
            traceback.print_exc()
            self._json({"error": "内部错误：%s" % e}, 500)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")


def main():
    cfg = config.load()
    jobs.start()
    for name in library.apply_pending():
        print("  已给 %s 挂上预先放好的参考图" % name)
    port = int(cfg.get("port", 8899))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("AI 工作台已启动：http://127.0.0.1:%d   （本机：%s）" % (port, cfg["machine"]))
    for name in ("comfy", "ollama"):
        st = services.status(name)
        print("  %s：%s" % ("ComfyUI" if name == "comfy" else "分镜模型", "在线" if st["online"] else "未运行"))
    srv.serve_forever()
