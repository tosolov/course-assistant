from __future__ import annotations

import io
import wave
from pathlib import Path


def _make_wav_bytes(duration_sec: float = 1.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_sec * sample_rate))
    return buf.getvalue()


def test_api_upload_match_prompts_tasks_ics_and_settings(client):
    # 1. Settings defaults to audio mode, auto_transcribe=False, segment_minutes=15, no api_key
    r = client.get("/api/settings")
    assert r.status_code == 200
    s = r.json()
    assert "api_key" not in s
    assert s["analysis_mode"] == "audio"
    assert s["auto_transcribe"] is False
    assert s["segment_minutes"] == 15

    # Update semester_start
    r = client.put(
        "/api/settings",
        json={"semester_start": "2026-09-07"},
    )
    assert r.status_code == 200
    assert r.json()["semester_start"] == "2026-09-07"

    # 2. Create course with Friday 08:00-09:40 slot
    r = client.post(
        "/api/courses",
        json={
            "name": "大学物理",
            "teacher": "李老师",
            "slots": [
                {
                    "weekday": 5,
                    "start_time": "08:00",
                    "end_time": "09:40",
                    "weeks_text": "1-16",
                }
            ],
        },
    )
    assert r.status_code == 200
    cid = r.json()["id"]

    # 3. Upload wav with filename time 2026-11-27 08:15:30 (Friday, week 12)
    wav_bytes = _make_wav_bytes()
    r = client.post(
        "/api/lectures/upload",
        files=[("files", ("录音 20261127 081530.wav", wav_bytes, "audio/wav"))],
        data={"last_modified_ms": ["1795738530000"]},
    )
    assert r.status_code == 200
    uploaded = r.json()
    assert len(uploaded) == 1
    lec = uploaded[0]
    lid = lec["id"]
    assert lec["start_at"] == "2026-11-27T08:15:30"
    assert lec["start_source"] == "filename"
    assert lec["course_id"] == cid
    assert lec["audio_prep_status"] == "done"
    assert len(lec["audio_segments"]) == 1
    assert Path(lec["audio_segments"][0]["path"]).exists()

    # 4. /api/prompts returns prompt containing lecture id
    r = client.get(f"/api/prompts?lecture_id={lid}")
    assert r.status_code == 200
    assert f"#{lid}" in r.json()["prompt"]

    # 5. Create task and export /api/tasks.ics
    r = client.post(
        "/api/tasks",
        json={
            "course_id": cid,
            "lecture_id": lid,
            "title": "物理实验报告",
            "due_at": "2026-12-04T23:59",
            "due_text": "下周五前",
        },
    )
    assert r.status_code == 200

    r = client.get("/api/tasks.ics")
    assert r.status_code == 200
    assert "BEGIN:VEVENT" in r.text
    assert "物理实验报告" in r.text
