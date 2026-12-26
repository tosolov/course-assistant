from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Optional

import av
import numpy as np

from app.config import load_settings

_MODEL_LOCK = threading.Lock()
_CACHED_KEY: Optional[tuple[str, str, str, str]] = None
_CACHED_MODEL = None

INITIAL_PROMPT = "以下是一节大学课程的课堂录音，请使用简体中文并加标点。"


def _decode_audio_16k(audio_path: str | Path) -> np.ndarray:
    """Decode any audio file into mono 16kHz float32 numpy array via PyAV (av>=11 compatible)."""
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    with av.open(str(audio_path), mode="r") as container:
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                chunks.append(rf.to_ndarray().reshape(-1))
        for rf in resampler.resample(None):
            chunks.append(rf.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"[{h}:{m:02d}:{s:02d}]"
    return f"[{m:02d}:{s:02d}]"


class MissingWhisperError(RuntimeError):
    """Raised when optional faster-whisper package is not installed."""


def _get_model(model_name: str, device: str, compute_type: str, hf_endpoint: str):
    global _CACHED_KEY, _CACHED_MODEL
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise MissingWhisperError(
            "未安装可选的本地转写依赖 faster-whisper，请先运行: python -m pip install -r requirements-whisper.txt"
        ) from exc

    key = (model_name, device, compute_type, hf_endpoint)
    with _MODEL_LOCK:
        if _CACHED_MODEL is not None and _CACHED_KEY == key:
            return _CACHED_MODEL
        if hf_endpoint:
            os.environ["HF_ENDPOINT"] = hf_endpoint
        _CACHED_MODEL = None
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
        _CACHED_KEY = key
        _CACHED_MODEL = model
        return model


def _run_once(
    audio_input: str | Path | np.ndarray,
    model_name: str,
    device: str,
    compute_type: str,
    hf_endpoint: str,
    duration_sec: Optional[float],
    progress_cb: Optional[Callable[[float], None]],
) -> str:
    model = _get_model(model_name, device, compute_type, hf_endpoint)
    segments, info = model.transcribe(
        audio_input if isinstance(audio_input, np.ndarray) else str(audio_input),
        language="zh",
        vad_filter=True,
        beam_size=5,
        initial_prompt=INITIAL_PROMPT,
    )
    dur = duration_sec or getattr(info, "duration", None) or 0.0

    paragraphs: list[str] = []
    cur_start: Optional[float] = None
    cur_end: float = 0.0
    cur_parts: list[str] = []
    cur_len = 0

    for seg in segments:
        txt = (seg.text or "").strip()
        if dur > 0 and progress_cb is not None:
            progress_cb(min(0.99, max(0.0, float(seg.end) / float(dur))))
        if not txt:
            continue

        if cur_start is None:
            cur_start = float(seg.start)
            cur_end = float(seg.end)
            cur_parts = [txt]
            cur_len = len(txt)
        elif (float(seg.start) - cur_end) > 2.0 or cur_len > 200:
            paragraphs.append(f"{_format_ts(cur_start)} {''.join(cur_parts)}")
            cur_start = float(seg.start)
            cur_end = float(seg.end)
            cur_parts = [txt]
            cur_len = len(txt)
        else:
            cur_parts.append(txt)
            cur_end = float(seg.end)
            cur_len += len(txt)

    if cur_start is not None and cur_parts:
        paragraphs.append(f"{_format_ts(cur_start)} {''.join(cur_parts)}")

    if progress_cb is not None:
        progress_cb(1.0)
    return "\n\n".join(paragraphs)


def transcribe_with_info(
    audio_path: str | Path,
    duration_sec: Optional[float] = None,
    progress_cb: Optional[Callable[[float], None]] = None,
    model_name: Optional[str] = None,
    device: Optional[str] = None,
    hf_endpoint: Optional[str] = None,
) -> tuple[str, str]:
    """Transcribe audio file to paragraph-formatted Chinese text. Returns (text, used_device)."""
    settings = load_settings()
    m_name = model_name or settings.get("whisper_model") or "small"
    dev_pref = device or settings.get("whisper_device") or "auto"
    hf = hf_endpoint if hf_endpoint is not None else (settings.get("hf_endpoint") or "")
    hf = hf.strip()
    audio_input = _decode_audio_16k(audio_path)

    if dev_pref == "cpu":
        text = _run_once(audio_input, m_name, "cpu", "int8", hf, duration_sec, progress_cb)
        return text, "cpu"

    if dev_pref == "cuda":
        text = _run_once(audio_input, m_name, "cuda", "float16", hf, duration_sec, progress_cb)
        return text, "cuda"

    # auto: try cuda/float16, fall back to cpu/int8 on any error
    try:
        text = _run_once(audio_input, m_name, "cuda", "float16", hf, duration_sec, progress_cb)
        return text, "cuda"
    except MissingWhisperError:
        raise
    except Exception:
        if progress_cb is not None:
            progress_cb(0.0)
        text = _run_once(audio_input, m_name, "cpu", "int8", hf, duration_sec, progress_cb)
        return text, "cpu"


def transcribe_file(
    audio_path: str | Path,
    duration_sec: Optional[float] = None,
    progress_cb: Optional[Callable[[float], None]] = None,
    model_name: Optional[str] = None,
    device: Optional[str] = None,
    hf_endpoint: Optional[str] = None,
) -> str:
    text, _ = transcribe_with_info(
        audio_path=audio_path,
        duration_sec=duration_sec,
        progress_cb=progress_cb,
        model_name=model_name,
        device=device,
        hf_endpoint=hf_endpoint,
    )
    return text
