from __future__ import annotations

import json
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app import worker
from app.audio import detect_start
from app.config import (
    BASE_DIR,
    audio_original_dir,
    audio_segments_dir,
    inbox_dir,
    load_settings,
    materials_dir,
    save_settings,
)
from app.db import get_conn, init_db, now_iso
from app.ics import build_tasks_ics
from app.matching import match_course, parse_weeks
from app.materials import detect_material_kind, process_material
from app.merge import import_schedule
from app.schemas import (
    CourseIn,
    CourseUpdateIn,
    LectureUpdateIn,
    ScheduleImportIn,
    ScheduleResult,
    SettingsIn,
    SlotIn,
    TaskIn,
    TaskUpdateIn,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="课堂录音助手", lifespan=lifespan)


def _json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _serialize_course(conn, row) -> dict[str, Any]:
    cid = row["id"]
    slots = [
        {
            "id": s["id"],
            "course_id": s["course_id"],
            "weekday": s["weekday"],
            "start_time": s["start_time"],
            "end_time": s["end_time"],
            "weeks": _json_loads(s["weeks"], []),
            "weeks_text": s["weeks_text"] or "",
            "location": s["location"] or "",
        }
        for s in conn.execute(
            "SELECT * FROM course_slots WHERE course_id = ? ORDER BY weekday, start_time",
            (cid,),
        ).fetchall()
    ]
    return {
        "id": cid,
        "name": row["name"],
        "teacher": row["teacher"] or "",
        "location": row["location"] or "",
        "color": row["color"] or "#3b82f6",
        "note": row["note"] or "",
        "grading": _json_loads(row["grading_json"], []),
        "exam_info": _json_loads(row["exam_json"], {}),
        "grading_source_lecture_id": row["grading_source_lecture_id"],
        "analysis_status": row["analysis_status"] or "none",
        "analysis_error": row["analysis_error"] or "",
        "materials_summary_md": row["materials_summary_md"] or "",
        "created_at": row["created_at"],
        "slots": slots,
    }


def _serialize_lecture(conn, row, include_transcript: bool = False) -> dict[str, Any]:
    course_name = None
    course_color = None
    if row["course_id"] is not None:
        c = conn.execute(
            "SELECT name, color FROM courses WHERE id = ?", (row["course_id"],)
        ).fetchone()
        if c:
            course_name = c["name"]
            course_color = c["color"]

    data: dict[str, Any] = {
        "id": row["id"],
        "course_id": row["course_id"],
        "course_name": course_name,
        "course_color": course_color,
        "title": row["title"] or "",
        "start_at": row["start_at"],
        "duration_sec": row["duration_sec"],
        "start_source": row["start_source"],
        "original_name": row["original_name"],
        "audio_path": row["audio_path"],
        "audio_prep_status": row["audio_prep_status"],
        "audio_prep_error": row["audio_prep_error"] or "",
        "audio_segments": _json_loads(row["audio_segments_json"], []),
        "transcript_status": row["transcript_status"],
        "transcript_progress": float(row["transcript_progress"] or 0.0),
        "transcript_path": row["transcript_path"] or "",
        "transcript_error": row["transcript_error"] or "",
        "analysis_status": row["analysis_status"],
        "summary_md": row["summary_md"] or "",
        "key_points": _json_loads(row["key_points_json"], []),
        "announcements": _json_loads(row["announcements_json"], []),
        "analyzed_at": row["analyzed_at"],
        "created_at": row["created_at"],
    }
    if include_transcript:
        t_text = ""
        tp = row["transcript_path"]
        if tp and Path(tp).exists():
            try:
                t_text = Path(tp).read_text(encoding="utf-8")
            except OSError:
                t_text = ""
        data["transcript_text"] = t_text
    return data


def _serialize_material(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "lecture_id": row["lecture_id"],
        "kind": row["kind"],
        "original_name": row["original_name"],
        "extracted_text": row["extracted_text"] or "",
        "text_path": row["text_path"] or "",
        "images": _json_loads(row["images_json"], []),
        "created_at": row["created_at"],
    }


