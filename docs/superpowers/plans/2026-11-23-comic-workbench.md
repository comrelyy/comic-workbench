# comic-workbench 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal：** 本机网页工作台——小说章节 → 模型写分镜/角色/提示词 → ComfyUI 出图 → PDF，全程不碰节点。

**Architecture：** `wb/` 包里按职责拆模块（章节存储、模型客户端、文本生成、ComfyUI 客户端、图片/PDF、任务队列），`wb/server.py` 用标准库 `http.server` 暴露 JSON API，`web/index.html` 一个单页前端照草图布局。章节数据落 `~/Documents/comic/<slug>/`，工作台元数据在其中的 `workbench.json`。

**Tech Stack：** Python 3.12（项目自建 `.venv`），标准库 http.server/urllib/json/threading；Pillow；websocket-client；pytest。

**Spec：** `docs/superpowers/specs/2026-11-23-comic-workbench-design.html`

## Global Constraints

- 仓库根 `/Users/cairuir/cairr/python_workspace/comic-workbench`，独立 git 仓库、分支 `master`；`.venv/` 写进 `.gitignore`。
- 服务只监听 `127.0.0.1:8765`（端口我的决定）。所有出站 HTTP 用 `urllib.request.build_opener(urllib.request.ProxyHandler({}))`，不经系统代理。
- ComfyUI 地址 `http://127.0.0.1:8188`，ws `ws://127.0.0.1:8188/ws?clientId=<uuid>`。
- 漫画根 `COMIC_ROOT = ~/Documents/comic`，可由环境变量 `COMIC_ROOT` 覆盖（测试用 tmp）。设置文件 `~/.config/comic-workbench/settings.json`，可由 `WB_SETTINGS` 覆盖。
- **模型返回的提示词原样**作为 TextEncodeQwenImage21 的 `prompt`；工作台不添加、不删、不替换任何字。负向提示词默认 `""`，仅用户在本页设置填写才传。
- "风格"只作为参数进给模型的消息，工作台不把风格词拼进出图提示词。
- 任何已存在的产物（`storyboard.md`、`characters/characters.md`、`prompts/*.md`、`NN-page-*.png`、`<slug>.pdf`）被替换前先复制为 `<stem>-backup-YYYYMMDD-HHMMSS<ext>`；从不删除文件。
- 新章节 slug 必须匹配 `^[a-z0-9]+(-[a-z0-9]+)*$`，目录已存在则拒绝（不覆盖）；首个章节用 `fever-night-piggyback-wb`。
- 出图默认：832×1472、steps 40、cfg 5.0、sampler `er_sde`、scheduler `simple`、denoise 1.0、种子固定 20261121；`lora8` 档：steps 8、cfg 1.0、sampler `euler`，加 LoraLoaderModelOnly `p_q_image_2.1_8_steps_v0.1_comfyui_bf16.safetensors` 强度 1.0。
- 模型文件名：unet `qwen-image-2.1-step90000-Q8_0.gguf`、clip `qwen3vl_8b_int8_convrot.safetensors`(type `qwen_image`)、vae `qwen_image_2.1_vae_bf16.safetensors`；QwenImage21Cache device `auto` dtype `default`；TextEncodeQwenImage21 `resolution` 1024。
- 开发与测试只用普通（非色情）文本样例。

## Review Focus

