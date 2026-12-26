from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from app.config import analysis_inbox_dir, inbox_dir, load_settings
from app.db import get_conn, init_db
from app.matching import week_of
from app.merge import apply_course_analysis, apply_lecture_analysis, import_schedule
from app.schemas import LectureAnalysis, ScheduleResult
from app.worker import prepare_lecture_audio, run_transcription

WEEKDAY_NAMES = {
    1: "星期一",
    2: "星期二",
    3: "星期三",
    4: "星期四",
    5: "星期五",
    6: "星期六",
    7: "星期日",
}


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _load_json_model(path_str: str, model_cls):
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"找不到 JSON 文件: {p}")
    raw = p.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败 ({p}): {exc}") from exc
    return model_cls.model_validate(data)


def _cmd_status() -> dict[str, Any]:
    settings = load_settings()
    analysis_mode = settings.get("analysis_mode") or "audio"
    conn = get_conn()
    try:
        pending_transcribe = [
            dict(r)
            for r in conn.execute(
                """
                SELECT l.id, l.title, l.original_name, l.start_at, l.transcript_status,
                       l.transcript_error, c.name AS course_name
                FROM lectures l
                LEFT JOIN courses c ON c.id = l.course_id
                WHERE l.transcript_status IN ('none', 'queued', 'running', 'error')
                ORDER BY l.id
                """
            ).fetchall()
        ]
        pending_analysis_rows = conn.execute(
            """
            SELECT l.id, l.title, l.original_name, l.start_at, l.audio_prep_status,
                   l.audio_segments_json, l.transcript_status, l.transcript_path,
                   c.id AS course_id, c.name AS course_name
            FROM lectures l
            LEFT JOIN courses c ON c.id = l.course_id
            WHERE l.analysis_status = 'pending'
            ORDER BY l.start_at ASC, l.id ASC
            """
        ).fetchall()
        pending_analysis = []
        for r in pending_analysis_rows:
            item = dict(r)
            raw_segs = item.pop("audio_segments_json", "[]") or "[]"
            try:
                segs = json.loads(raw_segs)
            except json.JSONDecodeError:
                segs = []
            item["audio_segments_count"] = len(segs)
            pending_analysis.append(item)

        pending_courses = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, name, teacher, analysis_status
                FROM courses
                WHERE analysis_status = 'pending'
                ORDER BY id
                """
            ).fetchall()
        ]
        unassigned_lectures = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, title, original_name, start_at, start_source, audio_prep_status, transcript_status
                FROM lectures
                WHERE course_id IS NULL
                ORDER BY id
                """
            ).fetchall()
        ]
    finally:
        conn.close()

    inbox = inbox_dir()
    screenshots = [
        str(p)
        for p in sorted(inbox.iterdir())
        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".heic"}
    ]

    return {
        "analysis_mode": analysis_mode,
        "pending_transcription": pending_transcribe,
        "pending_analysis": pending_analysis,
        "pending_course_materials": pending_courses,
        "schedule_screenshots": screenshots,
        "unassigned_lectures": unassigned_lectures,
    }


def _cmd_prepare_audio(lecture_id: Optional[int], all_pending: bool) -> dict[str, Any]:
    ids: list[int] = []
    if lecture_id is not None:
        ids = [lecture_id]
    elif all_pending:
        conn = get_conn()
        try:
            rows = conn.execute(
                "SELECT id FROM lectures WHERE audio_prep_status IN ('none', 'error') ORDER BY id"
            ).fetchall()
            ids = [int(r["id"]) for r in rows]
        finally:
            conn.close()
    else:
        raise ValueError("请指定 lecture_id 或 --pending")

    results: list[dict[str, Any]] = []
    for lid in ids:
        t0 = time.perf_counter()
        segs = prepare_lecture_audio(lid)
        elapsed = round(time.perf_counter() - t0, 2)
        results.append({"lecture_id": lid, "segments": segs, "elapsed_sec": elapsed})
    return {"prepared": results}


def _cmd_transcribe(lecture_id: Optional[int], all_pending: bool) -> dict[str, Any]:
    ids: list[int] = []
    if lecture_id is not None:
        ids = [lecture_id]
    elif all_pending:
        conn = get_conn()
        try:
            rows = conn.execute(
                "SELECT id FROM lectures WHERE transcript_status IN ('none', 'queued', 'error') ORDER BY id"
            ).fetchall()
            ids = [int(r["id"]) for r in rows]
        finally:
            conn.close()
    else:
        raise ValueError("请指定 lecture_id 或 --pending")

    results: list[dict[str, Any]] = []
    for lid in ids:
        t0 = time.perf_counter()
        print(f"[transcribe] 开始转写课次 #{lid}...", file=sys.stderr, flush=True)
        path = run_transcription(lid)
        elapsed = round(time.perf_counter() - t0, 2)
        print(f"[transcribe] 课次 #{lid} 完成 ({elapsed}s) -> {path}", file=sys.stderr, flush=True)
        results.append({"lecture_id": lid, "transcript_path": path, "elapsed_sec": elapsed})
    return {"transcribed": results}


