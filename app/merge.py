from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from app.config import load_settings
from app.db import get_conn, now_iso
from app.matching import parse_weeks
from app.schemas import LectureAnalysis, ScheduleResult


def merge_analysis(
    conn: sqlite3.Connection,
    course_id: int,
    lecture_id: Optional[int],
    analysis: LectureAnalysis,
) -> dict[str, Any]:
    """Merge extracted tasks, grading, and exam info into course_id. Pure DB helper for easy testing."""
    now = now_iso()
    created = 0
    updated = 0
    grading_replaced = False
    exam_updated = False

    for item in analysis.tasks:
        existing_row = None
        if item.existing_task_id is not None:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND course_id = ?",
                (item.existing_task_id, course_id),
            ).fetchone()
            if row is not None:
                existing_row = row

        if existing_row is not None:
            if int(existing_row["user_edited"] or 0) == 1:
                continue
            new_due_at = item.due_at if item.due_at else existing_row["due_at"]
            conn.execute(
                """
                UPDATE tasks
                SET title = ?,
                    description = ?,
                    kind = ?,
                    due_at = ?,
                    due_text = ?,
                    submission = ?,
                    evidence = ?,
                    confidence = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    item.title,
                    item.description,
                    item.kind,
                    new_due_at,
                    item.due_text,
                    item.submission or "",
                    item.evidence,
                    float(item.confidence),
                    now,
                    existing_row["id"],
                ),
            )
            updated += 1
        else:
            conn.execute(
                """
                INSERT INTO tasks (
                    course_id, lecture_id, title, description, kind,
                    due_at, due_text, submission, evidence, confidence,
                    done, user_edited, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
                """,
                (
                    course_id,
                    lecture_id,
                    item.title,
                    item.description,
                    item.kind,
                    item.due_at,
                    item.due_text,
                    item.submission or "",
                    item.evidence,
                    float(item.confidence),
                    now,
                    now,
                ),
            )
            created += 1

    if analysis.grading_mentioned and analysis.grading:
        grading_data = [g.model_dump() for g in analysis.grading]
        conn.execute(
            """
            UPDATE courses
            SET grading_json = ?,
                grading_source_lecture_id = COALESCE(?, grading_source_lecture_id)
            WHERE id = ?
            """,
            (json.dumps(grading_data, ensure_ascii=False), lecture_id, course_id),
        )
        grading_replaced = True

    if analysis.exam_info is not None:
        course_row = conn.execute(
            "SELECT exam_json FROM courses WHERE id = ?", (course_id,)
        ).fetchone()
        existing_exam: dict[str, Any] = {}
        if course_row and course_row["exam_json"]:
            try:
                parsed = json.loads(course_row["exam_json"])
                if isinstance(parsed, dict):
                    existing_exam = parsed
            except json.JSONDecodeError:
                pass

        incoming = analysis.exam_info.model_dump()
        changed = False
        for k, v in incoming.items():
            if v is not None and str(v).strip() != "":
                existing_exam[k] = v
                changed = True
        if changed:
            conn.execute(
                "UPDATE courses SET exam_json = ? WHERE id = ?",
                (json.dumps(existing_exam, ensure_ascii=False), course_id),
            )
            exam_updated = True

    return {
        "created": created,
        "updated": updated,
        "grading_replaced": grading_replaced,
        "exam_updated": exam_updated,
    }


def apply_lecture_analysis(lecture_id: int, analysis: LectureAnalysis) -> dict[str, Any]:
    """Save lecture analysis and merge tasks/grading/exam into its course."""
    conn = get_conn()
    try:
        lec = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if lec is None:
            raise ValueError(f"课次 #{lecture_id} 不存在")

        conn.execute(
            "DELETE FROM tasks WHERE lecture_id = ? AND done = 0 AND user_edited = 0",
            (lecture_id,),
        )

        stats: dict[str, Any] = {
            "created": 0,
            "updated": 0,
            "grading_replaced": False,
            "exam_updated": False,
        }
        if lec["course_id"] is not None:
            stats = merge_analysis(conn, int(lec["course_id"]), lecture_id, analysis)

        orig_name = lec["original_name"] or ""
        orig_stem = Path(orig_name).stem if orig_name else ""
        cur_title = (lec["title"] or "").strip()
        new_title = cur_title
        if analysis.title.strip() and cur_title in ("", orig_name, orig_stem):
            new_title = analysis.title.strip()

        now = now_iso()
        conn.execute(
            """
            UPDATE lectures
            SET title = ?,
                summary_md = ?,
                key_points_json = ?,
                announcements_json = ?,
                analysis_status = 'done',
                analyzed_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                analysis.summary_md,
                json.dumps(analysis.key_points, ensure_ascii=False),
                json.dumps(analysis.announcements, ensure_ascii=False),
                now,
                lecture_id,
            ),
        )
        conn.commit()
        return {"lecture_id": lecture_id, "course_id": lec["course_id"], **stats}
    finally:
        conn.close()


