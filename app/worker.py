from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.audio import prepare_audio_segments
from app.config import audio_segments_dir, load_settings, transcripts_dir
from app.db import get_conn
from app.transcribe import transcribe_with_info

_EXECUTOR = ThreadPoolExecutor(max_workers=1)


def prepare_lecture_audio(lecture_id: int) -> list[dict[str, Any]]:
    """Synchronously compress & split lecture audio into MP3 segments and update DB."""
    conn = get_conn()
    try:
        lec = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if lec is None:
            raise ValueError(f"课次 #{lecture_id} 不存在")
        audio_path = lec["audio_path"]
        conn.execute(
            """
            UPDATE lectures
            SET audio_prep_status = 'running',
                audio_prep_error = ''
            WHERE id = ?
            """,
            (lecture_id,),
        )
        conn.commit()
    finally:
        conn.close()

    settings = load_settings()
    seg_min = int(settings.get("segment_minutes") or 15)
    out_dir = audio_segments_dir() / f"lecture_{lecture_id}"

    try:
        segments = prepare_audio_segments(audio_path, out_dir, segment_minutes=seg_min)
        c = get_conn()
        try:
            c.execute(
                """
                UPDATE lectures
                SET audio_prep_status = 'done',
                    audio_prep_error = '',
                    audio_segments_json = ?
                WHERE id = ?
                """,
                (json.dumps(segments, ensure_ascii=False), lecture_id),
            )
            c.commit()
        finally:
            c.close()
        return segments
    except Exception as exc:
        err_msg = str(exc)[:2000]
        c = get_conn()
        try:
            c.execute(
                """
                UPDATE lectures
                SET audio_prep_status = 'error',
                    audio_prep_error = ?
                WHERE id = ?
                """,
                (err_msg, lecture_id),
            )
            c.commit()
        finally:
            c.close()
        raise


def run_transcription(lecture_id: int) -> str:
    """Synchronously transcribe a lecture audio file and update DB. Returns transcript path."""
    conn = get_conn()
    try:
        lec = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        if lec is None:
            raise ValueError(f"课次 #{lecture_id} 不存在")
        audio_path = lec["audio_path"]
        duration_sec = lec["duration_sec"]
        conn.execute(
            """
            UPDATE lectures
            SET transcript_status = 'running',
                transcript_progress = 0.0,
                transcript_error = ''
            WHERE id = ?
            """,
            (lecture_id,),
        )
        conn.commit()
    finally:
        conn.close()

    last_reported = -0.05

    def _on_progress(frac: float) -> None:
        nonlocal last_reported
        if frac - last_reported < 0.05 and frac < 1.0:
            return
        last_reported = frac
        c = get_conn()
        try:
            c.execute(
                "UPDATE lectures SET transcript_progress = ? WHERE id = ?",
                (round(float(frac), 3), lecture_id),
            )
            c.commit()
        finally:
            c.close()

    try:
        text, _used_device = transcribe_with_info(
            audio_path=audio_path,
            duration_sec=duration_sec,
            progress_cb=_on_progress,
        )
        out_path = transcripts_dir() / f"lecture_{lecture_id}.txt"
        out_path.write_text(text, encoding="utf-8")

        c = get_conn()
        try:
            c.execute(
                """
                UPDATE lectures
                SET transcript_status = 'done',
                    transcript_progress = 1.0,
                    transcript_path = ?,
                    transcript_error = '',
                    analysis_status = CASE
                        WHEN analyzed_at IS NULL THEN 'pending'
                        ELSE analysis_status
                    END
                WHERE id = ?
                """,
                (str(out_path), lecture_id),
            )
            c.commit()
        finally:
            c.close()
        return str(out_path)
    except Exception as exc:
        err_msg = str(exc)[:2000]
        c = get_conn()
        try:
            c.execute(
                """
                UPDATE lectures
                SET transcript_status = 'error',
                    transcript_error = ?
                WHERE id = ?
                """,
                (err_msg, lecture_id),
            )
            c.commit()
        finally:
            c.close()
        raise


def submit_transcription(lecture_id: int) -> None:
    conn = get_conn()
    try:
        conn.execute(
            """
            UPDATE lectures
            SET transcript_status = 'queued',
                transcript_progress = 0.0,
                transcript_error = ''
            WHERE id = ?
            """,
            (lecture_id,),
        )
        conn.commit()
    finally:
        conn.close()

    def _job():
        try:
            run_transcription(lecture_id)
        except Exception:
            pass

    _EXECUTOR.submit(_job)
