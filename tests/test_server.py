import json
import threading
import urllib.error
import urllib.request

import pytest
from PIL import Image

from wb import comfy, jobs, llm, server, store


class Resp:
    def __init__(self, status, body, headers):
        self.status, self.raw, self.headers = status, body, headers

    @property
    def json(self):
        return json.loads(self.raw)


class Client:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, path, body=None, raw=None, ctype=None, headers=None):
        data, hdrs = None, {}
        if body is not None:
            data, hdrs = json.dumps(body).encode(), {"Content-Type": "application/json"}
        if raw is not None:
            data, hdrs = raw, {"Content-Type": ctype}
        headers = {**hdrs, **(headers or {})}
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as r:
                return Resp(r.status, r.read(), r.headers)
        except urllib.error.HTTPError as e:
            return Resp(e.code, e.read(), e.headers)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("COMIC_ROOT", str(tmp_path / "comic"))
    monkeypatch.setenv("WB_SETTINGS", str(tmp_path / "settings.json"))
    (tmp_path / "comic").mkdir()
    monkeypatch.setattr(comfy, "is_up", lambda: True)
    # dead port: a render that slips past validation must fail here, never reach the user's real ComfyUI
    monkeypatch.setattr(comfy, "BASE", "http://127.0.0.1:1")
    srv = server.make_server("127.0.0.1", 0, jobs.Jobs())
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield Client(srv.server_address[1]), tmp_path / "comic"
    srv.shutdown()
    srv.server_close()


def make_png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "blue").save(path)


def seed_chapter(root, with_char=True):
    state = store.create_chapter("ch-one", "第一章", "原文")
    if with_char:
        state["characters"] = [{"id": "c1", "name": "甲", "description": "", "ref_image": None, "uploads": []}]
        state["pages"] = [{"no": 1, "name": "a", "characters": ["c1"], "panels": [],
                           "prompt": "", "settings": {}, "versions": []}]
        store.save_chapter(state)
    return state


def test_create_and_get_chapter(api):
    c, root = api
    r = c.call("POST", "/api/chapters", {"slug": "ch-one", "title": "第一章", "text": "原文"})
    assert r.status == 200 and r.json["slug"] == "ch-one"
    assert (root / "ch-one" / "source.txt").read_text(encoding="utf-8") == "原文"
    got = c.call("GET", "/api/chapters/ch-one").json
    assert got["editable"] is True and got["title"] == "第一章"
    assert [x["slug"] for x in c.call("GET", "/api/chapters").json] == ["ch-one"]


def test_create_bad_slug_400(api):
    c, _ = api
    r = c.call("POST", "/api/chapters", {"slug": "Bad Slug", "title": "t", "text": "x"})
    assert r.status == 400 and r.json["error"] == "bad_slug"


def test_create_exists_409(api):
    c, _ = api
    body = {"slug": "ch-one", "title": "t", "text": "x"}
    c.call("POST", "/api/chapters", body)
    r = c.call("POST", "/api/chapters", body)
    assert r.status == 409 and r.json["error"] == "exists"


def test_render_when_comfy_down(api, monkeypatch):
    c, root = api
    seed_chapter(root)
    monkeypatch.setattr(comfy, "is_up", lambda: False)
    for path in ("/api/chapters/ch-one/pages/1/render", "/api/chapters/ch-one/characters/c1/render"):
        r = c.call("POST", path)
        assert r.status == 503 and r.json["error"] == "comfyui_down"
    assert c.call("GET", "/api/jobs").json == []


def test_file_path_traversal_403(api):
    c, root = api
    seed_chapter(root)
    (root / "secret.txt").write_text("nope")
    (root / "ch-one" / "ok.txt").write_text("fine")
    r = c.call("GET", "/file/ch-one/..%2Fsecret.txt")
    assert r.status == 403
    r = c.call("GET", "/file/ch-one/../secret.txt")
    assert r.status in (403, 404) and b"nope" not in r.raw
    r = c.call("GET", "/file/ch-one/ok.txt")
    assert r.status == 200 and r.raw == b"fine" and r.headers["Cache-Control"] == "no-store"
    assert c.call("GET", "/file/ch-one/missing.txt").status == 404
    assert c.call("GET", "/file/BAD/ok.txt").json["error"] == "no_such_chapter"