1. 模型返回的分镜不是合法 JSON（或包在 ```json 围栏里）——围栏内取出解析；仍失败则返回错误且 `workbench.json` 不变。→ Task 3 `test_parse_storyboard_fenced` / `test_storyboard_invalid_keeps_state`
2. 点出图时 ComfyUI 没开——API 返回 503 `{"error":"comfyui_down"}`，不产生任务、不改文件。→ Task 7 `test_render_when_comfy_down`
3. 已有当前版的页再出图/切换当前版——旧 `NN-page-xxx.png` 先备份，再替换。→ Task 5 `test_set_current_backs_up_previous`
4. 某页没有出场角色或角色没参考图——节点图不带 `images.image_1`/`vae` 输入，照常提交。→ Task 4 `test_graph_without_reference`
5. 本机模型配置了 `unload:"ollama"`——出图任务入队前先卸载文字模型；云端配置不调用卸载。→ Task 6 `test_unload_before_render_only_for_ollama`

---

### Task 1: 仓库骨架与章节存储

**Files:**
- Create: `.gitignore`、`requirements.txt`（`Pillow`、`websocket-client`、`pytest`）、`wb/__init__.py`、`wb/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Produces:
  - `comic_root() -> pathlib.Path`
  - `create_chapter(slug: str, title: str, text: str) -> dict`（建目录、写 `source.txt`、写初始 `workbench.json` = `{"slug","title","characters":[],"pages":[],"defaults":{...Global Constraints 出图默认, "style":"", "negative":""}}`，返回该 dict；slug 不合法 `ValueError("bad_slug")`，已存在 `FileExistsError`）
  - `load_chapter(slug) -> dict`、`save_chapter(state: dict) -> None`（写 `workbench.json`，原文件先备份）
  - `backup(path: Path) -> Path|None`（不存在返回 None）
  - `list_chapters() -> list[dict]`（`{"slug","title","editable":bool}`；无 `workbench.json` 的旧目录 `editable=False`，`title` 用目录名）
  - `legacy_files(slug) -> dict`（旧目录：`{"images":[相对路径...], "pdfs":[...]}`，忽略 `-backup-` 文件）
  - `list_library() -> list[dict]`：`COMIC_ROOT/character-library/<name>/` 下有 `reference.png` 的 → `{"name","description":character.md 全文,"image":"character-library/<name>/reference.png"}`

- [ ] **Step 0:** `git init -b master`；`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`（若慢加 `-i https://mirrors.cloud.tencent.com/pypi/simple`）
- [ ] **Step 1:** 写测试（`monkeypatch.setenv("COMIC_ROOT", tmp_path)`）：
  - `test_create_and_load`：`create_chapter("fever-night-piggyback-wb","高烧夜","正文")` 后 `source.txt` 内容 == "正文"，`load_chapter` 的 `defaults["width"]==832 and ["steps"]==40 and ["seed"]==20261121 and ["negative"]==""`
  - `test_bad_slug`：`"高烧夜"`、`"A-b"`、`"a--b"` 均 `ValueError`
  - `test_existing_dir_rejected`：先 `mkdir`，再 create → `FileExistsError`，目录内无新文件
  - `test_save_backs_up`：save 两次后存在一个 `workbench-backup-*.json`
  - `test_list_legacy`：手建 `old/01-page-a.png`、`old/01-page-a-backup-20261120-163827.png`、`old/old.pdf` → `list_chapters` 中 `old` 的 `editable is False`，`legacy_files("old")=={"images":["01-page-a.png"],"pdfs":["old.pdf"]}`
  - `test_list_library`：手建 `character-library/x/reference.png`+`character.md` → 一项 name x；无 reference.png 的目录不列
- [ ] **Step 2:** `.venv/bin/pytest tests/test_store.py -v` → FAIL（ImportError）
- [ ] **Step 3:** 实现 `wb/store.py`；备份时间戳 `datetime.now().strftime("%Y%m%d-%H%M%S")`，同秒重名追加 `-2`。
- [ ] **Step 4:** 再跑 → 6 passed
- [ ] **Step 5:** `git add -A && git commit -m "feat: chapter store with backups"`

### Task 2: 设置与模型客户端

**Files:**
- Create: `wb/settings.py`、`wb/llm.py`
- Test: `tests/test_llm.py`

**Interfaces:**
- Produces:
  - `load_settings() -> dict` / `save_settings(s: dict)`；默认 `{"profiles":[{"name":"本机 Ollama","base_url":"http://127.0.0.1:11434/v1","model":"","api_key":"","unload":"ollama"}],"active":"本机 Ollama","templates":{"storyboard":DEFAULT_STORYBOARD,"page_prompt":DEFAULT_PAGE_PROMPT,"character_prompt":DEFAULT_CHARACTER_PROMPT}}`；模板默认文本在 Task 3 定义，这里从 `wb.gen` 导入
  - `active_profile(s) -> dict`
  - `chat(profile: dict, system: str, user: str, timeout=600) -> str`：POST `{base_url}/chat/completions`，body `{"model","messages":[system,user],"stream":false}`，`api_key` 非空时带 `Authorization: Bearer`；返回 `choices[0].message.content` 原样；非 2xx 抛 `LLMError(f"{code}: {body[:500]}")`
  - `unload(profile: dict) -> None`：仅 `unload=="ollama"` 时 POST `{base_url 去掉末尾 /v1}/api/generate` body `{"model":model,"keep_alive":0}`；其他值什么都不做

