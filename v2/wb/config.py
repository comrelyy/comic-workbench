# -*- coding: utf-8 -*-
"""本机配置：config.local.json（不进仓库），缺省值来自 config.example.json 里对应系统的那份。"""
import copy
import os
import platform

from . import store

LOCAL_FILE = store.path("config.local.json")
EXAMPLE_FILE = store.path("config.example.json")


def system():
    return "win" if platform.system() == "Windows" else "mac"


def defaults():
    ex = store.read_json(EXAMPLE_FILE, {}) or {}
    return copy.deepcopy(ex.get(system()) or ex.get("mac") or {})


def _merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load():
    cfg = _merge(defaults(), store.read_json(LOCAL_FILE, {}) or {})
    cfg.setdefault("machine", system())
    cfg["_has_local"] = os.path.exists(LOCAL_FILE)
    return cfg


def save(new):
    data = {k: v for k, v in (new or {}).items() if not k.startswith("_")}
    store.write_json(LOCAL_FILE, data)
    return load()


def expand(p):
    return os.path.expanduser(os.path.expandvars(p or ""))