def test_upload_sets_ref(api):
    c, root = api
    seed_chapter(root)
    r = c.call("POST", "/api/chapters/ch-one/characters/c1/upload", raw=b"\x89PNGdata", ctype="image/png")
    assert r.status == 200
    ref = r.json["ref_image"]
    assert ref.startswith("characters/c1-upload-") and ref.endswith(".png")
    assert (root / "ch-one" / ref).read_bytes() == b"\x89PNGdata"
    char = store.load_chapter("ch-one")["characters"][0]
    assert char["ref_image"] == ref and char["uploads"] == [ref]
    bad = c.call("POST", "/api/chapters/ch-one/characters/c1/upload", raw=b"x", ctype="text/plain")
    assert bad.status == 415 and bad.json["error"] == "unsupported_media"
    nochar = c.call("POST", "/api/chapters/ch-one/characters/zz/upload", raw=b"x", ctype="image/png")
    assert nochar.status == 404 and nochar.json["error"] == "no_such_character"


def test_library_sets_ref(api):
    c, root = api
    seed_chapter(root)
    lib = root / "character-library" / "hero"
    make_png(lib / "reference.png")
    (lib / "character.md").write_text("勇敢的人", encoding="utf-8")
    assert c.call("GET", "/api/library").json[0]["name"] == "hero"
    r = c.call("POST", "/api/chapters/ch-one/characters/c1/library", {"name": "hero"})
    assert r.status == 200
    char = store.load_chapter("ch-one")["characters"][0]
    assert char["ref_image"].startswith("characters/c1-lib-") and char["description"] == "勇敢的人"
    assert (root / "ch-one" / char["ref_image"]).is_file()
    assert c.call("POST", "/api/chapters/ch-one/characters/c1/library", {"name": "nope"}).status == 404
    assert c.call("POST", "/api/chapters/ch-one/characters/zz/library", {"name": "hero"}).json["error"] == "no_such_character"


def test_legacy_chapter_readonly(api):
    c, root = api
    d = root / "old"
    make_png(d / "a.png")
    (d / "x.pdf").write_bytes(b"%PDF")
    got = c.call("GET", "/api/chapters/old").json
    assert got["editable"] is False and got["images"] == ["a.png"] and got["pdfs"] == ["x.pdf"]
    r = c.call("PUT", "/api/chapters/old", {"characters": [], "pages": [], "defaults": {}})
    assert r.status == 403 and r.json["error"] == "legacy_readonly"
    assert c.call("GET", "/api/chapters/nope").json["error"] == "no_such_chapter"


def test_put_replaces_only_content(api):
    c, root = api
    seed_chapter(root, with_char=False)
    cur = c.call("GET", "/api/chapters/ch-one").json
    cur.update(slug="hacked", title="hacked", characters=[{"id": "c1"}])
    r = c.call("PUT", "/api/chapters/ch-one", cur)
    assert r.status == 200
    disk = store.load_chapter("ch-one")
    assert disk["slug"] == "ch-one" and disk["title"] == "第一章" and disk["characters"] == [{"id": "c1"}]
    assert "editable" not in disk
    assert list((root / "ch-one").glob("workbench-backup-*.json"))
    assert c.call("PUT", "/api/chapters/ch-one", {"pages": []}).json["error"] == "bad_state"


def test_storyboard_and_prompt_errors(api, monkeypatch):
    c, root = api
    seed_chapter(root)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "not json")
    r = c.call("POST", "/api/chapters/ch-one/storyboard")
    assert r.status == 422 and r.json["error"] == "bad_storyboard"

    def boom(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(llm, "chat", boom)
    r = c.call("POST", "/api/chapters/ch-one/pages/1/prompt")
    assert r.status == 502 and r.json["error"] == "llm_error"
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "the prompt")
    r = c.call("POST", "/api/chapters/ch-one/pages/1/prompt")
    assert r.status == 200 and r.json["prompt"] == "the prompt"
    assert c.call("POST", "/api/chapters/ch-one/pages/9/prompt").json["error"] == "no_such_page"
    assert c.call("POST", "/api/chapters/ch-one/characters/zz/prompt").json["error"] == "no_such_character"


