from __future__ import annotations

import json
import wave
from pathlib import Path

from app import cli
from app.config import save_settings
from app.db import get_conn, now_iso


def _write_wav(path: Path, duration_sec: float = 1.5, sample_rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_sec * sample_rate))
    return path


def test_cli_workflow_and_validation(isolated_data_dir: Path, capsys):
    save_settings({"semester_start": "2026-09-07"})
    audio_file = _write_wav(isolated_data_dir / "a.wav", duration_sec=1.5)
    conn = get_conn()
    try:
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO courses (name, teacher, created_at) VALUES (?, ?, ?)",
            ("高等数学", "张老师", now),
        )
        cid = int(cur.lastrowid)

        cur2 = conn.execute(
            """
            INSERT INTO lectures (
                course_id, title, start_at, duration_sec, start_source,
                original_name, audio_path, transcript_status,
                analysis_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'none', 'pending', ?)
            """,
            (cid, "高数第12周", "2026-11-27T08:15:30", 1.5, "filename", "a.wav", str(audio_file), now),
        )
        lid = int(cur2.lastrowid)
        conn.commit()
    finally:
        conn.close()

    # 1. status lists pending_analysis even when transcript_status is 'none'
    assert cli.main(["status"]) == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["analysis_mode"] == "audio"
    assert len(status_out["pending_analysis"]) == 1
    assert status_out["pending_analysis"][0]["id"] == lid

    # 2. context auto-prepares audio_segments and returns week_no=12, weekday=星期五
    assert cli.main(["context", str(lid)]) == 0
    ctx = json.loads(capsys.readouterr().out)
    assert ctx["analysis_mode"] == "audio"
    assert len(ctx["audio_segments"]) == 1
    assert Path(ctx["audio_segments"][0]["path"]).exists()
    assert ctx["lecture"]["week_no"] == 12
    assert ctx["lecture"]["weekday"] == "星期五"

    # 3. import-analysis valid JSON
    valid_json = isolated_data_dir / "valid.json"
    valid_json.write_text(
        json.dumps(
            {
                "title": "微分方程",
                "summary_md": "## 本节主题\n微分方程",
                "key_points": ["分离变量法"],
                "tasks": [
                    {
                        "title": "第三次作业",
                        "description": "完成习题 1-5",
                        "kind": "assignment",
                        "due_at": "2026-12-02T23:59",
                        "due_text": "下周三前",
                        "submission": "学习通",
                        "evidence": "下周三前交第三次作业",
                        "confidence": 0.95,
                    }
                ],
                "grading_mentioned": True,
                "grading": [
                    {"component": "平时成绩", "weight_percent": 30},
                    {"component": "期末考试", "weight_percent": 70},
                ],
                "announcements": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert cli.main(["import-analysis", str(lid), str(valid_json)]) == 0
    capsys.readouterr()

    conn = get_conn()
    try:
        tasks = conn.execute("SELECT * FROM tasks WHERE course_id = ?", (cid,)).fetchall()
        assert len(tasks) == 1
        task_id = tasks[0]["id"]
        course = conn.execute("SELECT grading_json FROM courses WHERE id = ?", (cid,)).fetchone()
        grading = json.loads(course["grading_json"])
        assert len(grading) == 2
    finally:
        conn.close()

    # 4. re-import with existing_task_id updates instead of duplicating
    re_json = isolated_data_dir / "reimport.json"
    re_json.write_text(
        json.dumps(
            {
                "title": "微分方程",
                "summary_md": "## 本节主题\n更新总结",
                "key_points": [],
                "tasks": [
                    {
                        "title": "第三次作业（更新）",
                        "description": "完成习题 1-6",
                        "kind": "assignment",
                        "due_at": "2026-12-03T23:59",
                        "due_text": "延后到下周四",
                        "existing_task_id": task_id,
                        "evidence": "延后到周四交",
                        "confidence": 0.9,
                    }
                ],
                "grading_mentioned": False,
                "grading": [],
                "announcements": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert cli.main(["import-analysis", str(lid), str(re_json)]) == 0
    capsys.readouterr()

    conn = get_conn()
    try:
        tasks = conn.execute("SELECT * FROM tasks WHERE course_id = ?", (cid,)).fetchall()
        assert len(tasks) == 1
        assert tasks[0]["title"] == "第三次作业（更新）"
    finally:
        conn.close()

    # 5. invalid due_at -> exit code 1
    bad_json = isolated_data_dir / "bad.json"
    bad_json.write_text(
        json.dumps(
            {
                "title": "bad",
                "summary_md": "bad",
                "tasks": [
                    {
                        "title": "t",
                        "due_at": "下周三",
                        "due_text": "下周三",
                        "evidence": "x",
                        "confidence": 0.5,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert cli.main(["import-analysis", str(lid), str(bad_json)]) == 1
    err = capsys.readouterr().err
    assert "校验失败" in err

    # 6. import-schedule with periods 1-2 -> 08:00-09:40 and merge same course name
    sched_json = isolated_data_dir / "sched.json"
    sched_json.write_text(
        json.dumps(
            {
                "courses": [
                    {
                        "name": "高等数学",
                        "teacher": "张老师",
                        "weekday": 1,
                        "start_period": 1,
                        "end_period": 2,
                        "weeks": [1, 2, 3],
                        "weeks_text": "1-3周",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert cli.main(["import-schedule", str(sched_json), "--mode", "merge"]) == 0
    capsys.readouterr()

    assert cli.main(["list-courses"]) == 0
    courses_list = json.loads(capsys.readouterr().out)
    assert len(courses_list) == 1
    assert courses_list[0]["slots"][0]["start_time"] == "08:00"
    assert courses_list[0]["slots"][0]["end_time"] == "09:40"
