# -*- coding: utf-8 -*-
"""测试用数据：最小的角色文档、Mac 工作流样本、假 ComfyUI。"""
import json
import os
import struct
import threading
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.environ.get("WB_TEST_ROOT", "")

STYLE_MD = """# 风格块（全作通用）

Semi-realistic 2.5D digital illustration, test style line.

# 文字规则（压成一句）
Dialogue in speech bubbles.

# Negative prompt（全作通用，否定项只放这里）
muted colors, film grain, watermark
"""

CHARS_MD = """# 角色设定

## 李伟杰
22-year-old fresh college graduate, tall slim man, short black hair.

## 许蓉
原文备注。
**作废**：characters/xurong-H-shirt-figure.png 勿再引用。

### 身份（逐字复用）
Xu Rong, a 27-year-old woman, black short wavy hair. Expression: lazy and aloof.

### 设定图专用细节
Signature outfit（参考照片造型）: silver sequined halter top, black leather mini skirt.
Home outfit: champagne-pink silk slip nightdress.

## 柳玉
带着 5 岁孩子的离异少妇。**规则：孩子出现的画面，柳玉只穿日常服装；性感服装与孩子不同框。**

### 身份（逐字复用）
Liu Yu, a 29-year-old young mother, low messy bun.

## 诗诗
2026-11-25 新增：柳玉的女儿，5 岁小女孩。
**规则：诗诗只出现在日常、温馨的画面里；她同框时所有人物着装得体，不使用衣橱里的性感服装。**
"""

WARDROBE_MD = """# 衣橱

## 许蓉（性感清冷）
| # | 中文 | Outfit 行 |
|---|---|---|
| 15 | 银灰吊带 + 黑皮裙 | Outfit: silver-gray camisole top with a deep V neckline, black leather mini skirt. |
| 20 | 海军蓝针织 + 包臀裙 | Outfit: navy-blue halter knit top, gray pencil mini skirt. |

> 20 号坐姿短裙出图时建议追加负面词：upskirt, cropped head。

## 柳玉（温柔少妇）
| # | 中文 | Outfit 行 |
|---|---|---|
| 29 | 米白衬衫 | Outfit: cream linen shirt with a low neckline. |
| 30 | 日常针织 | Outfit: soft knit cardigan with a deep V neckline. |

> 29 号领口很低，**诗诗同框时不用这套**。
> 30 号（日常装）：接孩子、做饭都用这套。**诗诗同框时把领口改为** `a modest round neckline`。
"""

# Mac 上实际的 Qwen-Image 2.1 工作流（API 格式，节选）
MAC_API = {
    "451": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "qwen-image-2.1-step90000-Q8_0.gguf"}},
    "453": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_8b_int8_convrot.safetensors", "type": "qwen_image", "device": "default"}},
    "454": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_2.1_vae_bf16.safetensors"}},
    "452": {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["453", 0], "prompt": "x", "negative_prompt": " ", "resolution": 1024}},
    "456": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "458": {"class_type": "KSampler", "inputs": {"model": ["451", 0], "positive": ["452", 0], "negative": ["452", 1], "latent_image": ["456", 0],
                                                 "seed": 1, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
    "457": {"class_type": "VAEDecode", "inputs": {"samples": ["458", 0], "vae": ["454", 0]}},
    "485": {"class_type": "SaveImage", "inputs": {"images": ["457", 0], "filename_prefix": "x"}},
}

# 旧式工作流：CLIPTextEncode，负面走 ConditioningZeroOut，cfg 4，不支持参考图
OLD_API = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "m.safetensors"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "x"}},
    "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
    "4": {"class_type": "EmptySD3LatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
                                               "seed": 1, "steps": 20, "cfg": 4.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
    "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
    "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "x"}},
}


def tiny_png():
    raw = b"\x00\xff\x00\x00"
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class FakeComfy:
    """最小的假 ComfyUI：收到 prompt 就排队，tick() 一次完成一个；可设置 fail / forget。"""

    def __init__(self, out_dir):
        self.out_dir = out_dir
        self.pending, self.history, self.prompts, self.uploads = [], {}, {}, []
        self.fail_next = False
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _j(self, o, code=200):
                b = json.dumps(o).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path == "/system_stats":
                    return self._j({"system": {"comfyui_version": "fake"}})
                if self.path == "/queue":
                    return self._j({"queue_running": [[0, p, {}, {}] for p in fake.pending[:1]],
                                    "queue_pending": [[i, p, {}, {}] for i, p in enumerate(fake.pending[1:])]})
                if self.path.startswith("/history/"):
                    pid = self.path.split("/")[-1]
                    return self._j({pid: fake.history[pid]} if pid in fake.history else {})
                self._j({}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                if self.path == "/upload/image":
                    fake.uploads.append(len(body))
                    return self._j({"name": "ref%d.png" % len(fake.uploads), "subfolder": "wb"})
                d = json.loads(body or b"{}")
                if self.path == "/prompt":
                    pid = uuid.uuid4().hex
                    fake.prompts[pid] = d["prompt"]
                    if d.get("front") and fake.pending:   # 插到正在跑的那张后面
                        fake.pending.insert(1, pid)
                    else:
                        fake.pending.append(pid)
                    return self._j({"prompt_id": pid})
                if self.path == "/queue":
                    for p in d.get("delete", []):
                        if p in fake.pending:
                            fake.pending.remove(p)
                    return self._j({})
                if self.path == "/interrupt":
                    if fake.pending:
                        fake.pending.pop(0)
                    return self._j({})
                self._j({}, 404)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def finish_one(self):
        if not self.pending:
            return None
        pid = self.pending.pop(0)
        if self.fail_next:
            self.fail_next = False
            self.history[pid] = {"status": {"status_str": "error", "messages": [["execution_error", {
                "node_type": "KSampler", "exception_message": "MPS backend out of memory"}]]}, "outputs": {}}
            return pid
        name = "fake_%s.png" % pid[:8]
        with open(os.path.join(self.out_dir, name), "wb") as f:
            f.write(tiny_png())
        self.history[pid] = {"status": {"status_str": "success"}, "outputs": {"9": {"images": [{"filename": name, "subfolder": "", "type": "output"}]}}}
        return pid

    def forget_running(self):
        """模拟 ComfyUI 重启：队列和历史都没了"""
        self.pending.clear()

    def close(self):
        self.srv.shutdown()