def test_current_and_pdf(api):
    c, root = api
    st = seed_chapter(root)
    d = root / "ch-one"
    make_png(d / "v1.png")
    st["pages"][0]["versions"] = [{"file": "v1.png", "seed": 1, "created": "x"}]
    store.save_chapter(st)
    r = c.call("POST", "/api/chapters/ch-one/pdf")
    assert r.status == 422 and r.json["error"] == "pages_without_current"
    assert c.call("POST", "/api/chapters/ch-one/pages/1/current", {"file": "zz.png"}).status == 422
    assert c.call("POST", "/api/chapters/ch-one/pages/1/current", {"file": "v1.png"}).status == 200
    r = c.call("POST", "/api/chapters/ch-one/pdf")
    assert r.status == 200 and r.json["file"] == "ch-one.pdf" and (d / "ch-one.pdf").is_file()


def test_settings_and_comfy(api, monkeypatch):
    c, _ = api
    s = c.call("GET", "/api/settings").json
    s["active"] = "x"
    s["profiles"].append({"name": "x", "base_url": "http://h/v1", "model": "m", "api_key": "", "unload": ""})
    assert c.call("PUT", "/api/settings", s).status == 200
    assert c.call("GET", "/api/settings").json["active"] == "x"
    assert c.call("PUT", "/api/settings", {"profiles": 1}).status == 400
    assert c.call("GET", "/api/comfy/status").json == {"up": True}
    started = []
    monkeypatch.setattr(comfy, "start", lambda: started.append(1))
    assert c.call("POST", "/api/comfy/start").status == 200 and started


def test_render_enqueues(api, monkeypatch):
    monkeypatch.setattr(llm, "unload", lambda profile: None)
    c, root = api
    st = seed_chapter(root)
    st["pages"][0]["prompt"] = "p"
    store.save_chapter(st)

    class Fake:
        ComfyError = comfy.ComfyError
        parse_ws = staticmethod(comfy.parse_ws)
        BASE = "http://127.0.0.1:1"
        build_graph = staticmethod(lambda *a, **k: {})
        submit = staticmethod(lambda g, cid: "pid")
        upload_image = staticmethod(lambda p, n: "n")

    server.JOBS.comfy = Fake  # make_server fixture shares this Jobs instance
    r = c.call("POST", "/api/chapters/ch-one/pages/1/render")
    assert r.status == 200 and r.json["status"] == "queued"
    assert len(c.call("GET", "/api/jobs").json) == 1


@pytest.mark.parametrize("prompt", ["", "  \n\t "])
def test_render_empty_prompt_422(api, monkeypatch, prompt):
    monkeypatch.setattr(llm, "unload", lambda profile: None)
    c, root = api
    st = seed_chapter(root)
    st["pages"][0]["prompt"] = prompt
    st["characters"][0]["sheet_prompt"] = prompt
    store.save_chapter(st)
    for path in ("/api/chapters/ch-one/pages/1/render", "/api/chapters/ch-one/characters/c1/render"):
        r = c.call("POST", path)
        assert r.status == 422 and r.json["error"] == "no_prompt"
    st["characters"][0].pop("sheet_prompt")
    store.save_chapter(st)
    assert c.call("POST", "/api/chapters/ch-one/characters/c1/render").json["error"] == "no_prompt"
    assert c.call("GET", "/api/jobs").json == []


def test_put_edited_prompt_rewrites_prompt_md_with_backup(api):
    c, root = api
    st = seed_chapter(root)
    st["pages"][0]["prompt"] = "old prompt"
    store.save_chapter(st)
    pdir = root / "ch-one" / "prompts"
    pdir.mkdir()
    (pdir / "01-page-a.md").write_text("old prompt", encoding="utf-8")
    cur = c.call("GET", "/api/chapters/ch-one").json
    cur["pages"][0]["prompt"] = "  new 手改\n prompt  "
    assert c.call("PUT", "/api/chapters/ch-one", cur).status == 200
    assert (pdir / "01-page-a.md").read_text(encoding="utf-8") == "  new 手改\n prompt  "
    (bak,) = pdir.glob("01-page-a-backup-*.md")
    assert bak.read_text(encoding="utf-8") == "old prompt"
    cur["defaults"]["count"] = 2  # prompt unchanged: md untouched, no new backup
    assert c.call("PUT", "/api/chapters/ch-one", cur).status == 200
    assert len(list(pdir.glob("01-page-a-backup-*.md"))) == 1


