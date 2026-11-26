# AI 工作台 v2

漫画出图工作台：分镜 → 角色出图（支持多人同框）→ 选图 → GitHub 同步。Mac 和 Windows 用同一套代码，两台电脑之间的差别只在各自的「本机设置」里。

- 代码位置：`comic-workbench/v2/`（仓库根目录的 `wb/`、`web/` 是另一套旧工作台，互不影响）
- 浏览器打开：http://127.0.0.1:8899 （只在本机监听，局域网里的其他设备访问不到）

---

## 一、先知道这几件事

- **出图默认不带参考图，按身份段的文字画。** 实测发现：
  - 整张图当参考，会照搬那张图的衣服、姿势和背景。
  - 只截头部当参考，又会把发型带偏（短发变长发）。
  - 不带参考图时，文字写明的特征最可靠，但每张图的脸会有差异。

  角色库里可以把某个角色改成「带脸部截图」。出图时，每个角色也能临时换一种参考方式。
- **标准脸和种子。**
  - 每个角色可以设一张「标准脸」，也就是认定的长相。以后做换脸，就用它当换脸源。
  - 「选用」一张图后，下次出同一个角色时，预览区会提示「用这个种子」。同一个种子配上相近的构图，脸更容易接近，但不保证一样。
- **出图档位**：
  - full：慢，质量高，负面词生效。
  - lora8：8 步快档。
  - turbo：清晰，8 步，Mac 上的默认档（实测去审核场景也能出）。

  篇章可以设默认档位，每一话可以单独覆盖，出图时还能临时换。
- **孩子同框红线**：诗诗在画面里时，所有人只能穿日常服装。工作台会直接拦截，不能提交。

---

## 二、Mac 上安装和配置

### 1. 准备

| 需要 | 这台 Mac 的现状 | 没有的话 |
|---|---|---|
| Python 3.10 以上 | ✓ 3.12（`/Library/Frameworks/Python.framework/Versions/3.12/bin/python3`） | 去 python.org 下载安装 |
| Pillow（拼形象卡、截脸用） | ✓ 已装 | `python3 -m pip install pillow` |
| git | ✓ | 终端里运行 `xcode-select --install` |
| ComfyUI | ✓ `~/ComfyUI`，端口 8188 | — |
| Ollama（分镜模型） | ✓ Ollama.app 已装，模型还没下载 | 去 ollama.com 下载 |

### 2. 启动

双击 `v2/启动工作台.command`，会自动打开浏览器。也可以在终端里运行：

```bash
cd ~/cairr/python_workspace/comic-workbench/v2
python3 server.py
```

第一次双击时，macOS 可能提示「无法验证开发者」。在文件上点右键，选「打开」，再点「打开」即可，以后不会再问。

### 3. 首次使用向导（第一次打开会自动弹出）

1. **本机设置**：机器名保持 `mac`。之后的出图记录都写在 `jobs/mac.json`，任务编号以 `mac-` 开头。**这个名字定下后不要再改。**
2. **GitHub 仓库**：选「这是第一台电脑」。
   - 工作台已经在 comic-workbench 仓库里，所以不会再新建一个仓库。
   - 远程地址填 `https://github.com/comrelyy/comic-workbench.git`。
3. **导入现有文件**：工作台会把 `~/Documents/comic/` 里的原文、设定、分镜按作品归好位，同时导入角色库。
   - 只复制，原文件不动。
   - 许蓉的标准脸会在这一步自动挂上。
4. 完成。

### 4. 本机设置（右上角「⚙ 本机设置」）

Mac 的默认值已经按实测填好，一般不用改。需要核对的有：

- **ComfyUI**
  - 服务地址：`http://127.0.0.1:8188`
  - 启动命令：`/Library/Frameworks/Python.framework/Versions/3.12/bin/python3 main.py --listen 127.0.0.1 --port 8188`
  - 工作目录：`~/ComfyUI`
  - 输出目录：`~/ComfyUI/output`
  - 档位表：full / lora8 / turbo 三档，分别对应 `workflows/mac/` 下的三个模板，默认用 turbo。点「检测」可以确认每个模板支持哪些功能（参考图、负面词、种子）。
