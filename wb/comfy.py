"""Local ComfyUI client: graph builder, HTTP helpers, ws message parsing (no system proxy)."""
import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:8188"
HOME = Path.home()
PYTHON = HOME / "ComfyUI-venv/bin/python"
MAIN = HOME / "ComfyUI/main.py"
LOG = HOME / "ComfyUI/user/comic-workbench-comfy.log"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_MODES = {
    "full": {"steps": 40, "cfg": 5.0, "sampler_name": "er_sde"},
    "lora8": {"steps": 8, "cfg": 1.0, "sampler_name": "euler"},
    # official Qwen-Image-2.1-Turbo: fixed 8-step sigma schedule, no LoRA, ignores a steps override
    "turbo": {"steps": 8, "cfg": 1.0, "sampler_name": "euler"},
}
TURBO_SIGMAS = "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"


class ComfyError(Exception):
    pass


def build_graph(prompt, negative, width, height, count, seed, mode, ref_name, prefix, steps=None) -> dict:
    s = _MODES[mode]
    g = {
        "451": {"class_type": "UnetLoaderGGUF",
                "inputs": {"unet_name": "qwen-image-2.1-step90000-Q8_0.gguf"}},
        "480": {"class_type": "QwenImage21Cache",
                "inputs": {"model": ["451", 0], "device": "auto", "dtype": "default"}},
        "453": {"class_type": "CLIPLoader",
                "inputs": {"clip_name": "qwen3vl_8b_int8_convrot.safetensors",
                           "type": "qwen_image", "device": "default"}},
        "454": {"class_type": "VAELoader",
                "inputs": {"vae_name": "qwen_image_2.1_vae_bf16.safetensors"}},
        "452": {"class_type": "TextEncodeQwenImage21",
                "inputs": {"clip": ["453", 0], "prompt": prompt,
                           "negative_prompt": negative, "resolution": 1024}},
        "456": {"class_type": "EmptyLatentImage",
                "inputs": {"width": width, "height": height, "batch_size": count}},
        "458": {"class_type": "KSampler",
                "inputs": {"model": ["480", 0], "positive": ["452", 0], "negative": ["452", 1],
                           "latent_image": ["456", 0], "seed": seed, "steps": s["steps"] if steps is None else steps,
                           "cfg": s["cfg"], "sampler_name": s["sampler_name"],
                           "scheduler": "simple", "denoise": 1.0}},
        "457": {"class_type": "VAEDecode", "inputs": {"samples": ["458", 0], "vae": ["454", 0]}},
        "485": {"class_type": "SaveImage",
                "inputs": {"images": ["457", 0], "filename_prefix": prefix}},
    }
    if mode == "lora8":
        g["486"] = {"class_type": "LoraLoaderModelOnly",
                    "inputs": {"model": ["451", 0], "strength_model": 1.0,
                               "lora_name": "p_q_image_2.1_8_steps_v0.1_comfyui_bf16.safetensors"}}
        g["480"]["inputs"]["model"] = ["486", 0]
    if mode == "turbo":  # KSampler with 8 "simple" steps does not reproduce the official schedule
        g["451"]["inputs"]["unet_name"] = "qwen-image-2.1-turbo-Q8_0.gguf"
        del g["458"]
        g.update({
            "484": {"class_type": "ManualSigmas", "inputs": {"sigmas": TURBO_SIGMAS}},
            "487": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": s["sampler_name"]}},
            "488": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
            "489": {"class_type": "CFGGuider", "inputs": {"model": ["480", 0], "positive": ["452", 0],
                                                          "negative": ["452", 1], "cfg": s["cfg"]}},
            "490": {"class_type": "SamplerCustomAdvanced",
                    "inputs": {"noise": ["488", 0], "guider": ["489", 0], "sampler": ["487", 0],
                               "sigmas": ["484", 0], "latent_image": ["456", 0]}},
        })
        g["457"]["inputs"]["samples"] = ["490", 0]
    if ref_name:
        g["470"] = {"class_type": "LoadImage", "inputs": {"image": ref_name}}
        g["452"]["inputs"]["images.image_1"] = ["470", 0]
        g["452"]["inputs"]["vae"] = ["454", 0]
    return g


def _open(req, timeout):
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ComfyError(e.read().decode("utf-8", "replace")) from e


def is_up() -> bool:
    try:
        _open(urllib.request.Request(BASE + "/system_stats"), 2)
        return True
    except (ComfyError, OSError):
        return False


def start() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG, "ab")
    subprocess.Popen([str(PYTHON), str(MAIN)], cwd=str(MAIN.parent), start_new_session=True,
                     stdout=log, stderr=log)


def upload_image(path: Path, name: str) -> str:
    """Upload under the caller's unique name; overwrite=false so another job's input is never replaced."""
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode() + path.read_bytes() + (
        f'\r\n--{b}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\nfalse\r\n--{b}--\r\n').encode()
    req = urllib.request.Request(BASE + "/upload/image", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    return json.loads(_open(req, 60))["name"]


def submit(graph: dict, client_id: str) -> str:
    req = urllib.request.Request(BASE + "/prompt", method="POST",
                                 data=json.dumps({"prompt": graph, "client_id": client_id}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    return json.loads(_open(req, 30))["prompt_id"]


def history(prompt_id: str):
    """The /history entry for prompt_id, or None while ComfyUI has not finished it."""
    return json.loads(_open(urllib.request.Request(f"{BASE}/history/{prompt_id}"), 30)).get(prompt_id)


def outputs(prompt_id: str) -> list[dict]:
    hist = json.loads(_open(urllib.request.Request(f"{BASE}/history/{prompt_id}"), 30))
    return hist[prompt_id]["outputs"]["485"]["images"]


def download(img: dict, dest: Path) -> None:
    q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                "type": img.get("type", "output")})
    dest.write_bytes(_open(urllib.request.Request(f"{BASE}/view?{q}"), 60))


def parse_ws(msg: dict):
    t, d = msg.get("type"), msg.get("data") or {}
    if t == "progress":
        return ("progress", d.get("prompt_id", ""), d["value"], d["max"])
    if t == "executing" and d.get("node") is None:
        return ("done", d.get("prompt_id", ""), 0, 0)
    if t in ("execution_error", "execution_interrupted"):
        return ("error", d.get("prompt_id", ""), 0, 0)
    return None
