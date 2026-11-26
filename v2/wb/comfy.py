# -*- coding: utf-8 -*-
"""ComfyUI 适配：工作流格式转换、能力探测、填参数、上传参考图、提交/查询、报错翻译。"""
import copy
import os
import re

from . import net

TEXT_KEYS = ("prompt", "text")
SAMPLERS = ("KSampler", "KSamplerAdvanced")
GUIDERS = ("CFGGuider", "DualCFGGuider", "BasicGuider")   # SamplerCustomAdvanced 的正负条件和 cfg 在 guider 上
SKIP_UI = ("Note", "MarkdownNote", "Reroute", "PrimitiveNode")
WIDGET_TYPES = ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO")
MAX_REFS = 16

_object_info = {}


# ---------------------------------------------------------------- 格式转换
def is_api(d):
    return isinstance(d, dict) and d and all(isinstance(v, dict) and "class_type" in v for v in d.values())


def object_info(base, cls):
    if cls not in _object_info:
        _object_info[cls] = net.get_json("%s/object_info/%s" % (base, cls), timeout=10).get(cls)
    return _object_info[cls]


def _is_widget(spec):
    t = spec[0] if isinstance(spec, (list, tuple)) and spec else spec
    return isinstance(t, list) or t in WIDGET_TYPES


def to_api(wf, base=None):
    """UI 格式 -> API 格式。支持三种：已是 API；带 widgets_values_named（旧 Windows 工作流）；
    普通 UI 导出（widgets_values 数组，需要 ComfyUI 在线拿 object_info 来对位）。"""
    if is_api(wf):
        return copy.deepcopy(wf)
    nodes = {n["id"]: n for n in wf.get("nodes", [])}
    links = {L[0]: (L[1], L[2]) for L in wf.get("links", [])}

    def src(link_id):
        oid, oslot = links[link_id]
        n = nodes.get(oid)
        while n and n["type"] == "Reroute":  # 顺着 Reroute 往上找真正的输出
            lk = n["inputs"][0].get("link")
            if lk is None:
                return None
            oid, oslot = links[lk]
            n = nodes.get(oid)
        return [str(oid), oslot]

    out = {}
    for n in wf.get("nodes", []):
        if n["type"] in SKIP_UI or n.get("mode") in (2, 4):
            continue
        inputs = {}
        for i in n.get("inputs", []):
            if i.get("link") is not None and i["link"] in links:
                s = src(i["link"])
                if s:
                    inputs[i["name"]] = s
        # widgets_values 是界面里真正生效的值；widgets_values_named 可能是旧脚本留下的过期副本，
        # 只在拿不到 object_info（ComfyUI 不在线）时退而求其次
        use_named = n.get("widgets_values_named") and not (base and n.get("widgets_values"))
        if use_named:
            for k, v in n["widgets_values_named"].items():
                if k != "control_after_generate":
                    inputs.setdefault(k, v)
        elif n.get("widgets_values"):
            if not base:
                raise RuntimeError("这个工作流是界面格式，需要 ComfyUI 在线才能转换（或在 ComfyUI 里用 Export (API) 导出）")
            info = object_info(base, n["type"])
            if not info:
                raise RuntimeError("ComfyUI 没有节点 %s，缺插件？" % n["type"])
            vals = list(n["widgets_values"]) if isinstance(n["widgets_values"], list) else []
            order = info.get("input_order") or {}
            names = list(order.get("required", [])) + list(order.get("optional", []))
            specs = dict(info["input"].get("required", {}), **info["input"].get("optional", {}))
            for name in names:
                spec = specs.get(name)
                if spec is None or not _is_widget(spec):
                    continue
                if not vals:
                    break
                v = vals.pop(0)
                inputs.setdefault(name, v)
                opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if opts.get("control_after_generate") and vals and vals[0] in ("fixed", "increment", "decrement", "randomize"):
                    vals.pop(0)  # 种子后面那个 randomize / fixed
        out[str(n["id"])] = {"class_type": n["type"], "inputs": inputs}
    return out


# ---------------------------------------------------------------- 能力探测
def _first(prompt, classes):
    for k, n in prompt.items():
        if n["class_type"] in classes:
            return k
    return None


def _text_node_upstream(prompt, link, avoid=None):
    """从采样器的 positive/negative 连线往上找第一个带文本输入的节点"""
    seen, todo = set(), [link]
    while todo:
        lk = todo.pop(0)
        if not isinstance(lk, list):
            continue
        nid = lk[0]
        if nid in seen or nid not in prompt:
            continue
        seen.add(nid)
        node = prompt[nid]
        if nid != avoid and any(isinstance(node["inputs"].get(k), str) for k in TEXT_KEYS):
            return nid
        if node["class_type"] == "ConditioningZeroOut":
            return None
        todo += [v for v in node["inputs"].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)]
    return None


