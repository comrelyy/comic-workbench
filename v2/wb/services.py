# -*- coding: utf-8 -*-
"""ComfyUI / 分镜模型（Ollama）的启动、停止、状态，互不影响。"""
import os
import shlex
import signal
import subprocess
import threading
import time

from . import config, net, store

LOG_DIR = os.path.join(store.LOCAL, "logs")
_procs = {}      # name -> Popen（工作台自己启动的）
_state = {"comfy": {"phase": ""}, "ollama": {"phase": "", "pull": None}}
IS_WIN = os.name == "nt"


def _cfg(name):
    return config.load()["comfyui" if name == "comfy" else "ollama"]


def _health(name):
    c = _cfg(name)
    try:
        if name == "comfy":
            d = net.get_json(c["url"] + "/system_stats", timeout=3)
            return {"online": True, "version": d.get("system", {}).get("comfyui_version")}
        d = net.get_json(c["url"] + "/api/version", timeout=3)
        return {"online": True, "version": d.get("version")}
    except Exception:
        return {"online": False}


def _ours(name):
    p = _procs.get(name)
    return p is not None and p.poll() is None


def log_path(name):
    os.makedirs(LOG_DIR, exist_ok=True)
    return os.path.join(LOG_DIR, "%s.log" % name)


def tail(name, n=50):
    try:
        with open(log_path(name), encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return "（还没有日志）"


def _log(name, text):
    with open(log_path(name), "a", encoding="utf-8") as f:
        f.write(time.strftime("[%H:%M:%S] ") + text + "\n")


def ollama_models():
    c = _cfg("ollama")
    try:
        tags = [m["name"] for m in net.get_json(c["url"] + "/api/tags", timeout=3).get("models", [])]
        loaded = [m["name"] for m in net.get_json(c["url"] + "/api/ps", timeout=3).get("models", [])]
        return tags, loaded
    except Exception:
        return None, None


def _has_model(model, tags):
    return any(t == model or t == model + ":latest" or t.split(":")[0] == model for t in (tags or []))


def status(name):
    h = _health(name)
    st = dict(h)
    phase = _state[name]["phase"]
    if h["online"]:
        st["state"] = "on" if _ours(name) or _cfg(name).get("start_mode") == "app" else "ext"
        if phase in ("starting",):
            _state[name]["phase"] = ""
        if phase == "stopping":
            st["state"] = "stopping"
    else:
        st["state"] = phase if phase in ("starting", "error") else "off"
    if name == "ollama":
        tags, loaded = ollama_models()
        model = _cfg("ollama")["model"]
        st.update(model=model, installed=_has_model(model, tags) if tags is not None else None,
                  loaded=loaded or [], pull=_state["ollama"]["pull"])
    st["can_stop"] = h["online"] and (_ours(name) or name == "ollama" or bool(_cfg(name).get("allow_stop_external"))
                                      or bool(_cfg(name).get("stop_mode") == "custom" and _cfg(name).get("stop_cmd")))
    st["error"] = _state[name].get("error")
    return st


def _env(text):
    env = dict(os.environ)
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def _popen(cmd, cwd, env, logf):
    kw = {"cwd": config.expand(cwd) or None, "env": env, "stdout": logf, "stderr": subprocess.STDOUT, "shell": True}
    if IS_WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def start(name):
    c = _cfg(name)
    if _health(name)["online"]:
        return {"ok": True, "msg": "已经在运行"}
    _state[name].update(phase="starting", error=None)
    _log(name, "启动：%s" % c["start_cmd"])
    logf = open(log_path(name), "a", encoding="utf-8")
    try:
        p = _popen(c["start_cmd"], c.get("cwd", ""), _env(c.get("env", "")), logf)
    except Exception as e:
        _state[name].update(phase="error", error="启动命令执行失败：%s" % e)
        return {"ok": False, "error": _state[name]["error"]}
    if not (name == "ollama" and c.get("start_mode") == "app"):
        _procs[name] = p

    def wait():
        t0 = time.time()
        while time.time() - t0 < float(c.get("start_timeout", 120)):
            if _health(name)["online"]:
                _state[name]["phase"] = ""
                _log(name, "已就绪（%d 秒）" % (time.time() - t0))
                if name == "ollama" and c.get("warm"):
                    warm()
                return
            if name in _procs and _procs[name].poll() is not None:
                break
            time.sleep(1.5)
        _state[name].update(phase="error", error="启动超时或进程退出，看日志")
        _log(name, "启动失败")
    threading.Thread(target=wait, daemon=True).start()
    return {"ok": True}


def warm():
    c = _cfg("ollama")
    try:
        net.post_json(c["url"] + "/api/generate", {"model": c["model"], "prompt": "", "keep_alive": "%dm" % int(c.get("keep_alive_min", 30))}, timeout=300)
        _log("ollama", "已预热 %s" % c["model"])
    except Exception as e:
        _log("ollama", "预热失败：%s" % e)


def _kill(p):
    if p.poll() is not None:
        return
    if IS_WIN:
        subprocess.run("taskkill /T /F /PID %d" % p.pid, shell=True, capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)


def stop(name):
    c = _cfg(name)
    _state[name]["phase"] = "stopping"
    try:
        if name == "ollama":
            _, loaded = ollama_models()
            for m in loaded or []:
                try:
                    net.post_json(c["url"] + "/api/generate", {"model": m, "keep_alive": 0}, timeout=30)
                except Exception:
                    pass
            _log("ollama", "已卸载模型：%s" % (", ".join(loaded or []) or "无"))
            if c.get("stop_mode") == "unload":
                return {"ok": True, "msg": "已卸载模型，Ollama 本身保持运行"}
        if _ours(name):
            _kill(_procs.pop(name))
            _log(name, "已结束工作台启动的进程")
            return {"ok": True}
        cmd = c.get("stop_cmd") if c.get("stop_mode") in ("custom", "quit_app") else ""
        if cmd and (name == "ollama" or c.get("allow_stop_external") or c.get("stop_mode") == "custom"):
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
            _log(name, "停止命令：%s（退出码 %s）%s" % (cmd, r.returncode, r.stderr.strip()))
            return {"ok": r.returncode == 0, "error": r.stderr.strip() if r.returncode else None}
        return {"ok": False, "error": "这个实例不是工作台启动的，也没有配置停止命令（在本机设置里配置）"}
    finally:
        threading.Timer(3, lambda: _state[name].update(phase="")).start()


def pull_model():
    c = _cfg("ollama")
    st = _state["ollama"]
    if st["pull"] and st["pull"].get("active"):
        return
    st["pull"] = {"active": True, "status": "开始下载", "pct": 0}

    def work():
        try:
            for ev in net.post_stream(c["url"] + "/api/pull", {"model": c["model"]}):
                tot, done = ev.get("total"), ev.get("completed")
                st["pull"].update(status=ev.get("status", ""), pct=int(done * 100 / tot) if tot and done else st["pull"]["pct"])
            st["pull"].update(active=False, status="下载完成", pct=100)
        except Exception as e:
            st["pull"].update(active=False, status="下载失败：%s" % e)
        _log("ollama", "下载 %s：%s" % (c["model"], st["pull"]["status"]))
    threading.Thread(target=work, daemon=True).start()


def test_start_cmd(name):
    c = _cfg(name)
    cmd = c["start_cmd"]
    lines = ["$ " + cmd]
    try:
        first = shlex.split(cmd, posix=not IS_WIN)[0]
    except ValueError:
        first = cmd.split()[0]
    cwd = config.expand(c.get("cwd", ""))
    exe = first if os.path.isabs(first) else os.path.join(cwd, first) if cwd and os.path.exists(os.path.join(cwd, first)) else first
    import shutil
    found = os.path.exists(exe) or shutil.which(first) is not None or first in ("open",)
    lines.append(("✓ " if found else "✗ ") + "可执行文件 %s" % first)
    if cwd:
        lines.append(("✓ " if os.path.isdir(cwd) else "✗ ") + "工作目录 %s" % cwd)
    if _health(name)["online"]:
        lines.append("服务已在运行，没有重复启动。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 内存
def memory():
    """-> (used_gb, total_gb) 或 None"""
    try:
        if IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong),
                            ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round((m.ullTotalPhys - m.ullAvailPhys) / 2 ** 30, 1), round(m.ullTotalPhys / 2 ** 30)
        total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip())
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
        page = int(vm.split("page size of ")[1].split(" ")[0])
        vals = {}
        for line in vm.splitlines()[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                vals[k.strip()] = int(v.strip().rstrip("."))
        used = (vals.get("Pages active", 0) + vals.get("Pages wired down", 0) +
                vals.get("Pages occupied by compressor", 0)) * page
        return round(used / 2 ** 30, 1), round(total / 2 ** 30)
    except Exception:
        return None