def _all_slots(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM course_slots").fetchall()]


# ---------- Settings ----------

@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.put("/api/settings")
def put_settings(body: SettingsIn):
    updates = body.model_dump(exclude_none=True)
    if "period_times" in updates:
        updates["period_times"] = [
            p.model_dump() if hasattr(p, "model_dump") else p for p in body.period_times or []
        ]
    return save_settings(updates)


# ---------- Courses & Slots ----------

@app.get("/api/courses")
def list_courses():
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM courses ORDER BY id").fetchall()
        return [_serialize_course(conn, r) for r in rows]
    finally:
        conn.close()


@app.get("/api/courses/{course_id}")
def get_course(course_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课程不存在")
        data = _serialize_course(conn, row)
        mats = conn.execute(
            "SELECT * FROM materials WHERE course_id = ? AND lecture_id IS NULL ORDER BY id DESC",
            (course_id,),
        ).fetchall()
        data["materials"] = [_serialize_material(m) for m in mats]
        return data
    finally:
        conn.close()


@app.post("/api/courses")
def create_course(body: CourseIn):
    conn = get_conn()
    try:
        now = now_iso()
        cur = conn.execute(
            """
            INSERT INTO courses (name, teacher, location, color, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (body.name.strip(), body.teacher.strip(), body.location.strip(), body.color, body.note, now),
        )
        cid = int(cur.lastrowid)
        for s in body.slots:
            weeks = s.weeks if s.weeks else parse_weeks(s.weeks_text)
            conn.execute(
                """
                INSERT INTO course_slots (course_id, weekday, start_time, end_time, weeks, weeks_text, location)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, s.weekday, s.start_time, s.end_time, json.dumps(weeks), s.weeks_text, s.location),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (cid,)).fetchone()
        return _serialize_course(conn, row)
    finally:
        conn.close()


@app.put("/api/courses/{course_id}")
def update_course(course_id: int, body: CourseUpdateIn):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课程不存在")
        fields: list[str] = []
        params: list[Any] = []
        for col in ("name", "teacher", "location", "color", "note"):
            val = getattr(body, col)
            if val is not None:
                fields.append(f"{col} = ?")
                params.append(val)
        if body.grading is not None:
            fields.append("grading_json = ?")
            params.append(json.dumps([g.model_dump() for g in body.grading], ensure_ascii=False))
        if body.exam_info is not None:
            fields.append("exam_json = ?")
            params.append(json.dumps(body.exam_info.model_dump(), ensure_ascii=False))
        if fields:
            params.append(course_id)
            conn.execute(f"UPDATE courses SET {', '.join(fields)} WHERE id = ?", params)
            conn.commit()
        updated = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        return _serialize_course(conn, updated)
    finally:
        conn.close()


@app.delete("/api/courses/{course_id}")
def delete_course(course_id: int):
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "课程不存在")
        conn.commit()
        return {"deleted": True}
    finally:
        conn.close()