- **分镜模型（Ollama）**
  - 模型名：`huihui_ai/qwen3-vl-abliterated:8b-instruct-q8_0`（去限制版，约 10 GB，本机已下载）。
  - 启动方式：打开 Ollama.app。停止方式：先卸载模型，再退出 App。
- **GitHub 同步**：分支留空，表示用当前分支（现在是 `v2-workbench`）。

点「保存」后，设置写进 `v2/config.local.json`。这个文件不进仓库，所以两台电脑可以各写各的。

### 5. 启停服务

顶栏有 ComfyUI 和分镜模型两组按钮，可以各自启动、停止，也可以同时开着。32 GB 内存同时开两个会比较紧，顶栏的内存数字变黄或变红时，就先停掉暂时不用的那个。

如果 ComfyUI 是你自己在终端里启动的，工作台会显示「外部运行中」，并且不会去停它。

---

## 三、Windows 上安装和配置

### 1. 准备

| 需要 | 怎么装 |
|---|---|
| Python 3.10 以上 | 去 python.org 下载。安装时**勾选「Add python.exe to PATH」**。 |
| Pillow | 在命令提示符里运行 `python -m pip install pillow` |
| Git for Windows | 去 git-scm.com 下载。第一次 push 或 pull 时，会弹出 GitHub 登录窗口。 |
| ComfyUI 便携版 | 已有：`D:\AI\ComfyUI\ComfyUI_windows_portable\` |
| Ollama for Windows | 去 ollama.com 下载 |

### 2. 先在 Mac 上推一次

在 Mac 的工作台里点右上角「同步」，把代码和数据推到 GitHub。

### 3. 把仓库拉到 Windows

```bat
cd /d D:\AI
git clone https://github.com/comrelyy/comic-workbench.git
cd comic-workbench
git checkout v2-workbench
```

（`v2-workbench` 合入 master 以后，就不需要 `git checkout` 这一行了。）

### 4. 启动

双击 `D:\AI\comic-workbench\v2\启动工作台.bat`。也可以在命令提示符里运行：

```bat
cd /d D:\AI\comic-workbench\v2
python server.py
```

### 5. 首次使用向导

1. **本机设置**：机器名保持 `win`。之后的出图记录写在 `jobs/win.json`，任务编号以 `win-` 开头，和 Mac 的记录不会冲突。
2. **GitHub 仓库**：选「另一台电脑已经建好了：从 GitHub 拉取」，远程地址填同一个。
3. **导入现有文件**：**取消勾选**，直接下一步。角色库、分镜这些数据已经随仓库拉下来了。
4. 完成。

### 6. 本机设置（Windows 需要逐项核对）

- **ComfyUI**
  - 服务地址：`http://127.0.0.1:8188`
  - 启动命令：`python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build`
  - 工作目录：`D:\AI\ComfyUI\ComfyUI_windows_portable`
  - 输出目录：`D:\AI\ComfyUI\ComfyUI_windows_portable\ComfyUI\output`
  - 填好后点「测试启动命令」。如果 8188 端口已经有 ComfyUI 在跑，就不会再启动一个。
