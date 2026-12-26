from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import av
import numpy as np

FILENAME_TIME_RE = re.compile(
    r"(20\d{2})[-_.年]?(0[1-9]|1[0-2])[-_.月]?(0[1-9]|[12]\d|3[01])日?"
    r"[ _\-T]*([01]\d|2[0-3])[-_.:时]?([0-5]\d)(?:[-_.:分]?([0-5]\d))?"
)


def parse_time_from_filename(name: str) -> Optional[datetime]:
    """Parse recording start datetime from filename. Returns naive local datetime or None."""
    if not name:
        return None
    for m in FILENAME_TIME_RE.finditer(name):
        year = int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3))
        hour = int(m.group(4))
        minute = int(m.group(5))
        second = int(m.group(6)) if m.group(6) is not None else 0
        try:
            return datetime(year, month, day, hour, minute, second)
        except ValueError:
            continue
    return None


def _parse_creation_time(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    val = raw.strip()
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    if dt.year < 2000:
        return None
    return dt.replace(microsecond=0)


def probe(path: str | Path) -> tuple[Optional[float], Optional[datetime]]:
    """Read duration (seconds) and creation_time (naive local datetime) via PyAV."""
    try:
        with av.open(str(path)) as container:
            duration_sec: Optional[float] = None
            if container.duration and av.time_base:
                duration_sec = float(container.duration) / float(av.time_base)
            elif container.streams.audio:
                s = container.streams.audio[0]
                if s.duration and s.time_base:
                    duration_sec = float(s.duration * s.time_base)

            ct_raw = container.metadata.get("creation_time")
            if not ct_raw and container.streams:
                ct_raw = container.streams[0].metadata.get("creation_time")
            creation_time = _parse_creation_time(ct_raw)
            return duration_sec, creation_time
    except Exception:
        return None, None


def detect_start(
    original_name: str,
    path: str | Path,
    last_modified_ms: Optional[int] = None,
) -> tuple[Optional[datetime], Optional[str], Optional[float]]:
    """Detect start time with priority: filename -> metadata creation_time -> (last_modified - duration)."""
    duration_sec, creation_time = probe(path)

    dt = parse_time_from_filename(original_name)
    if dt is not None:
        return dt, "filename", duration_sec

    if creation_time is not None:
        return creation_time, "metadata", duration_sec

    if last_modified_ms is not None:
        try:
            mtime_dt = datetime.fromtimestamp(float(last_modified_ms) / 1000.0)
            if duration_sec is not None and duration_sec > 0:
                mtime_dt = mtime_dt - timedelta(seconds=duration_sec)
            return mtime_dt.replace(microsecond=0), "mtime", duration_sec
        except (OSError, ValueError, OverflowError):
            pass

    return None, None, duration_sec


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def prepare_audio_segments(
    src_path: str | Path,
    out_dir: str | Path,
    segment_minutes: int = 15,
    segment_seconds: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Compress and split audio into mono 16kHz 32kbps MP3 segments using PyAV."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    for old in target_dir.glob("part_*.mp3"):
        try:
            old.unlink()
        except OSError:
            pass

    sample_rate = 16000
    sec_per_seg = int(segment_seconds) if segment_seconds is not None else max(1, int(segment_minutes)) * 60
    seg_samples = max(sample_rate, sec_per_seg * sample_rate)
    min_tail_samples = int(0.2 * sample_rate)

    resampler = av.audio.resampler.AudioResampler(format="s16p", layout="mono", rate=sample_rate)
    segments: list[dict[str, Any]] = []

    def _write_segment(idx: int, start_sample: int, pcm: np.ndarray) -> dict[str, Any]:
        start_sec = round(start_sample / sample_rate, 2)
        end_sec = round((start_sample + len(pcm)) / sample_rate, 2)
        start_m = int(start_sec // 60)
        end_m = max(start_m, int(round(end_sec / 60)))
        seg_path = target_dir / f"part_{idx:02d}_{start_m:02d}m_{end_m:02d}m.mp3"
        with av.open(str(seg_path), mode="w", format="mp3") as out:
            stream = out.add_stream("libmp3lame", rate=sample_rate, layout="mono")
            stream.bit_rate = 32000
            pts = 0
            for offset in range(0, len(pcm), sample_rate):
                chunk = pcm[offset : offset + sample_rate]
                frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16p", layout="mono")
                frame.sample_rate = sample_rate
                frame.pts = pts
                pts += len(chunk)
                for pkt in stream.encode(frame):
                    out.mux(pkt)
            for pkt in stream.encode(None):
                out.mux(pkt)
        return {
            "index": idx,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "label": f"{_fmt_mmss(start_sec)}-{_fmt_mmss(end_sec)}",
            "path": str(seg_path),
        }

    buf_chunks: list[np.ndarray] = []
    buf_len = 0
    total_written_samples = 0

    def _consume_buffer(flush_all: bool = False) -> None:
        nonlocal buf_chunks, buf_len, total_written_samples
        while buf_len >= seg_samples:
            combined = np.concatenate(buf_chunks)
            seg_pcm = combined[:seg_samples]
            rem = combined[seg_samples:]
            idx = len(segments) + 1
            segments.append(_write_segment(idx, total_written_samples, seg_pcm))
            total_written_samples += len(seg_pcm)
            buf_chunks = [rem] if len(rem) > 0 else []
            buf_len = len(rem)

        if flush_all and buf_len > 0:
            if len(segments) > 0 and buf_len < min_tail_samples:
                return
            combined = np.concatenate(buf_chunks)
            idx = len(segments) + 1
            segments.append(_write_segment(idx, total_written_samples, combined))
            total_written_samples += len(combined)
            buf_chunks = []
            buf_len = 0

    with av.open(str(src_path), mode="r") as container:
        if not container.streams.audio:
            raise ValueError("音频文件中没有有效音轨")
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                arr = rf.to_ndarray().reshape(-1).astype(np.int16, copy=False)
                if len(arr) > 0:
                    buf_chunks.append(arr)
                    buf_len += len(arr)
            if buf_len >= seg_samples:
                _consume_buffer(flush_all=False)
        for rf in resampler.resample(None):
            arr = rf.to_ndarray().reshape(-1).astype(np.int16, copy=False)
            if len(arr) > 0:
                buf_chunks.append(arr)
                buf_len += len(arr)

    _consume_buffer(flush_all=True)
    if not segments:
        raise ValueError("音频文件为空，未能生成音频切片")
    return segments