def detect(prompt):
    """返回这个 API 工作流能做什么，以及要往哪些节点填什么"""
    cap = {"pos": None, "pos_key": None, "neg": None, "neg_key": None, "neg_mode": "none",
           "cfg": None, "refs": False, "ref_node": None, "size": None, "save": None, "seed": None,
           "sampler": None, "warnings": []}
    smp = _first(prompt, SAMPLERS) or _first(prompt, GUIDERS)
    cap["sampler"] = smp
    if smp:
        sin = prompt[smp]["inputs"]
        cap["cfg"] = sin.get("cfg", 1.0 if prompt[smp]["class_type"] == "BasicGuider" else None)
        cap["seed"] = (smp, "seed") if "seed" in sin else ((smp, "noise_seed") if "noise_seed" in sin else None)
        if not cap["seed"]:
            rn = _first(prompt, ("RandomNoise",))
            cap["seed"] = (rn, "noise_seed") if rn else None
        cap["pos"] = _text_node_upstream(prompt, sin.get("positive"))
        if cap["pos"]:
            pin = prompt[cap["pos"]]["inputs"]
            cap["pos_key"] = "prompt" if isinstance(pin.get("prompt"), str) else "text"
            if "negative_prompt" in pin:
                cap["neg"], cap["neg_key"], cap["neg_mode"] = cap["pos"], "negative_prompt", "inline"
        if cap["neg_mode"] == "none":
            nn = _text_node_upstream(prompt, sin.get("negative"), avoid=cap["pos"])
            if nn:
                cap["neg"] = nn
                cap["neg_key"] = "prompt" if isinstance(prompt[nn]["inputs"].get("prompt"), str) else "text"
                cap["neg_mode"] = "node"
    if not cap["pos"]:
        k = next((k for k, n in prompt.items() if any(isinstance(n["inputs"].get(t), str) for t in TEXT_KEYS)), None)
        if k:
            cap["pos"] = k
            cap["pos_key"] = "prompt" if isinstance(prompt[k]["inputs"].get("prompt"), str) else "text"
            cap["warnings"].append("没找到采样器连线，按第一个文本节点当正面词")
    if cap["pos"]:
        pnode = prompt[cap["pos"]]
        if pnode["class_type"] == "TextEncodeQwenImage21" or any(k.startswith("images.") for k in pnode["inputs"]):
            cap["refs"], cap["ref_node"] = True, cap["pos"]
    for k, n in prompt.items():
        if "width" in n["inputs"] and "height" in n["inputs"] and "Latent" in n["class_type"]:
            cap["size"] = k
            break
    cap["save"] = _first(prompt, ("SaveImage",))
    if not cap["save"]:
        cap["warnings"].append("工作流没有 SaveImage 节点")
    return cap


def neg_effective(cap):
    try:
        low = cap["cfg"] is not None and float(cap["cfg"]) <= 1.0
    except (TypeError, ValueError):
        low = False
    if cap["neg_mode"] == "none":
        return False, "工作流没有负面词输入"
    if low:
        return False, "采样器 cfg=%s，cfg≤1 时负面词基本不起作用" % cap["cfg"]
    return True, ""


def describe(cap):
    ok, why = neg_effective(cap)
    return {"negative": ok, "negative_why": why, "refs": cap["refs"], "max_refs": MAX_REFS if cap["refs"] else 0,
            "size": bool(cap["size"]), "seed": bool(cap["seed"]), "cfg": cap["cfg"], "warnings": cap["warnings"]}


