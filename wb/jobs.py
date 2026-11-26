"""Render job queue: submits graphs to ComfyUI and applies results from ws progress."""
import json
import random
import shutil
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from wb import comfy as real_comfy
from wb import images, llm, settings, store

CHAR_WIDTH, CHAR_HEIGHT = 1472, 1088


class Jobs:
    def __init__(self, comfy=real_comfy):
        self.comfy = comfy
        self.client_id = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._jobs = []
        self._by_pid = {}

    def list(self) -> list:
        with self._lock:
            return [dict(j) for j in self._jobs]

    def enqueue(self, slug: str, kind: str, key) -> dict:
        state = store.load_chapter(slug)
        d = store.comic_root() / slug
        d.mkdir(exist_ok=True)
        defaults = state["defaults"]
        ref_path = None
        if kind == "page":
            page = next(p for p in state["pages"] if p["no"] == key)
            cfg = {**defaults, **page.get("settings", {})}
            prompt, width, height = page["prompt"], cfg["width"], cfg["height"]
            refs = [d / c["ref_image"] for c in state["characters"]
                    if c["id"] in page["characters"] and c.get("ref_image")]
            stem = images.page_stem(page)
            prefix = f"wb_{slug}_{stem}"
            if len(refs) > 1:
                (d / "characters").mkdir(exist_ok=True)
                stamp, n = f"{datetime.now():%Y%m%d-%H%M%S}", 1
                dest = d / "characters" / f"ref-page-{key:02d}-{stamp}.png"
                while dest.exists():
                    n += 1
                    dest = d / "characters" / f"ref-page-{key:02d}-{stamp}-{n}.png"
                ref_path = images.compose_refs(refs, dest)
            elif refs:
                ref_path = refs[0]
        else:
            char = next(c for c in state["characters"] if c["id"] == key)
            cfg = dict(defaults)
            prompt, width, height = char["sheet_prompt"], CHAR_WIDTH, CHAR_HEIGHT
            stem = key
            prefix = f"wb_{slug}_{key}"
        steps = page.get("settings", {}).get("steps") if kind == "page" else None
        if cfg["mode"] == "turbo":  # fixed schedule; record what actually ran
            steps = None
        seed = cfg.get("seed")
        if seed is None:
            seed = random.randint(0, 2**32 - 1)
        count = cfg["count"] if kind == "page" else 1
        negative = cfg.get("negative", "")
        # provenance stored with every resulting version; prompt text exactly as submitted
        params = {"prompt": prompt, "negative": negative, "mode": cfg["mode"],
                  "steps": real_comfy._MODES[cfg["mode"]]["steps"] if steps is None else steps,
                  "width": width, "height": height, "count": count}
        try:  # best-effort: a dead or misconfigured model must never block rendering
            llm.unload(settings.active_profile(settings.load_settings()))
        except (llm.LLMError, OSError, ValueError) as e:
            print(f"comic-workbench: model unload failed, rendering anyway: {e}", file=sys.stderr)
        ref_name = None
        if ref_path:
            ref_name = self.comfy.upload_image(ref_path, f"wb_{slug}_{stem}_{uuid.uuid4().hex[:8]}.png")
        graph = self.comfy.build_graph(prompt, negative, width, height, count,
                                       seed, cfg["mode"], ref_name, prefix, steps=steps)
        with self._lock:
            pid = self.comfy.submit(graph, self.client_id)
            job = {"id": uuid.uuid4().hex, "slug": slug, "kind": kind, "key": key,
                   "status": "queued", "step": 0, "max": 0, "error": "", "params": params}
            self._jobs.append(job)
            self._by_pid[pid] = (job, seed)
        return dict(job)

    def on_ws(self, msg: dict) -> None:
        ev = self.comfy.parse_ws(msg)
        if not ev:
            return
        kind, pid, value, mx = ev
        with self._lock:
            entry = self._by_pid.get(pid)
            if not entry or entry[0]["status"] in ("finishing", "done", "error"):
                return
            job, seed = entry
            if kind == "progress":
                job.update(status="running", step=value, max=mx)
            elif kind == "error":
                job.update(status="error", error="execution_error")
            else:
                job["status"] = "finishing"
        if kind == "done":
            self._complete(job, pid, seed)

    def _complete(self, job: dict, pid: str, seed: int) -> None:
        """Import outputs; caller has already moved the job to "finishing" under the lock."""
        try:
            self._finish(job, pid, seed)
            status, err = "done", ""
        except Exception as e:  # noqa: BLE001 - surfaced to the UI via job["error"]
            status, err = "error", str(e) or type(e).__name__
        with self._lock:
            job.update(status=status, error=err)

    def reconcile(self) -> None:
        """Catch up on jobs whose ws "done"/error was missed, using ComfyUI's /history."""
        with self._lock:
            pending = [(pid, e) for pid, e in self._by_pid.items() if e[0]["status"] in ("queued", "running")]
        for pid, (job, seed) in pending:
            try:
                h = self.comfy.history(pid)
            except Exception as e:  # noqa: BLE001 - ComfyUI down/unreachable: try again later
                print(f"comic-workbench: reconcile {pid} failed: {e}", file=sys.stderr)
                continue
            if not h:
                continue
            failed = (h.get("status") or {}).get("status_str") == "error"
            if not failed and not h.get("outputs"):
                continue
            with self._lock:
                if job["status"] not in ("queued", "running"):
                    continue
                if failed:
                    job.update(status="error", error="execution_error")
                    continue
                job["status"] = "finishing"
            self._complete(job, pid, seed)

    def _finish(self, job: dict, pid: str, seed: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for i, img in enumerate(self.comfy.outputs(pid), 1):
                dest = Path(tmp) / f"out-{i}.png"
                self.comfy.download(img, dest)
                files.append(dest)
            with store.CHAPTER_LOCK:
                state = store.load_chapter(job["slug"])
                if job["kind"] == "page":
                    images.add_versions(state, job["key"], files, seed, job["params"])
                else:
                    char = next(c for c in state["characters"] if c["id"] == job["key"])
                    cdir = store.comic_root() / job["slug"] / "characters"
                    cdir.mkdir(exist_ok=True)
                    stamp, n = f"{datetime.now():%Y%m%d-%H%M%S}", 1
                    rel = f"characters/{job['key']}-{stamp}.png"
                    while (cdir.parent / rel).exists():
                        n += 1
                        rel = f"characters/{job['key']}-{stamp}-{n}.png"
                    shutil.move(str(files[0]), cdir.parent / rel)
                    char.setdefault("renders", []).append(rel)
                    char.setdefault("render_versions", []).append(
                        {"file": rel, "seed": seed, "created": datetime.now().isoformat(timespec="seconds"),
                         **job["params"]})
                    if not char.get("ref_image"):
                        char["ref_image"] = rel
                store.save_chapter(state)

    def start_ws(self) -> None:
        import websocket

        url = self.comfy.BASE.replace("http", "ws", 1) + f"/ws?clientId={self.client_id}"

        def reconcile_async(*_a):
            threading.Thread(target=self.reconcile, daemon=True).start()

        def timer():
            while True:
                time.sleep(60)
                self.reconcile()

        def run():
            while True:
                app = websocket.WebSocketApp(
                    url, on_open=reconcile_async,
                    on_message=lambda _ws, m: isinstance(m, str) and self.on_ws(json.loads(m)))
                # websocket-client only consults http_no_proxy when a proxy host is given; without this the
                # HTTP_PROXY env var is used for 127.0.0.1 and the connection (and all progress) is lost.
                app.run_forever(http_proxy_host="127.0.0.1", http_proxy_port=1, proxy_type="http",
                               http_no_proxy=["127.0.0.1", "localhost"])
                time.sleep(5)

        threading.Thread(target=run, daemon=True).start()
        threading.Thread(target=timer, daemon=True).start()
