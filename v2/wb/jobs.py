# -*- coding: utf-8 -*-
"""任务：每台机器只写自己的 jobs/<机器名>.json，读取时合并所有机器。

工作台自己排队，一次只交 1 张给 ComfyUI；取消 / 调顺序 / 暂停 随时生效。
重启后：running 的继续轮询（ComfyUI 历史里没有、队列里也没有 → 已丢失），queued 的接着排。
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
        if jid in _jobs and q:
            _jobs[jid]["order"] = min(j["order"] for j in q) - 1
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
        for j in _jobs.values():
            if j["status"] == "queued":
                j.update(status="cancelled", error="清空排队", completed=time.time())
        save()


def set_paused(v):
    _state["paused"] = bool(v)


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


def _submit(j, cfg):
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
    return comfy.submit(base, prompt)


def _fail(j, msg):
    short, why, fix = comfy.translate(msg)
    j.update(status="error", error=short, why=why, fix=fix, raw_error=(msg or "")[:1000], completed=time.time())


def tick():
    """队列推进一步：轮询运行中的任务；空闲时提交下一个。返回是否有变化。"""
    cfg = config.load()
    base = cfg["comfyui"]["url"]
    changed = False
    with _lock:
        running = [j for j in _jobs.values() if j["status"] == "running" and j.get("prompt_id")]
    for j in running:
        try:
            rec = comfy.history(base, j["prompt_id"])
        except Exception:
            continue  # ComfyUI 暂时连不上，下次再看
        if rec:
            status, imgs, msg = comfy.result(rec)
            with _lock:
                if j["status"] != "running":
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
        else:
            try:
                r, p = comfy.queue_ids(base)
            except Exception:
                continue
            if j["prompt_id"] not in r and j["prompt_id"] not in p:
                miss = j.get("_miss", 0) + 1
                with _lock:
                    j["_miss"] = miss
                    if miss >= 3:
                        j.update(status="lost", error="已丢失",
                                 why="ComfyUI 里找不到这个任务（被删除，或 ComfyUI 重启后历史已清空）", completed=time.time())
                        save()
                        changed = True
    with _lock:
        busy = any(j["status"] == "running" and j.get("prompt_id") for j in _jobs.values())
        q = sorted([j for j in _jobs.values() if j["status"] == "queued" and j.get("kind") != "storyboard"],
                   key=lambda j: j["order"])
    if not busy and q and not _state["paused"]:
        j = q[0]
        try:
            pid = _submit(j, cfg)
            with _lock:
                if j["status"] == "queued":
                    j.update(status="running", prompt_id=pid, started=time.time())
                else:
                    comfy.cancel(base, pid)
                save()
            changed = True
        except OSError:
            pass  # ComfyUI 没开：留在队列里
        except Exception as e:
            with _lock:
                _fail(j, str(e))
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
