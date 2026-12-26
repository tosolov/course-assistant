from __future__ import annotations

import wave
from datetime import datetime
from pathlib import Path

import pytest

from app.audio import detect_start, parse_time_from_filename, prepare_audio_segments, probe


@pytest.mark.parametrize(
    "name, expected",
    [
        ("录音 20261127 081530.m4a", datetime(2026, 11, 27, 8, 15, 30)),
        ("Recording_20261127_081530.mp3", datetime(2026, 11, 27, 8, 15, 30)),
        ("2026-11-27 08.15.30.m4a", datetime(2026, 11, 27, 8, 15, 30)),
        ("20261127081530.wav", datetime(2026, 11, 27, 8, 15, 30)),
        ("新录音 2026年11月27日 08时15分.m4a", datetime(2026, 11, 27, 8, 15, 0)),
        ("New Recording 3.m4a", None),
    ],
)
def test_parse_time_from_filename(name: str, expected: datetime | None):
    assert parse_time_from_filename(name) == expected


def _make_silent_wav(path: Path, duration_sec: float = 2.0, sample_rate: int = 16000) -> Path:
    n_frames = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return path


def test_probe_wav_duration(tmp_path: Path):
    wav_path = _make_silent_wav(tmp_path / "silence.wav", duration_sec=2.0)
    dur, ct = probe(wav_path)
    assert dur is not None
    assert 1.9 <= dur <= 2.1
    assert ct is None


def test_detect_start_priority_and_mtime_fallback(tmp_path: Path):
    wav_path = _make_silent_wav(tmp_path / "silence.wav", duration_sec=2.0)

    dt, src, dur = detect_start("录音 20261127 081530.wav", wav_path, last_modified_ms=1795738530000)
    assert dt == datetime(2026, 11, 27, 8, 15, 30)
    assert src == "filename"
    assert dur is not None and 1.9 <= dur <= 2.1

    base_dt = datetime(2026, 11, 27, 10, 0, 2)
    lm_ms = int(base_dt.timestamp() * 1000)
    dt2, src2, dur2 = detect_start("New Recording 3.wav", wav_path, last_modified_ms=lm_ms)
    assert src2 == "mtime"
    assert dt2 == datetime(2026, 11, 27, 10, 0, 0)
    assert dur2 is not None


def test_prepare_audio_segments(tmp_path: Path):
    wav_path = _make_silent_wav(tmp_path / "long_silence.wav", duration_sec=2.5)
    out1 = tmp_path / "segs_single"
    segs1 = prepare_audio_segments(wav_path, out1, segment_minutes=1)
    assert len(segs1) == 1
    p1 = Path(segs1[0]["path"])
    assert p1.exists() and p1.stat().st_size > 0
    dur1, _ = probe(p1)
    assert dur1 is not None and 2.3 <= dur1 <= 2.7

    out2 = tmp_path / "segs_multi"
    segs2 = prepare_audio_segments(wav_path, out2, segment_seconds=1)
    assert len(segs2) == 3
    for s in segs2:
        sp = Path(s["path"])
        assert sp.exists() and sp.stat().st_size > 0
