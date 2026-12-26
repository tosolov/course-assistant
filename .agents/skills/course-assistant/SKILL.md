---
name: course-assistant
description: >-
  课堂录音助手：分析 course-assistant 应用中的课程录音切片（支持 Gemini 直接听音频）或转写稿、
  以及 PPT/图片资料，生成课程总结，提取作业/任务及截止时间、考试形式、成绩构成并写回应用；
  也用于从课程表截图导入课程表。当用户提到 课程总结、分析课次、作业 deadline、
  成绩构成、导入课程表 时使用。
---

# Course Assistant 技能指南

所有 CLI 命令均在 **`course-assistant` 项目根目录**下执行（支持通过环境变量 `COURSE_ASSISTANT_DATA` 指定数据目录）：
- 如果当前工作区本身就是 `course-assistant`，直接在当前目录执行；
- 如果是在上一级工作区打开，请先 `cd course-assistant`。
- **Python 解释器优先级**：若项目目录下存在 `.venv\Scripts\python.exe`（Windows）或 `.venv/bin/python`（macOS/Linux），请优先使用该虚拟环境中的 Python 执行 `python -m app.cli ...`；否则使用系统 `python` / `python3`。

> 默认采用 **Gemini 直听音频切片** 模式，无需安装或运行 Whisper。

## 一、先查看待处理状态

```powershell
# 示例（Windows 存在 .venv 时优先用 .venv\Scripts\python.exe）
python -m app.cli status
```

返回 JSON 包含：
- `analysis_mode`：当前分析模式（默认 `"audio"` = Gemini 直听音频切片；`"transcript"` = 先本地转写再分析）
- `pending_analysis`：待分析的课次列表（含 `audio_prep_status`、`audio_segments_count`、`transcript_status`）
- `pending_course_materials`：上传了新课程资料、等待分析的课程
- `schedule_screenshots`：`data/inbox/` 下待导入的课程表截图
- `unassigned_lectures`：尚未匹配到课程的录音课次

---

## 二、分析课次录音与随堂资料

### 1. 获取分析上下文（会自动完成音频压缩与分段切片）

```powershell
python -m app.cli context <lecture_id>
```

- 当 `analysis_mode == "audio"` 时，`context` 会自动检查并调用 PyAV 将原始录音压缩为单声道 16kHz MP3 并按设定时长（默认 15 分钟）分段，返回的 `audio_segments` 列表即为就绪的 `.mp3` 切片路径。

### 2. 读取录音内容与全部资料

- **优先直接听音频（默认 `audio` 模式）**：
  - 若 `analysis_mode == "audio"` 且当前模型支持音频（Gemini），**无需运行 Whisper 转写**。
  - 按顺序使用 `read_file` 逐段听完 `audio_segments` 中的每个 `.mp3` 文件（若片段较多，例如超过 4 段，可分批读取并记录各段要点，或派子代理分段听完再汇总）。
- **备选回退（`transcript` 模式或非音频模型）**：
  - 如果 `analysis_mode == "transcript"`，或当前使用的模型不支持直接听音频（`read_file` 无法解析音频），且 `transcript_status != "done"`，则在后台执行本地转写（耗时较长，设置通知等待完成）：
    ```powershell
    python -m app.cli transcribe <lecture_id>
    ```
  - 然后用 `read_file` 完整读取 `transcript_path`（超出单次上限则分段读完）。
- **读取补充资料**：
  - 读取 `lecture_materials` 与 `course_materials` 中列出的所有 `text_path` 文本文件，并用 `read_file` 查看其中的图片（板书照片、PPT 截图、扫描件页图）。

### 3. 生成结构化分析 JSON 并写入 `output_path`

用 `write_file` 写入 `context` 返回的 `output_path`（通常为 `data/analysis_inbox/lecture_<id>.json`）：

```json
{
  "title": "第3讲 微分中值定理与导数应用",
  "summary_md": "## 本节主题\n...\n\n## 主要内容\n...\n\n## 重点难点\n...\n\n## 老师强调\n...\n\n## 作业与通知\n...",
  "key_points": [
    "罗尔定理与拉格朗日中值定理的适用条件",
    "洛必达法则使用前必须验证未定式类型"
  ],
  "tasks": [
    {
      "title": "完成教材第3章习题 1-10",
      "description": "重点注意第 5 题需给出完整辅助函数构造过程",
      "kind": "assignment",
      "due_at": "2026-12-02T23:59",
      "due_text": "下周三前交",
      "submission": "超星学习通上传 PDF",
      "existing_task_id": null,
      "evidence": "这周回去把第三章习题一到十做了，下周三前交到学习通上",
      "confidence": 0.92
    }
  ],
  "exam_info": {
    "format": "闭卷笔试",
    "time": "第17周周三",
    "scope": "第1章至第5章",
    "notes": "允许携带无编程功能计算器"
  },
  "grading_mentioned": true,
  "grading": [
    { "component": "平时作业与考勤", "weight_percent": 30, "notes": "缺勤一次扣 2 分" },
    { "component": "期中测验", "weight_percent": 20, "notes": null },
    { "component": "期末考试", "weight_percent": 50, "notes": null }
  ],
  "announcements": [
    "下周二调课到教三-201"
  ]
}
```

