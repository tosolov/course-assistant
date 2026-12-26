# 课堂录音助手（Course Assistant）

本地运行的课程录音与资料整理工具：根据课程表与录音时间自动归类课程，默认使用内置 PyAV 在数秒内将录音压缩并按 15 分钟自动切片，配合 Antigravity（Gemini 模型）**直接听原声录音切片**与阅读 PPT/图片资料，完成课程总结、作业与截止时间提取、考试与成绩构成整理。

> 本项目已包含内置技能 `.agents/skills/course-assistant/SKILL.md`，无需配置任何 Gemini API Key，解压即可使用。

## 给朋友的 3 步上手指南

1. **安装依赖**
   - **Windows**：双击 `install.bat`（会自动创建 `.venv` 并安装基础依赖；网络较慢时会自动切换清华镜像）。
   - **macOS / Linux**：在项目目录下执行 `bash install.sh`。
2. **启动本地网页**
   - **Windows**：双击 `run.bat`，会自动打开 <http://127.0.0.1:8765>。
   - **macOS / Linux**：执行 `bash run.sh` 后打开 <http://127.0.0.1:8765>。
3. **用 Antigravity 打开并分析**
   - 在 Antigravity 中打开 `course-assistant` 文件夹（或包含它的工作区），模型选择 **Gemini**（支持直接听音频）。
   - 先在网页「设置」填写「学期第一周所在日期」，再在「课程表」上传课表截图，或在「录音」拖入录音文件，最后点击网页上的「复制分析指令」粘贴到 Antigravity 对话中即可。

*(个人课表、录音和数据库保存在本地 `data/` 目录中，服务仅监听 `127.0.0.1`，不会上传到外部服务器。)*

---

## 详细使用流程

1. **设置学期信息**：进入「设置」页面，填写「学期第一周所在日期」（程序会自动规整到该周周一）、匹配容差与作息节次时间表。分析方式默认已设为「Gemini 直听音频切片」。
2. **导入课程表**：
   - 在「课程表」页面上传课程表截图（保存到 `data/inbox/`），复制页面提示的指令发给 Antigravity；Antigravity 会识别截图并以表格形式请你确认后导入。
   - 也可以直接在页面中手动添加、编辑课程与上课时间段，或通过表格批量导入。
3. **导入课堂录音与补充资料**：
   - 在「录音」页面拖入手机或录音笔录制的音频文件（支持批量上传）。
   - 系统会自动识别录音开始时间、匹配到对应课程，并在几秒内将录音压缩切片为单声道 16kHz MP3（存放在 `data/audio/segments/`）。
   - 可随时上传随堂板书图片、PPTX、PDF 等资料补充上下文。
4. **用 Antigravity (Gemini) 直接听录音总结**：
   - 在「录音」「课次详情」或「课程详情」页面点击「复制给 Antigravity 的指令」，粘贴到 Antigravity 对话中即可。
   - Antigravity 会调用 `course-assistant` 技能直接听音频切片并结合 PPT/图片资料，生成课程总结、提取作业/任务（含截止时间和原话依据）、整理考试与成绩构成，并写回本地应用。
5. **查看待办与导出日历**：
   - 在「待办」页面查看按截止时间排序的任务、倒计时提醒，并可一键导出为 `.ics` 日历文件。

## 录音文件名时间识别规则

系统按以下优先级确定录音开始时间：

1. **文件名时间**（最推荐）：支持如下格式：
   - `录音 20261127 081530.m4a`
   - `Recording_20261127_081530.mp3`
   - `2026-11-27 08.15.30.m4a`
   - `20261127081530.wav`
   - `新录音 2026年11月27日 08时15分.m4a`
   建议在手机录音机设置中开启「以录制时间命名」。
2. **音频元数据 `creation_time`**：通过 PyAV 读取容器或流元数据中的创建时间并转换为本地时间。
3. **文件修改时间推算**：使用浏览器传入的 `File.lastModified` 减去音频时长作为开始时间。

## 可选：安装本地 Whisper 离线转写

默认 Gemini 直听模式**不需要**安装 Whisper。如果在 Antigravity 中切换到了不支持音频的模型，或希望在网页端保留可搜索的逐字稿，再按需安装：

```powershell
# 如果使用了 install.bat 创建的虚拟环境：
.venv\Scripts\python.exe -m pip install -r requirements-whisper.txt
# 或系统 Python：
python -m pip install -r requirements-whisper.txt
```

- 启用 NVIDIA GPU 加速可安装：`python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`（缺少时会自动回退 CPU）。
- 国内网络环境下，可在「设置」页面的「HuggingFace 镜像地址」中填入 `https://hf-mirror.com`。

## 常用 CLI 命令

在 `course-assistant` 目录下运行：

```powershell
python -m app.cli status
python -m app.cli prepare-audio <lecture_id>
python -m app.cli context <lecture_id>
python -m app.cli import-analysis <lecture_id> <json_path>
python -m app.cli import-schedule <json_path> --mode merge
```
