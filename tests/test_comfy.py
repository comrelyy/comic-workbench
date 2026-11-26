import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from wb import comfy


def test_graph_full_defaults():
    g = comfy.build_graph("P", "", 832, 1472, 1, 20261121, "full", "ref.png", "x")
    k = g["458"]["inputs"]
    assert (k["steps"], k["cfg"], k["sampler_name"], k["scheduler"], k["denoise"]) == (40, 5.0, "er_sde", "simple", 1.0)
    assert g["452"]["inputs"]["prompt"] == "P"
    assert g["480"]["inputs"]["model"] == ["451", 0]
    assert "486" not in g
    assert g["452"]["inputs"]["images.image_1"] == ["470", 0]
    assert g["452"]["inputs"]["vae"] == ["454", 0]
    assert g["470"]["inputs"]["image"] == "ref.png"
    assert g["456"]["inputs"] == {"width": 832, "height": 1472, "batch_size": 1}
    assert g["485"]["inputs"]["filename_prefix"] == "x"


def test_graph_lora8():
    g = comfy.build_graph("P", "N", 832, 1472, 2, 1, "lora8", None, "x")
    k = g["458"]["inputs"]
    assert (k["steps"], k["cfg"], k["sampler_name"]) == (8, 1.0, "euler")
    assert g["480"]["inputs"]["model"] == ["486", 0]
    assert g["486"]["inputs"]["model"] == ["451", 0]
    assert g["486"]["inputs"]["strength_model"] == 1.0
    assert g["456"]["inputs"]["batch_size"] == 2
    assert g["452"]["inputs"]["negative_prompt"] == "N"


def test_graph_turbo():
    g = comfy.build_graph("P", "N", 832, 1472, 2, 7, "turbo", None, "x")
    assert g["451"]["inputs"]["unet_name"] == "qwen-image-2.1-turbo-Q8_0.gguf"
    assert "458" not in g and "486" not in g
    assert g["480"]["inputs"]["model"] == ["451", 0]
    assert g["484"]["inputs"]["sigmas"] == "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"
    assert g["487"]["inputs"]["sampler_name"] == "euler"
    assert g["488"]["inputs"]["noise_seed"] == 7
    assert g["489"]["inputs"] == {"model": ["480", 0], "positive": ["452", 0], "negative": ["452", 1], "cfg": 1.0}
    assert g["490"]["inputs"] == {"noise": ["488", 0], "guider": ["489", 0], "sampler": ["487", 0],
                                  "sigmas": ["484", 0], "latent_image": ["456", 0]}
    assert g["457"]["inputs"]["samples"] == ["490", 0]
    assert g["456"]["inputs"]["batch_size"] == 2
    assert g["452"]["inputs"]["negative_prompt"] == "N"


def test_graph_turbo_ignores_steps_and_keeps_reference():
    a = comfy.build_graph("P", "", 8, 8, 1, 1, "turbo", "ref.png", "x", steps=30)
    assert a == comfy.build_graph("P", "", 8, 8, 1, 1, "turbo", "ref.png", "x")
    assert a["452"]["inputs"]["images.image_1"] == ["470", 0]
    assert comfy._MODES["turbo"]["steps"] == 8


def test_graph_without_reference():
    g = comfy.build_graph("P", "", 832, 1472, 1, 1, "full", None, "x")
    assert "470" not in g
    assert "images.image_1" not in g["452"]["inputs"]
    assert "vae" not in g["452"]["inputs"]


def test_prompt_verbatim():
    p = '第一行 "引号"\n第二行 \'single\' \\ {x}'
    g = comfy.build_graph(p, p, 832, 1472, 1, 1, "full", None, "x")
    assert g["452"]["inputs"]["prompt"] == p
    assert g["452"]["inputs"]["negative_prompt"] == p


