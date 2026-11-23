"""HTTP API (stdlib only), bound to 127.0.0.1."""
import json
import re
import shutil
import urllib.error
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from wb import comfy, gen, images, jobs as jobs_mod, llm, settings, store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
JOBS = None  # set by make_server

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        ".pdf": "application/pdf", ".md": "text/markdown; charset=utf-8",
        ".txt": "text/plain; charset=utf-8", ".json": "application/json",
        ".html": "text/html; charset=utf-8"}
UPLOAD_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
LLM_ERRORS = (llm.LLMError, urllib.error.URLError, OSError, KeyError, json.JSONDecodeError)


class ApiError(Exception):
    def __init__(self, status, code, detail=""):
        super().__init__(code)
        self.status, self.code, self.detail = status, code, detail


# ---- helpers ----

def _chapter_dir(slug: str) -> Path:
    d = store.comic_root() / slug
    if not store.SLUG_RE.match(slug) or not d.is_dir():
        raise ApiError(404, "no_such_chapter", slug)
    return d


def _editable(slug: str) -> Path:
    d = _chapter_dir(slug)
    if not (d / "workbench.json").is_file():
        raise ApiError(403, "legacy_readonly", slug)
    return d


def _find(items, key, value, code):
    for it in items:
        if it.get(key) == value:
            return it
    raise ApiError(404, code, str(value))