def _material_rows_for(conn, course_id: int, lecture_id: Optional[int], is_course_level: bool) -> list[dict[str, Any]]:
    if is_course_level:
        rows = conn.execute(
            "SELECT * FROM materials WHERE course_id = ? AND lecture_id IS NULL ORDER BY id",
            (course_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM materials WHERE lecture_id = ? ORDER BY id",
            (lecture_id,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        imgs: list[str] = []
        if r["images_json"]:
            try:
                imgs = json.loads(r["images_json"])
            except json.JSONDecodeError:
                imgs = []
        out.append(
            {
                "id": r["id"],
                "kind": r["kind"],
                "original_name": r["original_name"],
                "text_path": r["text_path"] or None,
                "images": imgs,
            }
        )
    return out


def _cmd_context(lecture_id: int) -> dict[str, Any]:
    settings = load_settings()
    analysis_mode = settings.get("analysis_mode") or "audio"
    conn = get_conn()
    try:
        lec = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if lec is None:
            raise ValueError(f"课次 #{lecture_id} 不存在")

        audio_segments: list[dict[str, Any]] = []
        try:
            audio_segments = json.loads(lec["audio_segments_json"] or "[]")
        except json.JSONDecodeError:
            audio_segments = []

        needs_prep = (
            lec["audio_prep_status"] != "done"
            or not audio_segments
            or any(not Path(s.get("path", "")).exists() for s in audio_segments)
        )
        if analysis_mode == "audio" and needs_prep:
            conn.close()
            audio_segments = prepare_lecture_audio(lecture_id)
            conn = get_conn()
            lec = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()

        course_info: Optional[dict[str, Any]] = None
        existing_tasks: list[dict[str, Any]] = []
        course_materials: list[dict[str, Any]] = []
        course_id = lec["course_id"]

        if course_id is not None:
            c = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
            if c is not None:
                course_info = {
                    "id": c["id"],
                    "name": c["name"],
                    "teacher": c["teacher"],
                    "location": c["location"],
                    "grading": json.loads(c["grading_json"] or "[]"),
                    "exam_info": json.loads(c["exam_json"] or "{}"),
                }
                existing_tasks = [
                    {
                        "id": t["id"],
                        "title": t["title"],
                        "kind": t["kind"],
                        "due_at": t["due_at"],
                        "due_text": t["due_text"],
                        "done": bool(t["done"]),
                    }
                    for t in conn.execute(
                        "SELECT id, title, kind, due_at, due_text, done FROM tasks WHERE course_id = ? ORDER BY id",
                        (course_id,),
                    ).fetchall()
                ]
                course_materials = _material_rows_for(conn, int(course_id), None, is_course_level=True)

        lecture_materials = _material_rows_for(
            conn, int(course_id) if course_id is not None else -1, lecture_id, is_course_level=False
        )

        lec_dt: Optional[datetime] = None
        if lec["start_at"]:
            try:
                lec_dt = datetime.fromisoformat(lec["start_at"])
            except ValueError:
                pass

        weekday_cn = WEEKDAY_NAMES.get(lec_dt.isoweekday()) if lec_dt else None
        wk = week_of(lec_dt.date(), settings.get("semester_start")) if lec_dt else None

        out_path = analysis_inbox_dir() / f"lecture_{lecture_id}.json"
        return {
            "today": date.today().isoformat(),
            "analysis_mode": analysis_mode,
            "lecture": {
                "id": lec["id"],
                "title": lec["title"],
                "original_name": lec["original_name"],
                "start_at": lec["start_at"],
                "date": lec_dt.date().isoformat() if lec_dt else None,
                "weekday": weekday_cn,
                "week_no": wk,
                "duration_sec": lec["duration_sec"],
                "audio_prep_status": lec["audio_prep_status"],
                "transcript_status": lec["transcript_status"],
            },
            "course": course_info,
            "existing_tasks": existing_tasks,
            "audio_path": lec["audio_path"],
            "audio_segments": audio_segments,
            "transcript_path": lec["transcript_path"] or None,
            "lecture_materials": lecture_materials,
            "course_materials": course_materials,
            "output_path": str(out_path),
        }
    finally:
        conn.close()


def _cmd_course_context(course_id: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        c = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if c is None:
            raise ValueError(f"课程 #{course_id} 不存在")

        existing_tasks = [
            {
                "id": t["id"],
                "title": t["title"],
                "kind": t["kind"],
                "due_at": t["due_at"],
                "due_text": t["due_text"],
                "done": bool(t["done"]),
            }
            for t in conn.execute(
                "SELECT id, title, kind, due_at, due_text, done FROM tasks WHERE course_id = ? ORDER BY id",
                (course_id,),
            ).fetchall()
        ]
        course_materials = _material_rows_for(conn, course_id, None, is_course_level=True)
        out_path = analysis_inbox_dir() / f"course_{course_id}.json"
        return {
            "today": date.today().isoformat(),
            "course": {
                "id": c["id"],
                "name": c["name"],
                "teacher": c["teacher"],
                "location": c["location"],
                "grading": json.loads(c["grading_json"] or "[]"),
                "exam_info": json.loads(c["exam_json"] or "{}"),
            },
            "existing_tasks": existing_tasks,
            "course_materials": course_materials,
            "output_path": str(out_path),
        }
    finally:
        conn.close()


def _cmd_list_courses() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        courses = [dict(r) for r in conn.execute("SELECT * FROM courses ORDER BY id").fetchall()]
        for c in courses:
            c["slots"] = [
                dict(s)
                for s in conn.execute(
                    "SELECT * FROM course_slots WHERE course_id = ? ORDER BY weekday, start_time",
                    (c["id"],),
                ).fetchall()
            ]
        return courses
    finally:
        conn.close()


def main(argv: Optional[list[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    init_db()

    parser = argparse.ArgumentParser(prog="python -m app.cli", description="课堂录音助手 CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="查看待转写、待分析课次、待分析课程资料及课表截图")

    p_tr = sub.add_parser("transcribe", help="离线转写录音")
    p_tr.add_argument("lecture_id", nargs="?", type=int)
    p_tr.add_argument("--pending", action="store_true", help="转写所有待处理录音")

    p_pa = sub.add_parser("prepare-audio", help="压缩并按时长切片录音用于直听")
    p_pa.add_argument("lecture_id", nargs="?", type=int)
    p_pa.add_argument("--pending", action="store_true", help="处理所有待切片录音")

    p_ctx = sub.add_parser("context", help="获取课次分析上下文")
    p_ctx.add_argument("lecture_id", type=int)

    p_cctx = sub.add_parser("course-context", help="获取课程资料分析上下文")
    p_cctx.add_argument("course_id", type=int)

    p_ia = sub.add_parser("import-analysis", help="导入课次分析 JSON")
    p_ia.add_argument("lecture_id", type=int)
    p_ia.add_argument("json_path")

    p_ica = sub.add_parser("import-course-analysis", help="导入课程资料分析 JSON")
    p_ica.add_argument("course_id", type=int)
    p_ica.add_argument("json_path")

    p_is = sub.add_parser("import-schedule", help="导入课程表 JSON")
    p_is.add_argument("json_path")
    p_is.add_argument("--mode", choices=["replace", "merge"], default="merge")

    sub.add_parser("list-courses", help="列出所有课程")

    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            _print_json(_cmd_status())
        elif args.command == "transcribe":
            _print_json(_cmd_transcribe(args.lecture_id, args.pending))
        elif args.command == "prepare-audio":
            _print_json(_cmd_prepare_audio(args.lecture_id, args.pending))
        elif args.command == "context":
            _print_json(_cmd_context(args.lecture_id))
        elif args.command == "course-context":
            _print_json(_cmd_course_context(args.course_id))
        elif args.command == "import-analysis":
            model = _load_json_model(args.json_path, LectureAnalysis)
            _print_json(apply_lecture_analysis(args.lecture_id, model))
        elif args.command == "import-course-analysis":
            model = _load_json_model(args.json_path, LectureAnalysis)
            _print_json(apply_course_analysis(args.course_id, model))
        elif args.command == "import-schedule":
            model = _load_json_model(args.json_path, ScheduleResult)
            _print_json(import_schedule(model, mode=args.mode))
        elif args.command == "list-courses":
            _print_json(_cmd_list_courses())
        return 0
    except ValidationError as exc:
        print(f"JSON 校验失败:\n{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"执行失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