### 必须遵守的分析规则

- **日期换算**：所有相对日期（如“下周三前”“两周后”“这周五晚上”）必须以 `context` 中的**上课日期（`lecture.date` + `lecture.weekday`）**为基准换算成绝对日期。若只说了日期没说具体时间，默认填 `23:59`（格式 `YYYY-MM-DDTHH:MM`）。
- **无法确定时间**：`due_at` 设为 `null`，把老师原话完整写进 `due_text`，严禁猜测具体日期。
- **不编造**：只提取老师在录音中实际讲到或资料里明确写明的内容。
- **关联已有任务**：对照 `existing_tasks`，如果本节课是在补充、修改或重申同一个任务（如延后截止时间、补充要求），务必填入对应的 `existing_task_id`（整数），避免重复新建。
- **成绩构成**：仅当本节课或资料明确提到成绩/考核占比时才填写 `grading` 并设 `grading_mentioned: true`；否则设 `grading_mentioned: false`、`grading: []`。
- **原话依据与准确率**：`evidence` 引用听到的原话（或转写原文/资料原句）；如因环境杂音、连读等导致个别细节不确定，请调低 `confidence`（`0.0` ~ `1.0`）。
- **任务类型 `kind`**：只能取 `"assignment"`, `"exam"`, `"quiz"`, `"presentation"`, `"reading"`, `"other"` 之一。
- **Markdown 规范**：`summary_md` 使用中文 Markdown，包含 `## 本节主题`、`## 主要内容`、`## 重点难点`、`## 老师强调`、`## 作业与通知` 五个小节。

### 4. 写回数据库

```powershell
python -m app.cli import-analysis <lecture_id> "<output_path>"
```

若校验报错（如 `due_at` 格式不对），根据 stderr 提示修改 JSON 后重新执行导入。

### 5. 批量处理与汇报

- 若一次需要分析多个课次，可使用子代理按课次并行处理（每个子代理处理一个 `lecture_id`）。
- 给用户的汇报包含：每节课一句话总结、新增或更新的任务（附截止时间）、成绩构成或考试信息变化，以及本地查看链接：`http://127.0.0.1:8765/#/lecture/<id>`。

---

## 三、只分析课程资料（无录音）

当用户只上传了教学大纲、PPT 或通知截图到课程页时：
1. 运行 `python -m app.cli course-context <course_id>`。
2. 用 `read_file` 阅读所有 `course_materials` 的 `text_path` 与图片。
3. 按相同的 `LectureAnalysis` JSON 格式写入 `output_path`（`data/analysis_inbox/course_<id>.json`）。
4. 运行 `python -m app.cli import-course-analysis <course_id> "<output_path>"`。

---

## 四、从课程表截图导入课程表

1. 用 `read_file` 查看课程表截图。
2. 整理为 `ScheduleResult` 结构：
   - 星期 `weekday`：周一 = `1` … 周日 = `7`。
   - 若截图上只有节次（如 1-2 节），填写 `start_period` 和 `end_period`（由后端按设置中的作息时间表换算）；若截图明确标出了起止时间，直接填写 `start_time` / `end_time`（`HH:MM`）。
   - `weeks` 必须展开为完整整数列表（如 `"1-8单"` → `[1, 3, 5, 7]`），同时把原文保留在 `weeks_text`。
   - 每个时间段单独一条记录（同一门课上两次课就写两条，后端会自动按课程名合并）。
3. **先以 Markdown 表格形式把识别结果展示给用户确认**，并明确询问使用 `merge`（合并到现有课表）还是 `replace`（清空旧课表后替换）。
4. 用户确认后，写入 `data/analysis_inbox/schedule.json` 并导入：
   ```powershell
   python -m app.cli import-schedule data/analysis_inbox/schedule.json --mode merge
   ```
   （或 `--mode replace`）。