def test_put_writes_characters_md(api):
    c, root = api
    seed_chapter(root)
    cur = c.call("GET", "/api/chapters/ch-one").json
    cur["characters"][0].update(description="高个", ref_image="characters/c1-upload-x.png")
    assert c.call("PUT", "/api/chapters/ch-one", cur).status == 200
    md = root / "ch-one" / "characters" / "characters.md"
    text = md.read_text(encoding="utf-8")
    assert "甲" in text and "高个" in text and "characters/c1-upload-x.png" in text
    assert c.call("PUT", "/api/chapters/ch-one", cur).status == 200  # unchanged: no backup churn
    assert not list(md.parent.glob("characters-backup-*.md"))
    cur["characters"][0]["description"] = "矮个"
    assert c.call("PUT", "/api/chapters/ch-one", cur).status == 200
    (bak,) = md.parent.glob("characters-backup-*.md")
    assert "高个" in bak.read_text(encoding="utf-8") and "矮个" in md.read_text(encoding="utf-8")


def test_bad_host_403(api):
    c, root = api
    port = c.base.rsplit(":", 1)[1]
    for host in ("evil.example", f"evil.example:{port}", "127.0.0.1:1", f"127.0.0.2:{port}"):
        for path in ("/api/chapters", "/", "/file/x/y"):
            r = c.call("GET", path, headers={"Host": host})
            assert r.status == 403 and r.json["error"] == "bad_host", (host, path)
    assert c.call("GET", "/api/chapters", headers={"Host": f"localhost:{port}"}).status == 200
    assert c.call("GET", "/api/chapters").status == 200  # 127.0.0.1:<port>


def test_json_routes_require_json_content_type_415(api):
    c, root = api
    seed_chapter(root)
    body = json.dumps({"slug": "ch-two", "title": "t", "text": "x"}).encode()
    for ctype in ("text/plain", "application/x-www-form-urlencoded"):
        r = c.call("POST", "/api/chapters", raw=body, ctype=ctype)
        assert r.status == 415 and r.json["error"] == "unsupported_media"
    assert not (root / "ch-two").exists()
    r = c.call("PUT", "/api/settings", raw=b'{"profiles":[],"active":"","templates":{}}', ctype="text/plain")
    assert r.status == 415
    r = c.call("POST", "/api/chapters", raw=body, ctype="application/json; charset=utf-8")
    assert r.status == 200


def test_model_reply_errors_are_llm_error_disk_errors_are_internal(api, monkeypatch):
    c, root = api
    seed_chapter(root)
    monkeypatch.setattr(llm, "_post", lambda *a, **k: '{"error": "no choices here"}')
    for path in ("/api/chapters/ch-one/storyboard", "/api/chapters/ch-one/pages/1/prompt"):
        r = c.call("POST", path)
        assert r.status == 502 and r.json["error"] == "llm_error", path
    monkeypatch.setattr(llm, "_post", lambda *a, **k: "not json at all")
    assert c.call("POST", "/api/chapters/ch-one/pages/1/prompt").json["error"] == "llm_error"

    def timeout(*a, **k):
        raise TimeoutError("timed out")
    monkeypatch.setattr(llm, "_post", timeout)
    assert c.call("POST", "/api/chapters/ch-one/pages/1/prompt").json["error"] == "llm_error"
    monkeypatch.setattr(llm, "_post", lambda *a, **k: json.dumps({"choices": [{"message": {"content": "ok"}}]}))
    (root / "ch-one" / "prompts").write_text("a file where the prompts dir should be")
    r = c.call("POST", "/api/chapters/ch-one/pages/1/prompt")
    assert r.status == 500 and r.json["error"] == "internal"


@pytest.mark.parametrize("where,count", [("page", 0), ("page", -2), ("defaults", 0), ("page", 1.5), ("page", "2")])
def test_render_bad_count_422(api, monkeypatch, where, count):
    monkeypatch.setattr(llm, "unload", lambda profile: None)
    c, root = api
    st = seed_chapter(root)
    st["pages"][0]["prompt"] = "p"
    if where == "page":
        st["pages"][0]["settings"]["count"] = count
    else:
        st["defaults"]["count"] = count
    store.save_chapter(st)
    r = c.call("POST", "/api/chapters/ch-one/pages/1/render")
    assert r.status == 422 and r.json["error"] == "bad_count"
    assert c.call("GET", "/api/jobs").json == []