def test_parse_ws():
    assert comfy.parse_ws({"type": "progress", "data": {"prompt_id": "a", "value": 3, "max": 40}}) == ("progress", "a", 3, 40)
    assert comfy.parse_ws({"type": "executing", "data": {"prompt_id": "a", "node": None}}) == ("done", "a", 0, 0)
    assert comfy.parse_ws({"type": "execution_error", "data": {"prompt_id": "a"}}) == ("error", "a", 0, 0)
    assert comfy.parse_ws({"type": "executing", "data": {"prompt_id": "a", "node": "458"}}) is None
    assert comfy.parse_ws({"type": "status", "data": {}}) is None
    assert comfy.parse_ws({"type": "execution_interrupted", "data": {"prompt_id": "a"}})[:2] == ("error", "a")


@pytest.fixture
def server(monkeypatch):
    seen = []
    state = {"status": 200, "body": b"{}"}

    class H(BaseHTTPRequestHandler):
        def _reply(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.command, self.path, self.headers.get("Content-Type", ""), self.rfile.read(n)))
            self.send_response(state["status"])
            self.end_headers()
            self.wfile.write(state["body"])

        do_GET = do_POST = _reply

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(comfy, "BASE", f"http://127.0.0.1:{srv.server_port}")
    yield seen, state
    srv.shutdown()


def test_submit_ok(server):
    seen, state = server
    state["body"] = b'{"prompt_id": "pid1"}'
    assert comfy.submit({"1": {}}, "cid") == "pid1"
    assert json.loads(seen[0][3]) == {"prompt": {"1": {}}, "client_id": "cid"}


def test_submit_error(server):
    _, state = server
    state["status"], state["body"] = 400, b'{"node_errors": {"452": "bad"}}'
    with pytest.raises(comfy.ComfyError) as e:
        comfy.submit({}, "cid")
    assert "node_errors" in str(e.value)


def test_is_up(server, monkeypatch):
    assert comfy.is_up() is True
    monkeypatch.setattr(comfy, "BASE", "http://127.0.0.1:1")
    assert comfy.is_up() is False


def test_upload_image(server, tmp_path):
    seen, state = server
    state["body"] = b'{"name": "r.png"}'
    f = tmp_path / "r.png"
    f.write_bytes(b"\x89PNGdata")
    assert comfy.upload_image(f, "wb_x_ab12cd34.png") == "r.png"
    _, path, ctype, body = seen[0]
    assert path == "/upload/image" and ctype.startswith("multipart/form-data; boundary=")
    assert b'name="image"; filename="wb_x_ab12cd34.png"' in body and b"\x89PNGdata" in body
    assert b'name="overwrite"\r\n\r\nfalse\r\n' in body


def test_outputs_and_download(server, tmp_path):
    seen, state = server
    state["body"] = json.dumps({"p": {"outputs": {"485": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}}}}).encode()
    imgs = comfy.outputs("p")
    assert imgs[0]["filename"] == "a.png"
    state["body"] = b"IMGBYTES"
    dest = tmp_path / "o.png"
    comfy.download(imgs[0], dest)
    assert dest.read_bytes() == b"IMGBYTES"
    assert seen[-1][1].startswith("/view?filename=a.png")


def test_start_uses_detached_popen(monkeypatch, tmp_path):
    calls = {}
    monkeypatch.setattr(comfy.subprocess, "Popen", lambda *a, **k: calls.update(a=a, k=k))
    monkeypatch.setattr(comfy, "LOG", tmp_path / "log.txt")
    comfy.start()
    assert calls["a"][0][1].endswith("ComfyUI/main.py")
    assert calls["k"]["start_new_session"] is True
    assert calls["k"]["cwd"].endswith("ComfyUI")


def test_graph_steps_override():
    assert comfy.build_graph("P", "", 8, 8, 1, 1, "full", None, "x", steps=12)["458"]["inputs"]["steps"] == 12
    assert comfy.build_graph("P", "", 8, 8, 1, 1, "lora8", None, "x", steps=None)["458"]["inputs"]["steps"] == 8
    assert comfy.build_graph("P", "", 8, 8, 1, 1, "full", None, "x")["458"]["inputs"]["steps"] == 40


def test_history_present_and_absent(server):
    seen, state = server
    state["body"] = json.dumps({"p": {"outputs": {}, "status": {"status_str": "success"}}}).encode()
    assert comfy.history("p")["status"]["status_str"] == "success"
    assert seen[-1][1] == "/history/p"
    state["body"] = b"{}"
    assert comfy.history("p") is None
