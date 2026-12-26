from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def _ics_escape(val: str) -> str:
    return (
        (val or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _format_dt_local(iso_str: str) -> str:
    dt = datetime.fromisoformat(iso_str)
    return dt.strftime("%Y%m%dT%H%M%S")


def build_tasks_ics(tasks: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Course Assistant//Tasks//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")

    for t in tasks:
        if int(t.get("done") or 0) == 1:
            continue
        due_at = t.get("due_at")
        if not due_at:
            continue
        try:
            dt_end = datetime.fromisoformat(due_at)
        except ValueError:
            continue
        dt_start = dt_end - timedelta(minutes=30)

        course_name = t.get("course_name") or ""
        summary = f"[{course_name}] {t.get('title', '')}" if course_name else str(t.get("title", ""))
        desc_parts: list[str] = []
        if t.get("description"):
            desc_parts.append(str(t["description"]))
        if t.get("submission"):
            desc_parts.append(f"提交方式: {t['submission']}")
        if t.get("due_text"):
            desc_parts.append(f"原话时间: {t['due_text']}")

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:course-assistant-task-{t['id']}@local",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{dt_start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND:{dt_end.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(chr(10).join(desc_parts))}",
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape(summary)}",
                "TRIGGER:-P1D",
                "END:VALARM",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
