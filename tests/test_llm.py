import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from wb import llm, settings


@pytest.fixture
def server():
    state = {"requests": [], "status": 200, "reply": "  原样\n文本  "}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            if state["status"] != 200:
                data = b"boom"
            else:
                data = json.dumps({"choices": [{"message": {"content": state["reply"]}}]}).encode()
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["base"] = f"http://127.0.0.1:{srv.server_port}/v1"
    yield state
    srv.shutdown()
    srv.server_close()


def profile(server, key="", unload=""):
    return {"name": "t", "base_url": server["base"], "model": "m", "api_key": key, "unload": unload}


def test_chat_returns_content_verbatim(server):
    out = llm.chat(profile(server), "sys", "usr")
    assert out == "  原样\n文本  "
    req = server["requests"][0]
    assert req["path"] == "/v1/chat/completions"
    assert req["body"] == {
        "model": "m",
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}],
        "stream": False,
    }


def test_chat_sends_auth_only_when_key(server):
    llm.chat(profile(server, key="k"), "s", "u")
    llm.chat(profile(server), "s", "u")
    with_key, without = server["requests"]
    assert with_key["headers"]["Authorization"] == "Bearer k"
    assert "Authorization" not in without["headers"]


def test_chat_error(server):
    server["status"] = 500
    with pytest.raises(llm.LLMError) as e:
        llm.chat(profile(server), "s", "u")
    assert "500" in str(e.value) and "boom" in str(e.value)


def test_unload_ollama(server):
    llm.unload(profile(server, unload="ollama"))
    req = server["requests"][0]
    assert req["path"] == "/api/generate"
    assert req["body"]["keep_alive"] == 0
    assert req["body"]["model"] == "m"


def test_unload_none(server):
    llm.unload(profile(server, unload=""))
    assert server["requests"] == []


def test_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("WB_SETTINGS", str(tmp_path / "s.json"))
    default = settings.load_settings()
    assert default["active"] == "本机 Ollama"
    assert settings.active_profile(default)["base_url"] == "http://127.0.0.1:11434/v1"
    assert set(default["templates"]) == {"storyboard", "page_prompt", "character_prompt"}
    s = json.loads(json.dumps(default))
    s["profiles"].append({"name": "x", "base_url": "http://h/v1", "model": "q", "api_key": "", "unload": ""})
    s["active"] = "x"
    settings.save_settings(s)
    assert settings.load_settings() == s
    assert settings.active_profile(s)["model"] == "q"
