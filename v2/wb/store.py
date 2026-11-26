# -*- coding: utf-8 -*-
"""文件读写小工具：原子写 JSON、仓库内路径、安全拼路径。"""
import json
import os
import re
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "library")
LOCAL = os.path.join(ROOT, "local")
_lock = threading.RLock()


def path(*parts):
    return os.path.join(ROOT, *parts)


def rel(p):
    """仓库内绝对路径 -> 用 / 分隔的相对路径（记录里只存相对路径）"""
    return os.path.relpath(p, ROOT).replace(os.sep, "/")


def absr(relpath):
    """相对仓库的路径 -> 绝对路径，拒绝跳出仓库"""
    p = os.path.normpath(os.path.join(ROOT, *relpath.replace("\\", "/").split("/")))
    if not (p == ROOT or p.startswith(ROOT + os.sep)):
        raise ValueError("路径越界: %s" % relpath)
    return p


def read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(p, data):
    with _lock:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)


def slug(s):
    """名字 -> 适合做目录名的 id；中文保留（文件系统都支持），去掉危险字符"""
    s = re.sub(r"[\\/:*?\"<>|\s]+", "-", (s or "").strip()).strip("-.")
    return s or "untitled"


def unique_path(p):
    """同名不覆盖：a.md -> a-1.md"""
    if not os.path.exists(p):
        return p
    base, ext = os.path.splitext(p)
    i = 1
    while os.path.exists("%s-%d%s" % (base, i, ext)):
        i += 1
    return "%s-%d%s" % (base, i, ext)
