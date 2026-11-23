"""OpenAI-compatible chat client (no system proxy)."""
import json
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


def _post(url: str, body: dict, api_key: str = "", timeout: float = 600) -> str:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise LLMError(f"{e.code}: {e.read().decode('utf-8', 'replace')[:500]}") from e


def chat(profile: dict, system: str, user: str, timeout=600) -> str:
    body = {
        "model": profile["model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
    }
    raw = _post(profile["base_url"].rstrip("/") + "/chat/completions", body, profile.get("api_key", ""), timeout)
    return json.loads(raw)["choices"][0]["message"]["content"]


def unload(profile: dict) -> None:
    if profile.get("unload") != "ollama":
        return
    base = profile["base_url"].rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    _post(base + "/api/generate", {"model": profile["model"], "keep_alive": 0}, profile.get("api_key", ""), 60)
