# -*- coding: utf-8 -*-
"""任务：每台机器只写自己的 jobs/<机器名>.json，读取时合并所有机器。

出图任务一进来就全部交给 ComfyUI 排队，工作台停了 ComfyUI 也会画完。
queued = 还没交、或已交但还在 ComfyUI 里排队（有 prompt_id）；running = 在 ComfyUI 里开跑了。
提前 = 从 ComfyUI 队列撤回再插到最前；暂停 = 撤回所有排队中的，继续时再交。
重启后按 prompt_id 去 ComfyUI 领结果。开跑后消失 → 已丢失；排队中消失（ComfyUI 重启）→ 重新交。
"""
import glob
import os
import random
import threading
import time
import traceback

from . import comfy, config, store

JOBS_DIR = store.path("jobs")
ACTIVE = ("queued", "running")
DONE_BAD = ("error", "lost", "cancelled")

_lock = threading.RLock()
_jobs = {}            # 本机任务 id -> job
_others = {}          # 其他机器的任务（只读）
_state = {"paused": False, "machine": None, "counter": 0, "others_mtime": {}}
_hooks = []           # 任务成功后的回调 f(job)


def machine():
    return _state["machine"]


def _file(m):
    return os.path.join(JOBS_DIR, "%s.json" % m)


def load():
    cfg = config.load()
    _state["machine"] = cfg["machine"]
    data = store.read_json(_file(machine()), {}) or {}
    with _lock:
        _jobs.clear()
        _jobs.update(data)
        for jid in _jobs:
            try:
                _state["counter"] = max(_state["counter"], int(jid.rsplit("-", 1)[1]))
            except (IndexError, ValueError):
                pass
        for j in _jobs.values():
            if j["status"] == "running" and j.get("kind") == "storyboard":
                j.update(status="error", error="已中断", why="工作台重启，分镜生成中断了，请重新生成")
            elif j["status"] == "running" and not j.get("prompt_id"):
                j["status"] = "queued"   # 还没交给 ComfyUI 就重启了，重新排
    _load_others()


def _load_others():
    for f in glob.glob(os.path.join(JOBS_DIR, "*.json")):
        m = os.path.splitext(os.path.basename(f))[0]
        if m == machine():
            continue
        mt = os.path.getmtime(f)
        if _state["others_mtime"].get(m) != mt:
            _others[m] = store.read_json(f, {}) or {}
            _state["others_mtime"][m] = mt


def save():
    with _lock:
        store.write_json(_file(machine()), _jobs)


def new_id():
    with _lock:
        _state["counter"] += 1
        return "%s-%04d" % (machine(), _state["counter"])


def add(job):
    with _lock:
        job.setdefault("id", new_id())
        job.setdefault("machine", machine())
        job.setdefault("status", "queued")
        job.setdefault("created", time.time())
        job.setdefault("order", time.time())
        job.setdefault("pick", "none")
        job.setdefault("images", [])
        if job.get("seed") is None:
            job["seed"] = random.randint(1, 2 ** 31 - 1)
        _jobs[job["id"]] = job
        save()
    return job


def import_records(records):
    """把旧版记录并进本机记录（id 已存在的跳过）-> 新增条数"""
    n = 0
    with _lock:
        for r in records:
            if r["id"] not in _jobs:
                _jobs[r["id"]] = r
                n += 1
        save()
    return n


def get(jid):
    with _lock:
        if jid in _jobs:
            return _jobs[jid]
    _load_others()   # 同步后另一台电脑的记录文件可能更新了
    for m in _others.values():
        if jid in m:
            return m[jid]
    return None


def all_jobs():
    _load_others()
    with _lock:
        out = list(_jobs.values())
    for m in _others.values():
        out += list(m.values())
    return out


def update(jid, **kw):
    with _lock:
        j = _jobs.get(jid)
        if not j:
            raise KeyError("只能修改本机的任务")
        j.update(kw)
        save()
        return j


def cancel(jid):
    cfg = config.load()
    with _lock:
        j = _jobs.get(jid)
        if not j or j["status"] not in ACTIVE:
            return False
        pid = j.get("prompt_id")
        j.update(status="cancelled", error="手动取消", completed=time.time())
        save()
    if pid:
        try:
            comfy.cancel(cfg["comfyui"]["url"], pid)
        except Exception:
            pass
    return True