@app.post("/api/courses/{course_id}/slots")
def add_slot(course_id: int, body: SlotIn):
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM courses WHERE id = ?", (course_id,)).fetchone() is None:
            raise HTTPException(404, "课程不存在")
        weeks = body.weeks if body.weeks else parse_weeks(body.weeks_text)
        cur = conn.execute(
            """
            INSERT INTO course_slots (course_id, weekday, start_time, end_time, weeks, weeks_text, location)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (course_id, body.weekday, body.start_time, body.end_time, json.dumps(weeks), body.weeks_text, body.location),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM course_slots WHERE id = ?", (cur.lastrowid,)).fetchone()
        out = dict(row)
        out["weeks"] = _json_loads(out["weeks"], [])
        return out
    finally:
        conn.close()


@app.put("/api/slots/{slot_id}")
def update_slot(slot_id: int, body: SlotIn):
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM course_slots WHERE id = ?", (slot_id,)).fetchone() is None:
            raise HTTPException(404, "时间段不存在")
        weeks = body.weeks if body.weeks else parse_weeks(body.weeks_text)
        conn.execute(
            """
            UPDATE course_slots
            SET weekday = ?, start_time = ?, end_time = ?, weeks = ?, weeks_text = ?, location = ?
            WHERE id = ?
            """,
            (body.weekday, body.start_time, body.end_time, json.dumps(weeks), body.weeks_text, body.location, slot_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM course_slots WHERE id = ?", (slot_id,)).fetchone()
        out = dict(row)
        out["weeks"] = _json_loads(out["weeks"], [])
        return out
    finally:
        conn.close()


@app.delete("/api/slots/{slot_id}")
def delete_slot(slot_id: int):
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM course_slots WHERE id = ?", (slot_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "时间段不存在")
        conn.commit()
        return {"deleted": True}
    finally:
        conn.close()


# ---------- Schedule Screenshot & Import ----------

@app.post("/api/schedule/screenshot")
def upload_schedule_screenshot(file: UploadFile = File(...)):
    orig_name = file.filename or "schedule.png"
    ext = Path(orig_name).suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".heic"}:
        raise HTTPException(400, "请上传 png/jpg/jpeg/webp/heic 格式的课程表截图")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = inbox_dir() / f"schedule_{stamp}_{uuid.uuid4().hex[:6]}{ext}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    prompt = f"请使用 course-assistant 技能导入课程表截图 {dest}。"
    return {"path": str(dest), "filename": dest.name, "prompt": prompt}


@app.post("/api/schedule/import")
def post_schedule_import(body: ScheduleImportIn):
    try:
        res = import_schedule(ScheduleResult(courses=body.courses), mode=body.mode)
        return res
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------- Lectures ----------

@app.post("/api/lectures/upload")
def upload_lectures(
    files: list[UploadFile] = File(...),
    last_modified_ms: list[str] = Form(default=[]),
):
    settings = load_settings()
    tolerance = int(settings.get("match_tolerance_min") or 15)
    semester_start = settings.get("semester_start")
    auto_transcribe = bool(settings.get("auto_transcribe", False))

    conn = get_conn()
    created_ids: list[int] = []
    try:
        slots = _all_slots(conn)
        now = now_iso()

        for idx, uf in enumerate(files):
            orig_name = uf.filename or f"recording_{idx}.wav"
            ext = Path(orig_name).suffix.lower() or ".wav"
            dest = audio_original_dir() / f"{uuid.uuid4().hex}{ext}"
            with dest.open("wb") as out:
                shutil.copyfileobj(uf.file, out)

            lm_ms: Optional[int] = None
            if idx < len(last_modified_ms):
                raw_lm = (last_modified_ms[idx] or "").strip()
                if raw_lm:
                    try:
                        lm_ms = int(float(raw_lm))
                    except ValueError:
                        lm_ms = None

            start_dt, source, duration_sec = detect_start(orig_name, dest, lm_ms)
            matched = match_course(start_dt, duration_sec, slots, semester_start, tolerance)
            course_id = matched[0] if matched else None
            start_iso = start_dt.replace(microsecond=0).isoformat() if start_dt else None

            cur = conn.execute(
                """
                INSERT INTO lectures (
                    course_id, title, start_at, duration_sec, start_source,
                    original_name, audio_path, transcript_status, analysis_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'none', 'pending', ?)
                """,
                (
                    course_id,
                    Path(orig_name).stem,
                    start_iso,
                    duration_sec,
                    source,
                    orig_name,
                    str(dest),
                    now,
                ),
            )
            created_ids.append(int(cur.lastrowid))

        conn.commit()

        for lid in created_ids:
            try:
                worker.prepare_lecture_audio(lid)
            except Exception:
                pass

        if auto_transcribe:
            for lid in created_ids:
                worker.submit_transcription(lid)

        rows = []
        for lid in created_ids:
            r = conn.execute("SELECT * FROM lectures WHERE id = ?", (lid,)).fetchone()
            if r:
                rows.append(_serialize_lecture(conn, r))
        return rows
    finally:
        conn.close()


@app.get("/api/lectures")
def list_lectures(
    course_id: Optional[int] = Query(default=None),
    unassigned: Optional[int] = Query(default=None),
):
    conn = get_conn()
    try:
        sql = "SELECT * FROM lectures WHERE 1=1"
        params: list[Any] = []
        if course_id is not None:
            sql += " AND course_id = ?"
            params.append(course_id)
        elif unassigned == 1:
            sql += " AND course_id IS NULL"
        sql += " ORDER BY COALESCE(start_at, created_at) DESC, id DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_serialize_lecture(conn, r) for r in rows]
    finally:
        conn.close()


@app.get("/api/lectures/{lecture_id}")
def get_lecture(lecture_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课次不存在")
        data = _serialize_lecture(conn, row, include_transcript=True)
        mats = conn.execute(
            "SELECT * FROM materials WHERE lecture_id = ? ORDER BY id DESC",
            (lecture_id,),
        ).fetchall()
        data["materials"] = [_serialize_material(m) for m in mats]
        tasks = conn.execute(
            """
            SELECT t.*, c.name AS course_name, c.color AS course_color
            FROM tasks t
            LEFT JOIN courses c ON c.id = t.course_id
            WHERE t.lecture_id = ?
            ORDER BY t.done ASC, t.due_at IS NULL, t.due_at ASC, t.id DESC
            """,
            (lecture_id,),
        ).fetchall()
        data["tasks"] = [dict(t) for t in tasks]
        return data
    finally:
        conn.close()


@app.put("/api/lectures/{lecture_id}")
def update_lecture(lecture_id: int, body: LectureUpdateIn):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课次不存在")

        payload = body.model_dump(exclude_unset=True)
        new_title = payload["title"] if "title" in payload else row["title"]
        new_start_at = row["start_at"]
        new_source = row["start_source"]
        new_course_id = row["course_id"]

        if "start_at" in payload:
            raw_sa = (payload["start_at"] or "").strip()
            if raw_sa:
                try:
                    dt = datetime.fromisoformat(raw_sa)
                    new_start_at = dt.replace(microsecond=0).isoformat()
                except ValueError as exc:
                    raise HTTPException(400, f"start_at 格式错误: {raw_sa}") from exc
                new_source = "manual"
            else:
                new_start_at = None
                new_source = "manual"

        if "course_id" in payload:
            new_course_id = payload["course_id"]
        elif "start_at" in payload and new_start_at:
            settings = load_settings()
            matched = match_course(
                datetime.fromisoformat(new_start_at),
                row["duration_sec"],
                _all_slots(conn),
                settings.get("semester_start"),
                int(settings.get("match_tolerance_min") or 15),
            )
            new_course_id = matched[0] if matched else None

        conn.execute(
            """
            UPDATE lectures
            SET course_id = ?, title = ?, start_at = ?, start_source = ?
            WHERE id = ?
            """,
            (new_course_id, new_title, new_start_at, new_source, lecture_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        return _serialize_lecture(conn, updated)
    finally:
        conn.close()


@app.delete("/api/lectures/{lecture_id}")
def delete_lecture(lecture_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT audio_path, transcript_path FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课次不存在")
        conn.execute("DELETE FROM lectures WHERE id = ?", (lecture_id,))
        conn.commit()
        for p_str in (row["audio_path"], row["transcript_path"]):
            if p_str:
                try:
                    Path(p_str).unlink(missing_ok=True)
                except OSError:
                    pass
        seg_dir = audio_segments_dir() / f"lecture_{lecture_id}"
        if seg_dir.exists():
            shutil.rmtree(seg_dir, ignore_errors=True)
        return {"deleted": True}
    finally:
        conn.close()


@app.post("/api/lectures/{lecture_id}/prepare-audio")
def trigger_prepare_audio(lecture_id: int):
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM lectures WHERE id = ?", (lecture_id,)).fetchone() is None:
            raise HTTPException(404, "课次不存在")
    finally:
        conn.close()
    try:
        worker.prepare_lecture_audio(lecture_id)
    except Exception as exc:
        raise HTTPException(400, f"音频切片失败: {exc}") from exc
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        return _serialize_lecture(conn, row)
    finally:
        conn.close()


@app.post("/api/lectures/{lecture_id}/transcribe")
def trigger_transcribe(lecture_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课次不存在")
    finally:
        conn.close()
    worker.submit_transcription(lecture_id)
    return {"lecture_id": lecture_id, "transcript_status": "queued"}


@app.get("/api/lectures/{lecture_id}/audio")
def get_lecture_audio(lecture_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT audio_path, original_name FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "课次不存在")
        p = Path(row["audio_path"])
        if not p.exists():
            raise HTTPException(404, "音频文件不存在")
        return FileResponse(path=str(p), filename=row["original_name"])
    finally:
        conn.close()


# ---------- Materials ----------

@app.post("/api/materials")
def upload_material(
    file: UploadFile = File(...),
    course_id: int = Form(...),
    lecture_id: Optional[int] = Form(default=None),
):
    orig_name = file.filename or "material"
    kind = detect_material_kind(orig_name)
    if kind is None:
        raise HTTPException(400, "仅支持图片 (png/jpg/jpeg/webp/heic)、PPTX 和 PDF 文件")

    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM courses WHERE id = ?", (course_id,)).fetchone() is None:
            raise HTTPException(404, "课程不存在")
        if lecture_id is not None:
            if conn.execute("SELECT 1 FROM lectures WHERE id = ?", (lecture_id,)).fetchone() is None:
                raise HTTPException(404, "课次不存在")

        ext = Path(orig_name).suffix.lower()
        mat_uuid = uuid.uuid4().hex
        raw_dir = materials_dir() / "files"
        raw_dir.mkdir(parents=True, exist_ok=True)
        dest = raw_dir / f"{mat_uuid}{ext}"
        with dest.open("wb") as out:
            shutil.copyfileobj(file.file, out)

        now = now_iso()
        cur = conn.execute(
            """
            INSERT INTO materials (course_id, lecture_id, kind, path, original_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (course_id, lecture_id, kind, str(dest), orig_name, now),
        )
        mat_id = int(cur.lastrowid)

        extracted_text, text_path, images = process_material(mat_id, kind, dest)
        conn.execute(
            """
            UPDATE materials
            SET extracted_text = ?, text_path = ?, images_json = ?
            WHERE id = ?
            """,
            (extracted_text, text_path, json.dumps(images, ensure_ascii=False), mat_id),
        )
        conn.execute(
            "UPDATE courses SET analysis_status = 'pending' WHERE id = ?",
            (course_id,),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM materials WHERE id = ?", (mat_id,)).fetchone()
        return _serialize_material(row)
    finally:
        conn.close()


@app.get("/api/materials/{material_id}/file")
def get_material_file(material_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT path, original_name FROM materials WHERE id = ?", (material_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "资料不存在")
        p = Path(row["path"])
        if not p.exists():
            raise HTTPException(404, "文件不存在")
        return FileResponse(path=str(p), filename=row["original_name"])
    finally:
        conn.close()


@app.delete("/api/materials/{material_id}")
def delete_material(material_id: int):
    conn = get_conn()
    try:
        row = conn.execute("SELECT path FROM materials WHERE id = ?", (material_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "资料不存在")
        conn.execute("DELETE FROM materials WHERE id = ?", (material_id,))
        conn.commit()
        try:
            Path(row["path"]).unlink(missing_ok=True)
        except OSError:
            pass
        mat_sub = materials_dir() / str(material_id)
        if mat_sub.exists():
            shutil.rmtree(mat_sub, ignore_errors=True)
        return {"deleted": True}
    finally:
        conn.close()


# ---------- Tasks & ICS ----------

@app.get("/api/tasks")
def list_tasks(
    course_id: Optional[int] = Query(default=None),
    include_done: int = Query(default=0),
):
    conn = get_conn()
    try:
        sql = """
            SELECT t.*, c.name AS course_name, c.color AS course_color
            FROM tasks t
            LEFT JOIN courses c ON c.id = t.course_id
            WHERE 1=1
        """
        params: list[Any] = []
        if course_id is not None:
            sql += " AND t.course_id = ?"
            params.append(course_id)
        if not include_done:
            sql += " AND t.done = 0"
        sql += " ORDER BY t.done ASC, t.due_at IS NULL ASC, t.due_at ASC, t.id DESC"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/tasks")
def create_task(body: TaskIn):
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM courses WHERE id = ?", (body.course_id,)).fetchone() is None:
            raise HTTPException(404, "课程不存在")
        now = now_iso()
        cur = conn.execute(
            """
            INSERT INTO tasks (
                course_id, lecture_id, title, description, kind,
                due_at, due_text, submission, evidence, confidence,
                done, user_edited, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
            """,
            (
                body.course_id,
                body.lecture_id,
                body.title.strip(),
                body.description,
                body.kind,
                body.due_at or None,
                body.due_text,
                body.submission,
                body.evidence,
                body.confidence,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT t.*, c.name AS course_name, c.color AS course_color
            FROM tasks t LEFT JOIN courses c ON c.id = t.course_id
            WHERE t.id = ?
            """,
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.put("/api/tasks/{task_id}")
def update_task(task_id: int, body: TaskUpdateIn):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "任务不存在")

        payload = body.model_dump(exclude_unset=True)
        fields: list[str] = []
        params: list[Any] = []
        edited_other_field = False

        for col in ("course_id", "title", "description", "kind", "due_at", "due_text", "submission", "evidence"):
            if col in payload:
                val = payload[col]
                if col == "due_at" and val == "":
                    val = None
                fields.append(f"{col} = ?")
                params.append(val)
                edited_other_field = True

        if "done" in payload and payload["done"] is not None:
            fields.append("done = ?")
            params.append(1 if payload["done"] else 0)

        if edited_other_field:
            fields.append("user_edited = 1")

        fields.append("updated_at = ?")
        params.append(now_iso())
        params.append(task_id)

        conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()
        updated = conn.execute(
            """
            SELECT t.*, c.name AS course_name, c.color AS course_color
            FROM tasks t LEFT JOIN courses c ON c.id = t.course_id
            WHERE t.id = ?
            """,
            (task_id,),
        ).fetchone()
        return dict(updated)
    finally:
        conn.close()


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "任务不存在")
        conn.commit()
        return {"deleted": True}
    finally:
        conn.close()


@app.get("/api/tasks.ics")
def export_tasks_ics():
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT t.*, c.name AS course_name
            FROM tasks t
            LEFT JOIN courses c ON c.id = t.course_id
            WHERE t.done = 0 AND t.due_at IS NOT NULL AND t.due_at != ''
            ORDER BY t.due_at ASC
            """
        ).fetchall()
        ics_text = build_tasks_ics([dict(r) for r in rows])
        return Response(
            content=ics_text,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tasks.ics"'},
        )
    finally:
        conn.close()


# ---------- Antigravity Prompts Helper ----------

@app.get("/api/prompts")
def get_prompt(
    lecture_id: Optional[int] = Query(default=None),
    course_id: Optional[int] = Query(default=None),
    kind: Optional[str] = Query(default=None),
    path: Optional[str] = Query(default=None),
):
    conn = get_conn()
    try:
        if lecture_id is not None:
            lec = conn.execute(
                """
                SELECT l.id, l.start_at, l.original_name, c.name AS course_name
                FROM lectures l LEFT JOIN courses c ON c.id = l.course_id
                WHERE l.id = ?
                """,
                (lecture_id,),
            ).fetchone()
            if lec is None:
                raise HTTPException(404, "课次不存在")
            label_parts = []
            if lec["course_name"]:
                label_parts.append(lec["course_name"])
            if lec["start_at"]:
                label_parts.append(lec["start_at"][:10])
            elif lec["original_name"]:
                label_parts.append(lec["original_name"])
            suffix = f"（{' '.join(label_parts)}）" if label_parts else ""
            return {"prompt": f"请使用 course-assistant 技能分析课次 #{lecture_id}{suffix}。"}

        if course_id is not None:
            c = conn.execute("SELECT id, name FROM courses WHERE id = ?", (course_id,)).fetchone()
            if c is None:
                raise HTTPException(404, "课程不存在")
            return {"prompt": f"请使用 course-assistant 技能分析课程 #{course_id}（{c['name']}）的资料。"}

        if kind == "schedule":
            if path:
                return {"prompt": f"请使用 course-assistant 技能导入课程表截图 {path}。"}
            return {"prompt": "请使用 course-assistant 技能导入待处理的课程表截图。"}

        return {"prompt": "请使用 course-assistant 技能分析所有待处理的课次。"}
    finally:
        conn.close()


# ---------- Static Frontend ----------

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