- [ ] **Step 1:** 测试用 `http.server` 线程起假服务记录请求：
  - `test_chat_returns_content_verbatim`：假服务返回 content `"  原样\n文本  "` → `chat(...)` 完全相等（不 strip）
  - `test_chat_sends_auth_only_when_key`：有 key 时请求头含 `Bearer k`，无 key 时无 Authorization
  - `test_chat_error`：假服务回 500 "boom" → `LLMError` 且信息含 `"500"`、`"boom"`
  - `test_unload_ollama` / `test_unload_none`：前者假服务收到 `/api/generate` 且 `keep_alive==0`；后者（`unload:""`）收到 0 个请求
  - `test_settings_roundtrip`：`WB_SETTINGS` 指 tmp，save 后 load 相等，缺文件时返回默认
- [ ] **Step 2:** 跑 → FAIL
- [ ] **Step 3:** 实现（urllib + 无代理 opener）
- [ ] **Step 4:** 跑 → 6 passed
- [ ] **Step 5:** commit `feat: model profiles and OpenAI-compatible client`

### Task 3: 分镜、角色、提示词生成

**Files:**
- Create: `wb/gen.py`
- Test: `tests/test_gen.py`

**Interfaces:**
- Consumes: `store.load_chapter/save_chapter`、`llm.chat`、`settings`
- Produces:
  - 常量 `DEFAULT_STORYBOARD`、`DEFAULT_PAGE_PROMPT`、`DEFAULT_CHARACTER_PROMPT`（见下）
  - `parse_storyboard(text: str) -> dict`：取第一个 ```json…``` 围栏（无围栏用全文）`json.loads`；校验 `{"characters":[{"name":str,"description":str}], "pages":[{"name":str,"characters":[str],"panels":[{"text":str,"source":str}]}]}`，不符抛 `ValueError`
  - `generate_storyboard(slug, profile, templates) -> dict`：用户消息 = `source.txt` 全文 + `\n\n风格：{defaults.style}`；解析成功才写入：`characters` 每项加 `id`（`c1`,`c2`…）、`ref_image: None`、`uploads: []`；`pages` 每项加 `no`（从 1）、`name` 转 ascii slug（不合法则 `p{no}`）、`characters` 转 id 列表、`prompt:""`、`settings: {}`（空=用 defaults）、`versions: []`；同时写 `storyboard.md`（人读版，先备份）。失败抛错且不写任何文件。
  - `generate_page_prompt(slug, no, profile, templates) -> str`：用户消息含该页各格 text+source、出场角色 description、风格；结果原样存 `pages[i].prompt` 并写 `prompts/NN-page-<name>.md`（先备份）
  - `generate_character_prompt(slug, cid, profile, templates) -> str`：存 `characters[i].sheet_prompt` 原样
- 默认模板（中文，忠实原文、不设尺度；输出要求）：
  - storyboard：要求把原文按情节拆成若干页、每页 6 格，人物衣着动作细节忠实原文，每格 `source` 摘录对应原文原句，只输出上面 schema 的 JSON
  - page_prompt：要求为一张 9:16 竖版六格韩漫页写英文出图提示词，逐格描述，衣着动作与原文一致，人物脸型发型以参考图为准，只输出提示词本身
  - character_prompt：要求为角色设定图（正面、3/4、面部特写，浅色背景，标注姓名）写英文提示词，只输出提示词本身

- [ ] **Step 1:** 测试（monkeypatch `wb.llm.chat`）：
  - `test_parse_storyboard_fenced`：```` "说明\n```json\n{...合法}\n```" ```` → 解析成功
  - `test_storyboard_invalid_keeps_state`：chat 返回 `"不是json"` → 抛 `ValueError`，`workbench.json` 与 `storyboard.md` 的 mtime/内容不变
  - `test_generate_storyboard_ids`：两角色两页 → `characters[*].id==["c1","c2"]`，`pages[0]["no"]==1`，页 characters 为 id
  - `test_style_goes_to_model_not_prompt`：defaults.style="水彩" → chat 收到的 user 含 "水彩"；`generate_page_prompt` 返回值 == chat 原值（chat 返回 `"PROMPT X"` 不含水彩时结果仍为 `"PROMPT X"`）
  - `test_page_prompt_backup`：生成两次 → `prompts/` 下有一个 `-backup-` 文件
- [ ] **Step 2:** 跑 → FAIL
- [ ] **Step 3:** 实现
- [ ] **Step 4:** 跑 → 5 passed
- [ ] **Step 5:** commit `feat: storyboard, character and page prompt generation`

