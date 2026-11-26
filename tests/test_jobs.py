import json

import pytest
from PIL import Image

from wb import comfy as real_comfy
from wb import jobs, llm, settings, store


class FakeComfy:
    BASE = "http://127.0.0.1:8188"
    ComfyError = real_comfy.ComfyError
    parse_ws = staticmethod(real_comfy.parse_ws)

    def __init__(self, log):
        self.log = log
        self.graphs = []
        self.uploads = []
        self.hist = {}

    def history(self, pid):
        return self.hist.get(pid)

    def build_graph(self, prompt, negative, width, height, count, seed, mode, ref_name, prefix, steps=None):
        self.graphs.append({"prompt": prompt, "negative": negative, "width": width,
                            "height": height, "count": count, "seed": seed, "mode": mode,
                            "ref_name": ref_name, "prefix": prefix, "steps": steps})
        return {"g": len(self.graphs)}

    def upload_image(self, path, name):
        self.uploads.append((path, name))
        return f"up-{name}"

    def submit(self, graph, client_id):
        self.log.append("submit")
        return "pid1"

    def outputs(self, pid):
        return [{"filename": "a.png"}]

    def download(self, img, dest):
        Image.new("RGB", (8, 8), "red").save(dest)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("COMIC_ROOT", str(tmp_path / "root"))
    monkeypatch.setenv("WB_SETTINGS", str(tmp_path / "s.json"))
    settings.save_settings({"profiles": [{"name": "p", "base_url": "http://x/v1", "model": "m",
                                          "api_key": "", "unload": ""}], "active": "p",
                            "templates": {}})
    log = []
    monkeypatch.setattr(llm, "_post", lambda *a, **k: log.append("unload"))
    state = store.create_chapter("ch", "T", "text")
    d = store.comic_root() / "ch"
    (d / "characters").mkdir()
    for cid in ("c1", "c2"):
        Image.new("RGB", (30, 40), "blue").save(d / "characters" / f"{cid}.png")
    state["characters"] = [
        {"id": "c1", "name": "A", "description": "", "ref_image": "characters/c1.png",
         "uploads": [], "sheet_prompt": "sheet A"},
        {"id": "c2", "name": "B", "description": "", "ref_image": "characters/c2.png",
         "uploads": [], "sheet_prompt": "sheet B"}]
    state["pages"] = [{"no": 1, "name": "intro", "characters": ["c1", "c2"], "panels": [],
                       "prompt": "exact 原样 prompt", "settings": {"seed": 7}, "versions": []}]
    store.save_chapter(state)
    return jobs.Jobs(comfy=FakeComfy(log)), log


def feed(j, *msgs):
    for m in msgs:
        j.on_ws(m)


PROGRESS = {"type": "progress", "data": {"prompt_id": "pid1", "value": 3, "max": 40}}
DONE = {"type": "executing", "data": {"prompt_id": "pid1", "node": None}}
ERR = {"type": "execution_error", "data": {"prompt_id": "pid1"}}


def test_enqueue_page_uses_prompt_verbatim_and_refs(env):
    j, _ = env
    job = j.enqueue("ch", "page", 1)
    g = j.comfy.graphs[0]
    assert g["prompt"] == "exact 原样 prompt" and g["negative"] == ""
    assert g["seed"] == 7 and g["prefix"] == "wb_ch_01-page-intro"
    (composed, name), = j.comfy.uploads
    assert composed.parent == store.comic_root() / "ch" / "characters" and composed.exists()
    assert composed.name.startswith("ref-page-01-")
    assert g["ref_name"] == f"up-{name}"
    assert job["status"] == "queued" and j.list()[0]["id"] == job["id"]