# ---------------------------------------------------------------- 填参数
def build(template, positive, negative="", width=None, height=None, prefix="WB", seed=None, ref_images=()):
    """template: API 工作流；ref_images: 已上传到 ComfyUI 的文件名（如 wb/xxx.png）"""
    prompt = copy.deepcopy(template)
    cap = detect(prompt)
    if not cap["pos"]:
        raise RuntimeError("工作流里找不到文本编码节点")
    prompt[cap["pos"]]["inputs"][cap["pos_key"]] = positive
    if cap["neg"] and cap["neg_key"]:
        prompt[cap["neg"]]["inputs"][cap["neg_key"]] = negative or ""
    if cap["size"] and width and height:
        prompt[cap["size"]]["inputs"]["width"] = int(width)
        prompt[cap["size"]]["inputs"]["height"] = int(height)
    if cap["save"]:
        prompt[cap["save"]]["inputs"]["filename_prefix"] = prefix
    if cap["seed"] and seed is not None:
        nid, key = cap["seed"]
        prompt[nid]["inputs"][key] = int(seed)
    if cap["refs"]:
        rin = prompt[cap["ref_node"]]["inputs"]
        for k in [k for k in rin if k.startswith("images.")]:
            del rin[k]  # 模板里自带的参考图连线一律换成这次的
        if len(ref_images) > MAX_REFS:
            raise RuntimeError("参考图最多 %d 张" % MAX_REFS)
        nxt = max([int(k) for k in prompt if k.isdigit()] + [0]) + 1
        for i, name in enumerate(ref_images):
            nid = str(nxt + i)
            prompt[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
            rin["images.image_%d" % (i + 1)] = [nid, 0]
    elif ref_images:
        raise RuntimeError("当前工作流不支持参考图")
    # 删掉没人引用的 LoadImage（模板里原来接参考图的那些）
    used = {v[0] for n in prompt.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2}
    for k in [k for k, n in prompt.items() if n["class_type"] == "LoadImage" and k not in used]:
        del prompt[k]
    return prompt, cap


# ---------------------------------------------------------------- 与 ComfyUI 通信
def upload_image(base, local_path, subfolder="wb"):
    with open(local_path, "rb") as f:
        data = f.read()
    name = os.path.basename(local_path)
    ext = os.path.splitext(name)[1].lower()
    ctype = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "image/png")
    r = net.post_multipart(base + "/upload/image", {"overwrite": "true", "type": "input", "subfolder": subfolder},
                           {"image": (name, data, ctype)})
    return (r.get("subfolder") + "/" if r.get("subfolder") else "") + r["name"]


def submit(base, prompt, client_id="workbench", front=False):
    body = {"prompt": prompt, "client_id": client_id}
    if front:
        body["front"] = True   # 插到 ComfyUI 队列最前（正在跑的那张之后）
    r = net.post_json(base + "/prompt", body, timeout=30)
    if r.get("error"):
        raise RuntimeError(translate(str(r.get("error")) + " " + str(r.get("node_errors", "")))[0])
    pid = r.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 未返回 prompt_id: %s" % str(r)[:200])
    return pid


def history(base, pid):
    return net.get_json("%s/history/%s" % (base, pid), timeout=10).get(pid)


def queue_ids(base):
    q = net.get_json(base + "/queue", timeout=5)
    run = [it[1] for it in q.get("queue_running", []) if isinstance(it, list) and len(it) > 1]
    pend = [it[1] for it in q.get("queue_pending", []) if isinstance(it, list) and len(it) > 1]
    return run, pend


def cancel(base, pid):
    run, pend = queue_ids(base)
    if pid in run:
        net.post_json(base + "/interrupt", {"prompt_id": pid}, timeout=10)
    elif pid in pend:
        net.post_json(base + "/queue", {"delete": [pid]}, timeout=10)


def withdraw(base, pids):
    """从 ComfyUI 队列里删掉还没开跑的任务（正在跑的不受影响）"""
    net.post_json(base + "/queue", {"delete": list(pids)}, timeout=10)


def result(rec):
    """history 记录 -> (status, images, error_message)"""
    st = rec.get("status", {}) or {}
    imgs = []
    for v in (rec.get("outputs") or {}).values():
        for im in v.get("images", []) or []:
            if im.get("type", "output") == "output":
                imgs.append({"filename": im.get("filename"), "subfolder": im.get("subfolder", "")})
    msg = ""
    for m in st.get("messages", []) or []:
        if isinstance(m, list) and m and m[0] == "execution_error":
            d = m[1] or {}
            msg = "%s: %s" % (d.get("node_type", ""), d.get("exception_message", ""))
    status = st.get("status_str") or ("success" if imgs else "")
    return status, imgs, msg


# ---------------------------------------------------------------- 报错翻译
_RULES = [
    (r"out of memory|OOM|MPS backend out|CUDA out|not enough memory", "内存不足",
     "出图时内存不够。分镜模型如果也开着，会和出图抢内存；画幅越大越吃内存。", "stop_ollama"),
    (r"value_not_in_list|not in list", "模型或文件找不到", "工作流里引用的模型/文件在这台电脑上不存在，检查工作流模板。", None),
    (r"Invalid image file|cannot identify image|No such file", "参考图读取失败", "参考图上传后 ComfyUI 读不了，换一张 PNG/JPG 试试。", None),
    (r"required_input_missing|Required input is missing", "工作流缺输入", "模板里有节点少接了线，在 ComfyUI 里打开模板检查。", None),
    (r"interrupted|Interrupted", "已中断", "任务被中断（手动取消或 ComfyUI 重启）。", None),
]


def translate(msg):
    """-> (short, why, fix)"""
    for pat, short, why, fix in _RULES:
        if re.search(pat, msg or "", re.I):
            return short, why, fix
    return "生成失败", (msg or "ComfyUI 没给出原因")[:300], None