- **工作流模板（Windows 必须做）**：Windows 上还没有模板。
  1. 在 ComfyUI 里打开平时用的工作流，保存它。工作流默认存在 `ComfyUI\user\default\workflows\` 下。
  2. 在本机设置里，把这个 `.json` 文件的完整路径填进「从 ComfyUI 导入工作流」，然后点导入。导入需要 ComfyUI 在线。导入后的模板放在 `workflows/win/`。
  3. 在档位表里，把 turbo 那一行的模板改成刚导入的文件，比如 `workflows/win/<文件名>.json`，再点「检测」：
     - **参考图 ✗**：只能按文字出图。这和现在的默认做法一样，不影响使用。
     - **负面词 ✗**：工作台会在提示词末尾自动补一句正面写法的负面句。
  4. Windows 上如果也有 full、lora8 的工作流，就照同样的步骤加进档位表。
- **分镜模型（Ollama）**
  - 启动方式：`ollama serve`。
  - 模型名：先在命令提示符里运行 `ollama list` 看实际名字，再照抄进来。示例配置里写的 `qwen3-8b` 是旧工作台的写法，不一定对；Ollama 官方的名字是 `qwen3:8b`。
- **GitHub 同步**：分支留空（用当前分支 `v2-workbench`）。
- **文件库目录**：「浏览本机目录」能看到的地方，按你的实际情况填，比如 `D:\AI`、`D:\game\comic`。

### 7. 旧工作台的任务记录（可选，只做一次）

本机设置页里有「旧版任务记录」卡片，只在 Windows 上显示。

1. 填旧工作台 `jobs.json` 的路径，点「导入」。
2. 记录会并进 `jobs/win.json`，任务编号变成 `win-job0001` 这种形式。
3. 旧版里没跑完的任务会标为「已丢失」。重复导入时，已有的记录会自动跳过。

Mac 上那份 `jobs.json` 是从 Windows 拷来的，按约定不迁移。

---

## 四、日常使用

1. **写分镜**：先启动分镜模型。在「分镜」页贴原文，或者从文件库里选文件，工作台会按称呼自动识别每一镜的出场角色。
2. **设本话服装**：每一话设一次每个角色穿哪套。单个镜头可以在「编辑」里单独换。
3. **出图**：先启动 ComfyUI。每一镜点「出图」，每次 2 张。也可以点「未完成的镜头全部出图」。
4. **挑图**：点候选图进入对比视图。快捷键：← → 切换，1 选用，X 淘汰，E 基于这张改。
5. **定标准脸**：挑到满意的图，在图片详情里点「设为标准脸」。
6. **同步**：点右上角「同步」。换到另一台电脑前，先在这台同步一次。

### 同步注意

- 只有选用图、形象卡、角色参考图、分镜和任务记录会进仓库。草图只留在本机的 ComfyUI 输出目录里。
- 每台电脑只写自己的 `jobs/<机器名>.json`，所以任务记录不会冲突。
- 但如果两台电脑**同时改了同一个角色或同一话的分镜**，同步时会冲突。工作台会撤回这次拉取并提示你。所以换电脑前先同步，这样最省事。
- 同步会提交并推送整个 comic-workbench 仓库的当前分支。如果仓库根目录的旧工作台有没提交的改动，工作台会先把它们临时收起，同步完再放回去，但不会替你提交。

---

## 五、常见问题

| 现象 | 处理 |
|---|---|
| 双击 `.command` 没反应，或提示无法打开 | 右键 →「打开」；或者在终端里运行 `python3 server.py` |
| 页面打不开 | 看启动窗口里有没有报错。8899 端口被占用的话，在 `config.local.json` 里改 `port` |
| 出图报「内存不足」 | 停掉分镜模型后重试（报错旁边有一键按钮） |
| 任务一直「排队中」 | ComfyUI 没启动，或者队列被暂停了（看「任务」页的「继续队列」按钮） |
| 同步提示冲突 | 按提示在终端里进入仓库目录，处理完冲突再点同步 |
| 档位显示「模板缺失」 | 这台电脑还没有这个档位的工作流，按上面第三部分第 6 步导入 |

---

## 目录

| 路径 | 内容 | 进仓库 |
|---|---|---|
| `wb/` | 后端（`app.py` 接口、`comfy.py` 工作流适配、`jobs.py` 队列、`library.py` 角色库…） | ✓ |
| `static/` | 前端页面 | ✓ |
| `library/` | 作品、角色、形象卡、分镜、选用图、文件库 | ✓ |
| `jobs/<机器名>.json` | 每台电脑自己的出图记录 | ✓ |
| `workflows/<机器名>/` | API 格式的 ComfyUI 工作流模板 | ✓ |
| `templates/` | 分镜提示词模板、形象卡版式、画风预设 | ✓ |
| `config.example.json` | Mac / Windows 两份默认设置 | ✓ |
| `config.local.json` | 本机设置，在「⚙ 本机设置」里改 | ✗ |
| `local/` | 日志、上传的临时文件 | ✗ |
| `legacy/`、`prototype/` | 旧版代码、界面原型（参考用） | ✗ |

## 测试

```bash
python3 tests/run_tests.py
```

测试会把工作台复制到临时目录，用一个假的 ComfyUI 跑完整的出图流程，不碰真实数据。