def move_front(jid):
    with _lock:
        q = [j for j in _jobs.values() if j["status"] == "queued"]
        j = _jobs.get(jid)
        if not j or j["status"] != "queued":
            return
        j["order"] = min(x["order"] for x in q) - 1
        j["front"] = True
        save()
    if j.get("prompt_id"):
        _withdraw([j])


def _withdraw(js):
    """把还在 ComfyUI 里排队（没开跑）的任务撤回来，下次 tick 重新交"""
    base = config.load()["comfyui"]["url"]
    try:
        _, pend = comfy.queue_ids(base)
        back = [j for j in js if j.get("prompt_id") in pend]
        if back:
            comfy.withdraw(base, [j["prompt_id"] for j in back])
    except Exception:
        return
    with _lock:
        for j in back:
            if j["status"] == "queued":
                j.pop("prompt_id", None)
        save()


def retry(jid, **override):
    j = get(jid)
    keep = {k: j[k] for k in ("kind", "label", "work", "chap", "ep", "shot", "shot_no", "cast", "zh", "en", "positive",
                              "negative", "refs", "ref_notes", "width", "height", "seed", "workflow", "card", "prefix",
                              "reactor", "tier") if k in j}
    keep.update(override)
    return add(keep)


def clear_queue():
    with _lock:
        q = [j for j in _jobs.values() if j["status"] == "queued"]
        for j in q:
            j.update(status="cancelled", error="清空排队", completed=time.time())
        save()
    sent = [j["prompt_id"] for j in q if j.get("prompt_id")]
    if sent:
        try:
            comfy.withdraw(config.load()["comfyui"]["url"], sent)
        except Exception:
            pass


def set_paused(v):
    _state["paused"] = bool(v)
    if v:
        with _lock:
            q = [j for j in _jobs.values() if j["status"] == "queued" and j.get("prompt_id")]
        _withdraw(q)


def paused():
    return _state["paused"]


def on_success(f):
    _hooks.append(f)


# ---------------------------------------------------------------- 估时
# 没有实测数据时的默认值（Mac M1 Pro，Qwen-Image 2.1，约 1M 像素）
DEFAULT_SEC = {"full": 2700.0, "lora8": 400.0, "turbo": 360.0}


def avg_seconds(tier=None):
    def done(j):
        return (j.get("status") == "success" and j.get("started") and j.get("completed")
                and j.get("kind") != "storyboard" and 5 < j["completed"] - j["started"] < 6 * 3600)
    ds = [j for j in _jobs.values() if done(j) and (tier is None or j.get("tier") == tier)]
    ds = sorted(ds, key=lambda j: j["completed"])[-10:]
    if ds:
        xs = [j["completed"] - j["started"] for j in ds]
        return sum(xs) / len(xs), len(xs)
    return DEFAULT_SEC.get(tier, 400.0), 0


def queue_view():
    avg, n = avg_seconds()
    with _lock:
        run = [j for j in _jobs.values() if j["status"] == "running" and j.get("prompt_id")]
        q = sorted([j for j in _jobs.values() if j["status"] == "queued"], key=lambda j: j["order"])
    acc = 0.0
    if run and run[0].get("started"):
        acc = max(10.0, avg_seconds(run[0].get("tier"))[0] - (time.time() - run[0]["started"]))
    eta = {}
    for j in run:
        eta[j["id"]] = acc
    for j in q:
        acc += avg_seconds(j.get("tier"))[0]
        eta[j["id"]] = acc
    return {"avg": avg, "basis": n, "eta": eta, "paused": _state["paused"]}


# ---------------------------------------------------------------- 执行
def _local_ref(p):
    return store.absr(p) if not os.path.isabs(p) else p