def test_progress_and_done(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    feed(j, PROGRESS)
    assert (j.list()[0]["status"], j.list()[0]["step"], j.list()[0]["max"]) == ("running", 3, 40)
    feed(j, DONE)
    assert j.list()[0]["status"] == "done"
    st = store.load_chapter("ch")
    page = st["pages"][0]
    assert len(page["versions"]) == 1 and page["versions"][0]["seed"] == 7
    assert (store.comic_root() / "ch" / page["current"]).exists()


def test_error_status(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    before = (store.comic_root() / "ch" / "workbench.json").read_text(encoding="utf-8")
    feed(j, PROGRESS, ERR)
    assert j.list()[0]["status"] == "error" and j.list()[0]["error"]
    assert (store.comic_root() / "ch" / "workbench.json").read_text(encoding="utf-8") == before


def test_unload_before_render_only_for_ollama(env):
    j, log = env
    s = settings.load_settings()
    s["profiles"][0]["unload"] = "ollama"
    settings.save_settings(s)
    j.enqueue("ch", "page", 1)
    assert log == ["unload", "submit"]
    s["profiles"][0]["unload"] = ""
    settings.save_settings(s)
    log.clear()
    j.enqueue("ch", "page", 1)
    assert log == ["submit"]


def test_character_render_saved_as_ref_when_none(env):
    j, _ = env
    st = store.load_chapter("ch")
    st["characters"][0]["ref_image"] = None
    store.save_chapter(st)
    j.enqueue("ch", "character", "c1")
    g = j.comfy.graphs[0]
    assert (g["prompt"], g["width"], g["height"], g["count"], g["ref_name"]) == (
        "sheet A", 1472, 1088, 1, None)
    feed(j, DONE)
    c = store.load_chapter("ch")["characters"][0]
    assert len(c["renders"]) == 1 and c["ref_image"] == c["renders"][0]
    assert (store.comic_root() / "ch" / c["ref_image"]).exists()


def test_list_not_blocked_while_finishing(env):
    import threading
    j, _ = env
    j.enqueue("ch", "page", 1)
    started, release = threading.Event(), threading.Event()
    real_download = j.comfy.download

    def slow_download(img, dest):
        started.set()
        release.wait(5)
        real_download(img, dest)

    j.comfy.download = slow_download
    t = threading.Thread(target=j.on_ws, args=(DONE,))
    t.start()
    try:
        assert started.wait(5)
        result = []
        lt = threading.Thread(target=lambda: result.append(j.list()))
        lt.start()
        lt.join(1)
        assert result and result[0][0]["status"] == "finishing"
        j.on_ws(DONE)  # duplicate done must not finish twice
    finally:
        release.set()
        t.join(5)
    assert j.list()[0]["status"] == "done"
    assert len(store.load_chapter("ch")["pages"][0]["versions"]) == 1


def test_character_renders_never_overwrite(env):
    j, _ = env
    for _i in range(2):
        j.enqueue("ch", "character", "c1")
        j.on_ws(DONE)
        j._by_pid.clear()  # fake submit reuses pid1
    renders = store.load_chapter("ch")["characters"][0]["renders"]
    assert len(set(renders)) == 2
    assert all((store.comic_root() / "ch" / r).exists() for r in renders)


def test_page_steps_setting_passed_else_mode_default(env):
    j, _ = env
    st = store.load_chapter("ch")
    st["defaults"]["mode"] = "full"
    st["pages"][0]["settings"]["steps"] = 12
    store.save_chapter(st)
    j.enqueue("ch", "page", 1)
    st["pages"][0]["settings"].pop("steps")
    store.save_chapter(st)
    j.enqueue("ch", "page", 1)
    assert [g["steps"] for g in j.comfy.graphs] == [12, None]


def test_start_ws_ignores_system_proxy(monkeypatch):
    import base64
    import hashlib
    import socket
    import struct
    import threading
    import time

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        c, _ = srv.accept()
        req = c.recv(4096).decode()
        key = next(l.split(": ")[1] for l in req.split("\r\n") if l.lower().startswith("sec-websocket-key"))
        acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        msg = json.dumps({"type": "progress", "data": {"prompt_id": "p", "value": 1, "max": 8}}).encode()
        c.sendall(b"\x81" + bytes([len(msg)]) + msg)
        time.sleep(2)

    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")   # dead proxy: a ws client that honours it never connects
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    fc = FakeComfy([])
    fc.BASE = f"http://127.0.0.1:{srv.getsockname()[1]}"
    j = jobs.Jobs(comfy=fc)
    got, reconciled = [], []
    j.on_ws = got.append
    j.reconcile = lambda: reconciled.append(1)
    j.start_ws()
    for _ in range(40):
        if got:
            break
        time.sleep(0.1)
    assert got and got[0]["type"] == "progress"
    assert reconciled  # reconcile runs on every (re)connect


def test_unload_failure_does_not_block_render(env, monkeypatch, capsys):
    import urllib.error
    j, log = env
    s = settings.load_settings()
    s["profiles"][0]["unload"] = "ollama"
    settings.save_settings(s)

    def dead(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(llm, "_post", dead)
    job = j.enqueue("ch", "page", 1)
    assert job["status"] == "queued" and log == ["submit"]
    assert "unload" in capsys.readouterr().err


OK_HIST = {"outputs": {"485": {"images": [{"filename": "a.png"}]}},
           "status": {"status_str": "success", "completed": True, "messages": []}}
ERR_HIST = {"outputs": {}, "status": {"status_str": "error", "completed": False,
                                      "messages": [["execution_interrupted", {"prompt_id": "pid1"}]]}}


def test_reconcile_finishes_job_whose_done_was_missed(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    feed(j, PROGRESS)
    j.reconcile()  # not in history yet: untouched
    assert j.list()[0]["status"] == "running"
    j.comfy.hist["pid1"] = OK_HIST
    j.reconcile()
    assert j.list()[0]["status"] == "done"
    assert len(store.load_chapter("ch")["pages"][0]["versions"]) == 1
    j.reconcile()
    feed(j, DONE)  # late duplicate done: no second import
    assert len(store.load_chapter("ch")["pages"][0]["versions"]) == 1


def test_reconcile_error_history_marks_error(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    j.comfy.hist["pid1"] = ERR_HIST
    j.reconcile()
    assert j.list()[0]["status"] == "error" and j.list()[0]["error"]
    assert store.load_chapter("ch")["pages"][0]["versions"] == []


def test_reconcile_unknown_pid_or_comfy_down_leaves_job(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    j.comfy.hist["other"] = OK_HIST
    j.reconcile()
    assert j.list()[0]["status"] == "queued"

    def down(pid):
        raise OSError("refused")
    j.comfy.history = down
    j.reconcile()
    assert j.list()[0]["status"] == "queued"


def test_ws_interrupted_is_error(env):
    j, _ = env
    j.enqueue("ch", "page", 1)
    feed(j, PROGRESS, {"type": "execution_interrupted", "data": {"prompt_id": "pid1"}})
    assert j.list()[0]["status"] == "error"


def test_same_page_twice_uploads_distinct_names_and_composites(env):
    import re
    j, _ = env
    j.enqueue("ch", "page", 1)
    j.enqueue("ch", "page", 1)
    (p1, n1), (p2, n2) = j.comfy.uploads
    assert n1 != n2 and p1 != p2 and p1.exists() and p2.exists()
    assert all(re.fullmatch(r"wb_ch_01-page-intro_[0-9a-f]{8}\.png", n) for n in (n1, n2))
    st = store.load_chapter("ch")
    st["pages"][0]["characters"] = ["c1"]  # single ref: uploaded from the ref itself, still unique
    store.save_chapter(st)
    j.enqueue("ch", "page", 1)
    (p3, n3), = j.comfy.uploads[2:]
    assert p3.name == "c1.png" and re.fullmatch(r"wb_ch_01-page-intro_[0-9a-f]{8}\.png", n3)


def test_turbo_page_records_fixed_8_steps_despite_override(env):
    j, _ = env
    st = store.load_chapter("ch")
    st["pages"][0]["settings"].update(mode="turbo", steps=30)
    store.save_chapter(st)
    job = j.enqueue("ch", "page", 1)
    assert job["params"]["steps"] == 8
    assert j.comfy.graphs[-1]["mode"] == "turbo"


def test_version_and_render_entries_carry_render_params(env):
    j, _ = env
    st = store.load_chapter("ch")
    st["defaults"]["mode"] = "full"
    prompt = "  第一行\n  'exact' 原样  \n"
    st["pages"][0]["prompt"] = prompt
    st["pages"][0]["settings"].update(negative=" blur ", mode="lora8", count=2)
    st["characters"][0]["sheet_prompt"] = "\tsheet 原样 "
    store.save_chapter(st)
    job = j.enqueue("ch", "page", 1)
    assert job["params"]["prompt"] == prompt
    feed(j, DONE)
    vs = store.load_chapter("ch")["pages"][0]["versions"]
    want = {"prompt": prompt, "negative": " blur ", "mode": "lora8", "steps": 8,
            "width": 832, "height": 1472, "count": 2, "seed": 7}
    assert len(vs) == 1 and all(v[k] == want[k] for v in vs for k in want)
    j._by_pid.clear()
    j.enqueue("ch", "character", "c1")
    feed(j, DONE)
    c = store.load_chapter("ch")["characters"][0]
    (entry,) = c["render_versions"]
    assert entry["file"] == c["renders"][-1] and entry["prompt"] == "\tsheet 原样 "
    assert (entry["width"], entry["height"], entry["count"], entry["steps"]) == (1472, 1088, 1, 40)