### Task 4: ComfyUI 客户端

**Files:**
- Create: `wb/comfy.py`
- Test: `tests/test_comfy.py`

**Interfaces:**
- Produces:
  - `build_graph(prompt: str, negative: str, width: int, height: int, count: int, seed: int, mode: str, ref_name: str|None, prefix: str) -> dict`：节点 id 沿用旧图（451/480/453/454/452/456/458/457/485/470/486）；`mode=="full"` 为 451→480，`"lora8"` 为 451→486→480；`ref_name` 非空才有 470 LoadImage 与 452 的 `images.image_1:["470",0]`、`vae:["454",0]`；456 `batch_size=count`
  - `is_up() -> bool`（GET `/system_stats`，2s 超时）
  - `start() -> None`：`subprocess.Popen([~/ComfyUI-venv/bin/python, ~/ComfyUI/main.py], cwd=~/ComfyUI, start_new_session=True, stdout/stderr→~/ComfyUI/user/comic-workbench-comfy.log)`
  - `upload_image(path: Path) -> str`：POST `/upload/image` multipart 字段 `image`、`overwrite=true` → 返回 `name`
  - `submit(graph: dict, client_id: str) -> str`：POST `/prompt` `{"prompt":graph,"client_id":client_id}` → `prompt_id`；400 抛 `ComfyError(body)`
  - `outputs(prompt_id) -> list[dict]`：GET `/history/{id}` → 节点 485 的 `images` 列表
  - `download(img: dict, dest: Path)`：GET `/view?filename=&subfolder=&type=`
  - `parse_ws(msg: dict) -> tuple[str, str, int, int]|None`：`type=="progress"` → `("progress", prompt_id, value, max)`；`type=="executing"` 且 `data.node is None` → `("done", prompt_id, 0, 0)`；`execution_error` → `("error", prompt_id, 0, 0)`；其余 None

- [ ] **Step 1:** 测试：
  - `test_graph_full_defaults`：`build_graph("P","",832,1472,1,20261121,"full","ref.png","x")` → `g["458"]["inputs"]` 的 steps 40/cfg 5.0/sampler `er_sde`；`g["452"]["inputs"]["prompt"]=="P"`；`g["480"]["inputs"]["model"]==["451",0]`；`"486" not in g`
  - `test_graph_lora8`：steps 8、cfg 1.0、`euler`、`g["480"]["inputs"]["model"]==["486",0]`
  - `test_graph_without_reference`：ref None → `"470" not in g` 且 452 无 `images.image_1`、无 `vae`
  - `test_prompt_verbatim`：prompt 含换行/引号/中文 → 原样相等
  - `test_parse_ws`：三种消息与无关消息
  - `test_submit_error`：假服务 400 `{"node_errors":...}` → `ComfyError` 信息含 `node_errors`
- [ ] **Step 2:** 跑 → FAIL
- [ ] **Step 3:** 实现（multipart 用标准库手拼 boundary）
- [ ] **Step 4:** 跑 → 6 passed
- [ ] **Step 5:** **真机校验一次**（不跑生成）：ComfyUI 空闲时 `submit(build_graph("a mug","",832,1472,1,1,"full",None,"wbcheck"),cid)`，立刻 POST `/queue {"delete":[id]}` 或 `/interrupt`；返回 prompt_id 即节点名参数被接受。commit `feat: ComfyUI client`

### Task 5: 拼参考图、版本、PDF

**Files:**
- Create: `wb/images.py`
- Test: `tests/test_images.py`

**Interfaces:**
- Produces:
  - `compose_refs(paths: list[Path], dest: Path, height=1024) -> Path`：各图等比缩到同高横向拼接（单张时直接等比缩）
  - `page_stem(page: dict) -> str` = `f"{no:02d}-page-{name}"`
  - `add_versions(state, no, files: list[Path], seed: int) -> None`：每个文件移到章节目录 `NN-page-name-v<YYYYMMDD-HHMMSS>-<k>.png`，追加 `{"file","seed","created"}`；页尚无当前版时把第一张设为当前
  - `set_current(state, slug, no, file: str) -> None`：已有 `NN-page-name.png` 先 `store.backup`，再复制所选文件为它；`page["current"]=file`
  - `build_pdf(state, slug) -> Path`：按 `no` 收各页 `NN-page-name.png`（没有当前版的页跳过并在返回前抛 `ValueError("pages_without_current: [...]")`），旧 `<slug>.pdf` 先备份，Pillow `save(save_all=True, append_images=...)`

