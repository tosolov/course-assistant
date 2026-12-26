from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_PERIOD_TIMES: list[dict[str, Any]] = [
    {"index": 1, "start": "08:00", "end": "08:45"},
    {"index": 2, "start": "08:55", "end": "09:40"},
    {"index": 3, "start": "10:00", "end": "10:45"},
    {"index": 4, "start": "10:55", "end": "11:40"},
    {"index": 5, "start": "14:00", "end": "14:45"},
    {"index": 6, "start": "14:55", "end": "15:40"},
    {"index": 7, "start": "16:00", "end": "16:45"},
    {"index": 8, "start": "16:55", "end": "17:40"},
    {"index": 9, "start": "19:00", "end": "19:45"},
    {"index": 10, "start": "19:55", "end": "20:40"},
    {"index": 11, "start": "20:50", "end": "21:35"},
    {"index": 12, "start": "21:45", "end": "22:30"},
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "semester_start": None,
    "period_times": DEFAULT_PERIOD_TIMES,
    "match_tolerance_min": 15,
    "analysis_mode": "audio",
    "segment_minutes": 15,
    "whisper_model": "small",
    "whisper_device": "auto",
    "auto_transcribe": False,
    "hf_endpoint": "",
}


def get_data_dir() -> Path:
    env_dir = os.environ.get("COURSE_ASSISTANT_DATA")
    if env_dir:
        return Path(env_dir)
    return BASE_DIR / "data"


def get_subdir(name: str) -> Path:
    p = get_data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def audio_original_dir() -> Path:
    return get_subdir("audio/original")


def audio_segments_dir() -> Path:
    return get_subdir("audio/segments")


def transcripts_dir() -> Path:
    return get_subdir("transcripts")


def materials_dir() -> Path:
    return get_subdir("materials")


def inbox_dir() -> Path:
    return get_subdir("inbox")


def analysis_inbox_dir() -> Path:
    return get_subdir("analysis_inbox")


def db_path() -> Path:
    d = get_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "course_assistant.db"


def settings_path() -> Path:
    d = get_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "settings.json"


def ensure_dirs() -> None:
    get_data_dir().mkdir(parents=True, exist_ok=True)
    audio_original_dir()
    audio_segments_dir()
    transcripts_dir()
    materials_dir()
    inbox_dir()
    analysis_inbox_dir()


def load_settings() -> dict[str, Any]:
    ensure_dirs()
    sp = settings_path()
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    if sp.exists():
        try:
            raw = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in merged:
                        merged[k] = v
        except (OSError, json.JSONDecodeError):
            pass
    return merged


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    current = load_settings()
    for k, v in updates.items():
        if k in DEFAULT_SETTINGS:
            current[k] = v
    sp = settings_path()
    sp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current