def _submit(j, cfg, front=False):
    base = cfg["comfyui"]["url"]
    tpl = store.read_json(store.absr(j["workflow"]))
    if tpl is None:
        raise RuntimeError("工作流模板不存在：%s" % j["workflow"])
    tpl = comfy.to_api(tpl, base)
    for r in j.get("refs", []):
        if not os.path.exists(_local_ref(r)):
            raise RuntimeError("参考图不存在：%s" % r)
    names = [comfy.upload_image(base, _local_ref(r)) for r in j.get("refs", [])]
    prompt, cap = comfy.build(tpl, j["positive"], j.get("negative", ""), j.get("width"), j.get("height"),
                              j.get("prefix") or ("WB_" + j["id"]), j.get("seed"), names)
    return comfy.submit(base, prompt, front=front)


def _fail(j, msg):
    short, why, fix = comfy.translate(msg)
    j.update(status="error", error=short, why=why, fix=fix, raw_error=(msg or "")[:1000], completed=time.time())


def tick():
    """队列推进一步：轮询已交给 ComfyUI 的任务；把还没交的全部交出去。返回是否有变化。"""
    cfg = config.load()
    base = cfg["comfyui"]["url"]
    changed = False
    with _lock:
        sent = [j for j in _jobs.values() if j["status"] in ACTIVE and j.get("prompt_id")]
    run = pend = None
    if sent:
        try:
            run, pend = comfy.queue_ids(base)
        except Exception:
            pass  # ComfyUI 暂时连不上，下次再看
    for j in sent:
        pid = j["prompt_id"]
        try:
            rec = comfy.history(base, pid)
        except Exception:
            continue
        if rec:
            status, imgs, msg = comfy.result(rec)
            with _lock:
                if j["status"] not in ACTIVE or j.get("prompt_id") != pid:
                    continue
                if status == "success" and imgs:
                    j.update(status="success", images=imgs, completed=time.time())
                    ok = True
                else:
                    _fail(j, msg or "ComfyUI 返回 %s" % status)
                    ok = False
                save()
            changed = True
            if ok:
                for h in _hooks:
                    try:
                        h(j)
                    except Exception:
                        traceback.print_exc()
        elif run is None:
            continue
        elif pid in run or pid in pend:
            with _lock:
                j["_miss"] = 0
                if pid in run and j["status"] == "queued":
                    j.update(status="running", started=time.time())
                    save()
                    changed = True
        else:
            with _lock:
                j["_miss"] = j.get("_miss", 0) + 1
                if j["_miss"] >= 3:
                    if j["status"] == "running":
                        j.update(status="lost", error="已丢失",
                                 why="ComfyUI 里找不到这个任务（被删除，或 ComfyUI 重启后历史已清空）", completed=time.time())
                    else:   # 还没开跑就不见了（多半是 ComfyUI 重启）：重新交
                        j.pop("prompt_id", None)
                        j["_miss"] = 0
                    save()
                    changed = True
    if _state["paused"]:
        return changed
    with _lock:
        q = sorted([j for j in _jobs.values()
                    if j["status"] == "queued" and not j.get("prompt_id") and j.get("kind") != "storyboard"],
                   key=lambda j: j["order"])
    for j in q:
        try:
            pid = _submit(j, cfg, front=bool(j.get("front")))
        except OSError:
            break  # ComfyUI 没开：留在队列里
        except Exception as e:
            with _lock:
                _fail(j, str(e))
                save()
            changed = True
            continue
        with _lock:
            if j["status"] == "queued" and not j.get("prompt_id"):
                j["prompt_id"] = pid
                j.pop("front", None)
            else:
                comfy.cancel(base, pid)
            save()
        changed = True
    return changed


def runner():
    while True:
        try:
            tick()
        except Exception:
            traceback.print_exc()
        time.sleep(1.5)


def start():
    load()
    threading.Thread(target=runner, daemon=True).start()


# ---------------------------------------------------------------- 图片位置
def image_path(j, n=0):
    """任务第 n 张图在本机的绝对路径：优先 ComfyUI 输出，其次已复制进仓库的选用图"""
    imgs = j.get("images") or []
    if n < len(imgs):
        out = config.expand(config.load()["comfyui"]["output_dir"])
        im = imgs[n]
        p = os.path.join(out, *(im.get("subfolder") or "").split("/"), im["filename"])
        if os.path.exists(p):
            return p
    if j.get("picked_path"):
        p = store.absr(j["picked_path"])
        if os.path.exists(p):
            return p
    return None