- [ ] **Step 1:** 测试（Pillow 生成纯色小图）：
  - `test_compose_two`：100×200 与 50×50 → 结果高 1024，宽 512+1024
  - `test_set_current_backs_up_previous`：两次 set_current 不同文件 → 当前文件像素 == 第二张，存在一个 `NN-page-name-backup-*.png`
  - `test_first_version_becomes_current`
  - `test_pdf_order_and_backup`：两页 → PDF 页数 2；第二次 build 产生 `<slug>-backup-*.pdf`
  - `test_pdf_missing_current`：一页无当前版 → `ValueError` 且不写 PDF
- [ ] **Step 2–4:** 跑 FAIL → 实现 → 5 passed
- [ ] **Step 5:** commit `feat: reference compose, page versions and pdf`

### Task 6: 出图任务队列

**Files:**
- Create: `wb/jobs.py`
- Test: `tests/test_jobs.py`

**Interfaces:**
- Consumes: `comfy.*`、`images.compose_refs/add_versions`、`llm.unload`、`store`
- Produces:
  - `class Jobs`：`__init__(comfy=wb.comfy)`（可注入假实现）；`enqueue(slug: str, kind: "page"|"character", key: int|str) -> dict`；`list() -> list[dict]`（`{"id","slug","kind","key","status":"queued|running|done|error","step":int,"max":int,"error":str}`）；`on_ws(msg: dict)`（用 `comfy.parse_ws` 更新进度；done 时 `outputs`+`download` 到临时目录后 `add_versions`/角色则存 `characters/<cid>-<ts>.png` 并设 `ref_image`（无 ref 时）、保存章节）
  - `enqueue` 流程：读页设置（`settings` 覆盖 `defaults`）→ 出场角色有 `ref_image` 的收集，>1 张 `compose_refs` 到 `characters/ref-page-NN.png` → `upload_image` → `build_graph(prefix=f"wb_{slug}_{stem}")` → `submit`；入队前调用 `llm.unload(active_profile)` 一次（同一批连续入队只调一次也可，测试只要求出图前已调用）
  - 后台线程：`websocket.WebSocketApp(ws_url, on_message=...)` 断线 5s 重连；`Jobs.start_ws()`
  - 角色图：prompt = `sheet_prompt`，832×1472 不适用，用 1472×1088（4:3 横版设定图、32 的倍数，我的决定），无 ref

- [ ] **Step 1:** 测试用假 comfy 对象：
  - `test_enqueue_page_uses_prompt_verbatim_and_refs`：两角色均有 ref → 调用了 compose 且 `build_graph` 收到的 prompt == `page["prompt"]`、negative == `""`
  - `test_progress_and_done`：依次喂 progress(3/40)、executing(None) → 状态 running step 3 → done，页 versions 长度 1、当前版文件存在
  - `test_error_status`：`execution_error` → status error，章节文件不变
  - `test_unload_before_render_only_for_ollama`：ollama 配置 → unload 在 submit 前被调用；`unload:""` → 未请求
- [ ] **Step 2–4:** FAIL → 实现 → 4 passed
- [ ] **Step 5:** commit `feat: render job queue with progress`

### Task 7: HTTP API

**Files:**
- Create: `wb/server.py`、`run.sh`（`exec .venv/bin/python -m wb.server`）
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: 以上全部
- Produces（JSON；错误一律 `{"error": code, "detail": str}`）：
  - `GET /` → `web/index.html`；`GET /file/<slug>/<relpath>` → 章节目录内文件（拒绝 `..`，403）
  - `GET /api/chapters`；`POST /api/chapters {slug,title,text}`（400 bad_slug / 409 exists）；`GET /api/chapters/<slug>`（旧目录返回 `{"editable":false, ...legacy_files}`）；`PUT /api/chapters/<slug>`（整份 state，覆盖 characters/pages/defaults，写前备份）
  - `POST /api/chapters/<slug>/storyboard`；`POST …/pages/<no>/prompt`；`POST …/characters/<cid>/prompt`（模型错误 502 `llm_error`，解析错误 422 `bad_storyboard`）
  - `GET /api/library`；`POST …/characters/<cid>/library {name}` → 复制 `reference.png` 为 `characters/<cid>-lib-<ts>.png` 设 `ref_image`（不存在 404 `no_such_character`）
  - `POST …/characters/<cid>/upload`（body 为图片原始字节，`Content-Type: image/*`）→ 存 `characters/<cid>-upload-<ts>.<ext>` 并设为 `ref_image`
  - `POST …/pages/<no>/render`、`POST …/characters/<cid>/render`（ComfyUI 未开 503 `comfyui_down`，不入队）；`POST …/pages/<no>/current {file}`；`POST …/pdf`（422 `pages_without_current`）
  - `GET /api/jobs`；`GET/PUT /api/settings`；`GET /api/comfy/status` → `{"up":bool}`；`POST /api/comfy/start`
  - `main()`：`ThreadingHTTPServer(("127.0.0.1", 8765))`，启动 `Jobs.start_ws()`，打印 URL