def apply_course_analysis(course_id: int, analysis: LectureAnalysis) -> dict[str, Any]:
    """Save course-level material analysis and merge tasks/grading/exam."""
    conn = get_conn()
    try:
        course = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if course is None:
            raise ValueError(f"课程 #{course_id} 不存在")

        stats = merge_analysis(conn, course_id, None, analysis)
        conn.execute(
            """
            UPDATE courses
            SET materials_summary_md = ?,
                analysis_status = 'done',
                analysis_error = ''
            WHERE id = ?
            """,
            (analysis.summary_md, course_id),
        )
        conn.commit()
        return {"course_id": course_id, **stats}
    finally:
        conn.close()


def _resolve_times(
    start_time: Optional[str],
    end_time: Optional[str],
    start_period: Optional[int],
    end_period: Optional[int],
    period_map: dict[int, tuple[str, str]],
) -> tuple[str, str]:
    st = (start_time or "").strip()
    et = (end_time or "").strip()
    if not st and start_period is not None and start_period in period_map:
        st = period_map[start_period][0]
    if not et:
        ep = end_period if end_period is not None else start_period
        if ep is not None and ep in period_map:
            et = period_map[ep][1]
    if not st or not et:
        raise ValueError(
            f"无法确定课程时间：start_time={start_time}, end_time={end_time}, "
            f"start_period={start_period}, end_period={end_period}"
        )
    return st, et


PALETTE = [
    "#3b82f6",
    "#10b981",
    "#f59e0b",
    "#8b5cf6",
    "#ec4899",
    "#06b6d4",
    "#ef4444",
    "#84cc16",
]


def import_schedule(result: ScheduleResult, mode: str = "merge") -> dict[str, Any]:
    """Import ScheduleResult into courses & course_slots."""
    if mode not in ("replace", "merge"):
        raise ValueError("mode 必须为 replace 或 merge")

    settings = load_settings()
    period_map: dict[int, tuple[str, str]] = {}
    for p in settings.get("period_times") or []:
        period_map[int(p["index"])] = (p["start"], p["end"])

    conn = get_conn()
    try:
        if mode == "replace":
            conn.execute("DELETE FROM courses")

        existing_courses: dict[str, int] = {}
        for row in conn.execute("SELECT id, name FROM courses").fetchall():
            existing_courses[row["name"].strip()] = int(row["id"])

        color_idx = len(existing_courses)
        created_courses = 0
        added_slots = 0
        now = now_iso()

        for slot in result.courses:
            name = slot.name.strip()
            if not name:
                continue
            st, et = _resolve_times(
                slot.start_time, slot.end_time, slot.start_period, slot.end_period, period_map
            )
            weeks = list(slot.weeks or [])
            if not weeks and slot.weeks_text:
                weeks = parse_weeks(slot.weeks_text)
            weeks_text = (slot.weeks_text or "").strip()
            if not weeks_text and weeks:
                weeks_text = ",".join(str(w) for w in weeks)

            course_id = existing_courses.get(name)
            if course_id is None:
                color = PALETTE[color_idx % len(PALETTE)]
                color_idx += 1
                cur = conn.execute(
                    """
                    INSERT INTO courses (name, teacher, location, color, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        name,
                        (slot.teacher or "").strip(),
                        (slot.location or "").strip(),
                        color,
                        now,
                    ),
                )
                course_id = int(cur.lastrowid)
                existing_courses[name] = course_id
                created_courses += 1
            else:
                if slot.teacher and slot.teacher.strip():
                    conn.execute(
                        "UPDATE courses SET teacher = ? WHERE id = ? AND (teacher IS NULL OR teacher = '')",
                        (slot.teacher.strip(), course_id),
                    )
                if slot.location and slot.location.strip():
                    conn.execute(
                        "UPDATE courses SET location = ? WHERE id = ? AND (location IS NULL OR location = '')",
                        (slot.location.strip(), course_id),
                    )

            conn.execute(
                """
                INSERT INTO course_slots (course_id, weekday, start_time, end_time, weeks, weeks_text, location)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    course_id,
                    int(slot.weekday),
                    st,
                    et,
                    json.dumps(weeks),
                    weeks_text,
                    (slot.location or "").strip(),
                ),
            )
            added_slots += 1

        conn.commit()
        return {
            "mode": mode,
            "created_courses": created_courses,
            "added_slots": added_slots,
            "total_courses": len(existing_courses),
        }
    finally:
        conn.close()
