# -*- coding: utf-8 -*-
"""HTTP 小工具。显式不走系统代理：本机服务都在 127.0.0.1，走代理会 503。"""
import json
import urllib.request
import uuid

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_json(url, timeout=10):
    with _opener.open(url, timeout=timeout) as r:
        return json.load(r)


def post_json(url, data, timeout=30):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with _opener.open(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def post_stream(url, data, timeout=3600):
    """逐行读取 NDJSON 流（ollama pull 用）"""
    body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    r = _opener.open(req, timeout=timeout)
    try:
        for line in r:
            line = line.strip()
            if line:
                yield json.loads(line)
    finally:
        r.close()


def post_multipart(url, fields, files, timeout=60):
    """files: {name: (filename, bytes, content_type)}"""
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode("utf-8"))
    for k, (fn, data, ctype) in files.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                      % (boundary, k, fn, ctype)).encode("utf-8") + data + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    req = urllib.request.Request(url, data=b"".join(parts),
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    with _opener.open(req, timeout=timeout) as r:
        return json.load(r)


def online(url, timeout=3):
    try:
        get_json(url, timeout=timeout)
        return True
    except Exception:
        return False