def _stamped(d: Path, rel_base: str, ext: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rel, n = f"{rel_base}-{stamp}.{ext}", 1
    while (d / rel).exists():
        n += 1
        rel = f"{rel_base}-{stamp}-{n}.{ext}"
    return rel


def _need_dict(body, *keys):
    if not isinstance(body, dict):
        raise ApiError(400, "bad_body", "JSON object expected")
    return [body.get(k) for k in keys]


def _llm_call(fn, *args):
    try:
        return fn(*args)
    except LLM_ERRORS as e:
        raise ApiError(502, "llm_error", str(e) or type(e).__name__)
    except ValueError as e:
        raise ApiError(422, "bad_storyboard", str(e))


def _prompt_gen(fn, slug, key, code, *args):
    s = settings.load_settings()
    try:
        profile = settings.active_profile(s)
    except KeyError as e:
        raise ApiError(502, "llm_error", str(e))
    try:
        return fn(slug, key, profile, s["templates"])
    except StopIteration:
        raise ApiError(404, code, str(key))
    except LLM_ERRORS as e:
        raise ApiError(502, "llm_error", str(e) or type(e).__name__)
    except ValueError as e:
        raise ApiError(422, "bad_storyboard", str(e))


# ---- routes: each returns (status, json-able) ----

def list_chapters(h):
    return 200, store.list_chapters()


def create_chapter(h):
    slug, title, text = _need_dict(h.json_body(), "slug", "title", "text")
    try:
        with store.CHAPTER_LOCK:
            state = store.create_chapter(slug, title or slug, text or "")
    except ValueError:
        raise ApiError(400, "bad_slug", str(slug))
    except FileExistsError:
        raise ApiError(409, "exists", str(slug))
    return 200, state


def get_chapter(h, slug):
    _chapter_dir(slug)
    if not (store.comic_root() / slug / "workbench.json").is_file():
        return 200, {"editable": False, "slug": slug, "title": slug, **store.legacy_files(slug)}
    return 200, {**store.load_chapter(slug), "editable": True}


def put_chapter(h, slug):
    _editable(slug)
    body = h.json_body()
    chars, pages, defaults = _need_dict(body, "characters", "pages", "defaults")
    if not (isinstance(chars, list) and isinstance(pages, list) and isinstance(defaults, dict)):
        raise ApiError(400, "bad_state", "characters/pages must be lists, defaults an object")
    with store.CHAPTER_LOCK:
        state = store.load_chapter(slug)
        old = {p.get("no"): p.get("prompt") for p in state["pages"]}
        state.update(characters=chars, pages=pages, defaults=defaults)
        store.save_chapter(state)
        for p in pages:
            if _prompt_md_stale(slug, p, old):
                gen.write_prompt_md(slug, p)
        gen.write_characters_md(state)
    return 200, {**state, "editable": True}


def _prompt_md_stale(slug, p, old) -> bool:
    """True when a hand edit changed this page's prompt and prompts/*.md no longer matches it."""
    if not (isinstance(p, dict) and isinstance(p.get("no"), int) and isinstance(p.get("prompt"), str)
            and isinstance(p.get("name"), str) and store.SLUG_RE.match(p["name"])):
        return False
    if p["prompt"] == old.get(p["no"]):
        return False
    f = store.comic_root() / slug / "prompts" / f"{images.page_stem(p)}.md"
    if not f.exists():
        return p["prompt"] != ""
    return f.read_bytes() != p["prompt"].encode("utf-8")


def storyboard(h, slug):
    _editable(slug)
    s = settings.load_settings()
    with store.CHAPTER_LOCK:
        state = _llm_call(lambda: gen.generate_storyboard(slug, settings.active_profile(s), s["templates"]))
    return 200, {**state, "editable": True}


def page_prompt(h, slug, no):
    _editable(slug)
    with store.CHAPTER_LOCK:
        out = _prompt_gen(gen.generate_page_prompt, slug, int(no), "no_such_page")
    return 200, {"prompt": out}


def char_prompt(h, slug, cid):
    _editable(slug)
    with store.CHAPTER_LOCK:
        out = _prompt_gen(gen.generate_character_prompt, slug, cid, "no_such_character")
    return 200, {"sheet_prompt": out}


def library(h):
    return 200, store.list_library()


def _char_state(slug, cid):
    state = store.load_chapter(slug)
    return state, _find(state["characters"], "id", cid, "no_such_character")


def char_library(h, slug, cid):
    d = _editable(slug)
    (name,) = _need_dict(h.json_body(), "name")
    with store.CHAPTER_LOCK:
        state, char = _char_state(slug, cid)
        entry = next((x for x in store.list_library() if x["name"] == name), None)
        if entry is None:
            raise ApiError(404, "no_such_library", str(name))
        rel = _stamped(d, f"characters/{cid}-lib", "png")
        (d / "characters").mkdir(exist_ok=True)
        shutil.copyfile(store.comic_root() / entry["image"], d / rel)
        char["ref_image"] = rel
        if not char.get("description"):
            char["description"] = entry["description"]
        store.save_chapter(state)
    return 200, char


def char_upload(h, slug, cid):
    d = _editable(slug)
    ext = UPLOAD_EXT.get(h.headers.get("Content-Type", "").split(";")[0].strip().lower())
    if not ext:
        raise ApiError(415, "unsupported_media", h.headers.get("Content-Type", ""))
    data = h.body()
    if not data:
        raise ApiError(400, "empty_body")
    with store.CHAPTER_LOCK:
        state, char = _char_state(slug, cid)
        rel = _stamped(d, f"characters/{cid}-upload", ext)
        (d / "characters").mkdir(exist_ok=True)
        (d / rel).write_bytes(data)
        char.setdefault("uploads", []).append(rel)
        char["ref_image"] = rel
        store.save_chapter(state)
    return 200, char


def _render(slug, kind, key):
    _editable(slug)
    if not comfy.is_up():
        raise ApiError(503, "comfyui_down", "ComfyUI is not running")
    with store.CHAPTER_LOCK:
        state = store.load_chapter(slug)
        if kind == "page":
            prompt = _find(state["pages"], "no", key, "no_such_page").get("prompt")
        else:
            prompt = _find(state["characters"], "id", key, "no_such_character").get("sheet_prompt")
        if not isinstance(prompt, str) or not prompt.strip():  # check only; the prompt itself is never trimmed
            raise ApiError(422, "no_prompt", "write or generate the prompt first")
        try:
            return 200, JOBS.enqueue(slug, kind, key)
        except comfy.ComfyError as e:
            raise ApiError(502, "comfy_error", str(e))
        except KeyError as e:
            raise ApiError(422, "no_prompt", f"missing {e}")


def page_render(h, slug, no):
    return _render(slug, "page", int(no))


def char_render(h, slug, cid):
    return _render(slug, "character", cid)


def page_current(h, slug, no):
    _editable(slug)
    (file,) = _need_dict(h.json_body(), "file")
    with store.CHAPTER_LOCK:
        state = store.load_chapter(slug)
        try:
            images.set_current(state, slug, int(no), file)
        except ValueError as e:
            msg = str(e)
            if msg.startswith("no_such_page"):
                raise ApiError(404, "no_such_page", msg)
            raise ApiError(422, "unknown_version", msg)
        store.save_chapter(state)
    return 200, _find(state["pages"], "no", int(no), "no_such_page")


def pdf(h, slug):
    _editable(slug)
    with store.CHAPTER_LOCK:
        state = store.load_chapter(slug)
        try:
            out = images.build_pdf(state, slug)
        except ValueError as e:
            msg = str(e)
            code = msg.split(":")[0]
            if code in ("pages_without_current", "no_pages"):
                raise ApiError(422, code, msg)
            raise
    return 200, {"file": out.name}


def list_jobs(h):
    return 200, JOBS.list()


def get_settings(h):
    return 200, settings.load_settings()


def put_settings(h):
    body = h.json_body()
    profiles, active, templates = _need_dict(body, "profiles", "active", "templates")
    if not (isinstance(profiles, list) and isinstance(active, str) and isinstance(templates, dict)):
        raise ApiError(400, "bad_settings", "profiles/active/templates required")
    settings.save_settings(body)
    return 200, body


def comfy_status(h):
    return 200, {"up": comfy.is_up()}


def comfy_start(h):
    try:
        comfy.start()
    except comfy.ComfyError as e:
        raise ApiError(502, "comfy_error", str(e))
    return 200, {"started": True}


S = r"([^/]+)"
ROUTES = [(m, re.compile("^" + p + "$"), f) for m, p, f in [
    ("GET", "/api/chapters", list_chapters),
    ("POST", "/api/chapters", create_chapter),
    ("GET", f"/api/chapters/{S}", get_chapter),
    ("PUT", f"/api/chapters/{S}", put_chapter),
    ("POST", f"/api/chapters/{S}/storyboard", storyboard),
    ("POST", f"/api/chapters/{S}/pages/(\\d+)/prompt", page_prompt),
    ("POST", f"/api/chapters/{S}/characters/{S}/prompt", char_prompt),
    ("GET", "/api/library", library),
    ("POST", f"/api/chapters/{S}/characters/{S}/library", char_library),
    ("POST", f"/api/chapters/{S}/characters/{S}/upload", char_upload),
    ("POST", f"/api/chapters/{S}/pages/(\\d+)/render", page_render),
    ("POST", f"/api/chapters/{S}/characters/{S}/render", char_render),
    ("POST", f"/api/chapters/{S}/pages/(\\d+)/current", page_current),
    ("POST", f"/api/chapters/{S}/pdf", pdf),
    ("GET", "/api/jobs", list_jobs),
    ("GET", "/api/settings", get_settings),
    ("PUT", "/api/settings", put_settings),
    ("GET", "/api/comfy/status", comfy_status),
    ("POST", "/api/comfy/start", comfy_start),
]]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # -- input --
    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def json_body(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            raise ApiError(415, "unsupported_media", "Content-Type application/json required")
        try:
            return json.loads(self.body() or b"null")
        except ValueError:
            raise ApiError(400, "bad_json")

    # -- output --
    def _send(self, status, data: bytes, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _file(self, path: Path):
        self._send(200, path.read_bytes(), MIME.get(path.suffix.lower(), "application/octet-stream"))

    # -- dispatch --
    def _handle(self, method):
        try:
            port = self.server.server_address[1]
            if self.headers.get("Host", "") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise ApiError(403, "bad_host", "only http://127.0.0.1 or localhost is served")
            path = urlsplit(self.path).path
            if method == "GET" and path == "/":
                index = WEB_DIR / "index.html"
                if not index.is_file():
                    raise ApiError(404, "no_ui", "web/index.html not found")
                return self._file(index)
            if method == "GET" and path.startswith("/file/"):
                return self._serve_chapter_file(path[len("/file/"):])
            for m, rx, fn in ROUTES:
                match = rx.match(path)
                if m == method and match:
                    status, obj = fn(self, *[unquote(g) for g in match.groups()])
                    return self._json(status, obj)
            raise ApiError(404, "not_found", path)
        except ApiError as e:
            self._json(e.status, {"error": e.code, "detail": e.detail})
        except StopIteration as e:
            self._json(404, {"error": "no_such_page", "detail": str(e)})
        except Exception as e:  # noqa: BLE001 - never let a handler thread die silently
            self._json(500, {"error": "internal", "detail": str(e) or type(e).__name__})

    def _serve_chapter_file(self, rest):
        slug, _, rel = unquote(rest).partition("/")
        d = _chapter_dir(slug).resolve()
        target = (d / rel).resolve()
        if d not in target.parents:
            raise ApiError(403, "forbidden", rel)
        if not target.is_file():
            raise ApiError(404, "not_found", rel)
        self._file(target)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


def make_server(host="127.0.0.1", port=8765, jobs=None):
    global JOBS
    JOBS = jobs or jobs_mod.Jobs()
    return ThreadingHTTPServer((host, port), Handler)


def main():
    srv = make_server()
    JOBS.start_ws()
    print(f"Comic workbench: http://127.0.0.1:{srv.server_address[1]}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