- [ ] **Step 1:** 测试（server 跑在线程、随机端口、COMIC_ROOT/WB_SETTINGS 指 tmp，comfy/llm monkeypatch）：
  - `test_create_and_get_chapter`、`test_create_bad_slug_400`、`test_create_exists_409`
  - `test_render_when_comfy_down`：`is_up` False → 503 `comfyui_down`，`/api/jobs` 为空
  - `test_file_path_traversal_403`
  - `test_upload_sets_ref`、`test_library_sets_ref`
  - `test_legacy_chapter_readonly`
- [ ] **Step 2–4:** FAIL → 实现 → 8 passed
- [ ] **Step 5:** commit `feat: http api`

### Task 8: 网页

**Files:**
- Create: `web/index.html`（单文件，内联 CSS/JS，无构建）

**Interfaces:**
- Consumes: Task 7 API

照草图 `~/ComfyUI/.superpowers/brainstorm/88693-1795400158/content/workbench.html`：顶部五步 + 右上模型切换（下拉 profiles，设置弹层可编辑 profiles 与三个模板）；首页章节列表（旧章节标"只读"，点开只看图与 PDF）+ 新建（slug、标题、粘贴正文或选 .txt/.md 读入）；② 角色：描述可编辑、生成设定图提示词、出设定图、上传图、从角色库选、选当前参考；③ 左页列表/角色缩略/本页设置（尺寸预设 竖832×1472/方1024/横1472×832、张数、风格、档位 full/lora8 + "此档不吃负向提示词"提示、步数、种子固定/随机、负向提示词默认空），中间原文 source 与格子 text 并排可编辑、"重写本页""看完整提示词（可编辑）""出这一页"；④ 版本缩略（点选设当前）+ 每 2s 轮询 `/api/jobs` 显示 step/max；⑤ 合成 PDF 并给链接；ComfyUI 未开时顶部横条 + "启动 ComfyUI"按钮。编辑后"保存"走 PUT。

- [ ] **Step 1:** `.venv/bin/python -m wb.server` 起服务（COMIC_ROOT 指 scratch），Playwright（用 `/Users/cairuir/.npm/_npx/705bc6b22212b352/node_modules/playwright/index.mjs`，别 npm i）打开 `http://127.0.0.1:8765/`：新建章节 `wb-smoke`（正文用一段普通文本：两人雨天在车站等车），pageerror 为 0；1200px 与 390px 无横向溢出
- [ ] **Step 2:** commit `feat: web ui`

### Task 9: 端到端验证（普通文本）

- [ ] **Step 1:** 配一个可用的 OpenAI 兼容接口（用户已有任意一个即可，未备好则用假服务回放固定 JSON，标明是假模型）走：新建 `wb-smoke` → 分镜 → 角色提示词 → 出角色图（lora8 档）→ 页提示词 → 出 1 页（lora8 档，约 5 分钟）→ 进度从 0 走到 8 → 设当前 → 合成 PDF。期望：`~/Documents/comic/wb-smoke/` 下有 `workbench.json`、`storyboard.md`、`prompts/01-page-*.md`、`01-page-*.png`、`wb-smoke.pdf`，全程未打开 ComfyUI 界面
- [ ] **Step 2:** 对比 `prompts/01-page-*.md` 与 ComfyUI `/history/<id>` 里 452 的 `prompt` 逐字相等（验证"不改写"）
- [ ] **Step 3:** 删除 `wb-smoke` 前问用户；`.venv/bin/pytest -q` 全绿；commit `docs: smoke verified`
- [ ] **Step 4:** 交给用户：用自己的模型建 `fever-night-piggyback-wb` 做验收（需求闭合标准第二项）
