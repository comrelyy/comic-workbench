# -*- coding: utf-8 -*-
"""GitHub 同步：pull --rebase → add → commit → push。冲突时停下，不自动解决。"""
import os
import shutil
import subprocess
import time

from . import config, store

TRACKED = ["library", "jobs", "workflows", "templates", "config.example.json", ".gitignore"]


def _git(*args, timeout=120):
    r = subprocess.run(["git", *args], cwd=store.ROOT, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def in_repo():
    """工作台目录本身或它的上层是不是 git 仓库（工作台可以放在大仓库的子目录里，比如 comic-workbench/v2）"""
    code, _ = _git("rev-parse", "--show-toplevel")
    return code == 0


def branch():
    """配置里写了分支就用它，没写就用当前分支"""
    b = (config.load().get("sync", {}) or {}).get("branch") or ""
    return b or _git("branch", "--show-current")[1] or "main"


def status():
    if not shutil.which("git"):
        return {"ok": False, "error": "这台电脑没装 git"}
    if not in_repo():
        return {"ok": False, "error": "工作台目录还不是 git 仓库，先走「首次使用向导」"}
    code, out = _git("status", "--porcelain", "--", *TRACKED)
    pending = [l for l in out.splitlines() if l.strip()]
    _, remote = _git("remote", "get-url", "origin")
    return {"ok": True, "pending": len(pending), "remote": remote if "fatal" not in remote else "", "branch": branch(),
            "size_mb": round(_size(store.LIB) / 2 ** 20, 1)}


def _size(d):
    tot = 0
    for root, _, files in os.walk(d):
        for f in files:
            try:
                tot += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return tot


def run():
    cfg = config.load()
    br = branch()
    log = []

    def step(*args):
        code, out = _git(*args)
        log.append("$ git " + " ".join(args))
        if out:
            log.append(out)
        return code, out

    st = status()
    if not st["ok"]:
        return {"ok": False, "log": st["error"]}
    if not st["remote"]:
        return {"ok": False, "log": "还没配置 GitHub 远程仓库地址（本机设置 → GitHub 同步）"}
    # 先提交本机改动，再 rebase 拉取，最后推
    step("add", "--", *TRACKED)
    code, out = step("commit", "-m", "工作台同步 %s %s" % (cfg["machine"], time.strftime("%Y-%m-%d %H:%M")))
    code, out = step("pull", "--rebase", "--autostash", "origin", br)
    if code != 0:
        if "CONFLICT" in out or "conflict" in out:
            step("rebase", "--abort")
            return {"ok": False, "log": "\n".join(log) + "\n\n✗ 两台电脑改了同一个文件，自动合并失败，已撤回这次拉取。请在终端里处理冲突。"}
        if "couldn't find remote ref" not in out:
            return {"ok": False, "log": "\n".join(log)}
    code, out = step("push", "-u", "origin", br)
    ok = code == 0
    return {"ok": ok, "log": "\n".join(log) + ("\n✓ 同步完成" if ok else "")}


def init(remote=""):
    """首次：git init（若没有），写 .gitignore，配置远程"""
    log = []
    if not in_repo():
        log.append(_git("init", "-b", "main")[1])
    gi = store.path(".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w", encoding="utf-8") as f:
            f.write("config.local.json\nlocal/\n__pycache__/\n*.pyc\n.DS_Store\nprototype/\n")
    if remote:
        code, _ = _git("remote", "get-url", "origin")
        log.append(_git("remote", "set-url" if code == 0 else "add", "origin", remote)[1] or "已设置远程 %s" % remote)
    return "\n".join(l for l in log if l)


def clone_into_existing(remote):
    """第二台电脑：在现有目录上拉取远程内容"""
    log = [init(remote)]
    br = branch()
    log.append(_git("fetch", "origin")[1])
    code, out = _git("checkout", "-B", br, "origin/" + br)
    log.append(out)
    return {"ok": code == 0, "log": "\n".join(l for l in log if l)}
