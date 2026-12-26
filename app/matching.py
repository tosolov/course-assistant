from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Optional


def parse_weeks(text: Optional[str]) -> list[int]:
    """Parse week expressions like '1-16', '1-8,10,12-16', '1-16单', '1-16双' into sorted unique week numbers."""
    if not text:
        return []
    s = text.strip()
    if not s:
        return []
    s = s.replace("，", ",").replace("、", ",").replace("～", "-").replace("~", "-").replace("至", "-")

    # Split by comma so each segment can carry its own odd/even indicator or inherit global hint
    global_parity: Optional[str] = None
    if not "," in s:
        if "单" in s:
            global_parity = "odd"
        elif "双" in s:
            global_parity = "even"

    weeks: set[int] = set()
    for raw_part in s.split(","):
        part = raw_part.strip()
        if not part:
            continue
        parity = global_parity
        if "单" in part:
            parity = "odd"
        elif "双" in part:
            parity = "even"

        cleaned = re.sub(r"[周单双()\（\）\s]", "", part)
        if not cleaned:
            continue
        m_range = re.match(r"^(\d+)-(\d+)$", cleaned)
        if m_range:
            start_w, end_w = int(m_range.group(1)), int(m_range.group(2))
            if start_w > end_w:
                start_w, end_w = end_w, start_w
            for w in range(start_w, end_w + 1):
                if parity == "odd" and w % 2 == 0:
                    continue
                if parity == "even" and w % 2 == 1:
                    continue
                weeks.add(w)
            continue
        m_single = re.match(r"^(\d+)$", cleaned)
        if m_single:
            w = int(m_single.group(1))
            if parity == "odd" and w % 2 == 0:
                continue
            if parity == "even" and w % 2 == 1:
                continue
            weeks.add(w)
            continue
        # Fallback: extract any numbers inside part
        nums = [int(x) for x in re.findall(r"\d+", cleaned)]
        if len(nums) == 2 and "-" in cleaned:
            a, b = min(nums), max(nums)
            for w in range(a, b + 1):
                if parity == "odd" and w % 2 == 0:
                    continue
                if parity == "even" and w % 2 == 1:
                    continue
                weeks.add(w)
        else:
            for w in nums:
                weeks.add(w)

    return sorted(weeks)


def _to_date(val: str | date | datetime) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return date.fromisoformat(val[:10])


def monday_of(val: str | date | datetime) -> date:
    d = _to_date(val)
    return d - timedelta(days=d.isoweekday() - 1)


def week_of(d: str | date | datetime, semester_start: Optional[str | date]) -> Optional[int]:
    if not semester_start:
        return None
    target = _to_date(d)
    first_mon = monday_of(semester_start)
    return (target - first_mon).days // 7 + 1


def _parse_hhmm(val: str) -> time:
    hh, mm = val.strip().split(":")[:2]
    return time(int(hh), int(mm))


def _slot_weeks(slot: dict[str, Any]) -> list[int]:
    w = slot.get("weeks")
    if isinstance(w, list):
        return [int(x) for x in w]
    if isinstance(w, str):
        try:
            parsed = json.loads(w)
            if isinstance(parsed, list):
                return [int(x) for x in parsed]
        except json.JSONDecodeError:
            return parse_weeks(w)
    return []


def match_course(
    start: Optional[datetime],
    duration_sec: Optional[float],
    slots: list[dict[str, Any]],
    semester_start: Optional[str | date],
    tolerance_min: int = 15,
) -> Optional[tuple[int, int]]:
    """Return (course_id, slot_id) of the best matching course slot, or None."""
    if start is None or not slots:
        return None

    weekday = start.isoweekday()
    cur_week = week_of(start.date(), semester_start)
    dur = float(duration_sec) if duration_sec and duration_sec > 0 else 0.0
    rec_start = start
    rec_end = start + timedelta(seconds=dur)
    tol = timedelta(minutes=tolerance_min)

    best_overlap: float = -1.0
    best_dist: Optional[float] = None
    best_pair: Optional[tuple[int, int]] = None

    for slot in slots:
        if int(slot["weekday"]) != weekday:
            continue
        weeks = _slot_weeks(slot)
        if weeks and cur_week is not None and cur_week not in weeks:
            continue

        try:
            s_t = _parse_hhmm(slot["start_time"])
            e_t = _parse_hhmm(slot["end_time"])
        except Exception:
            continue

        slot_start = datetime.combine(start.date(), s_t)
        slot_end = datetime.combine(start.date(), e_t)
        if slot_end <= slot_start:
            continue
        ext_start = slot_start - tol

        # Check overlap with [ext_start, slot_end] or [slot_start, slot_end]
        ov_start = max(rec_start, slot_start)
        ov_end = min(rec_end, slot_end)
        overlap = max(0.0, (ov_end - ov_start).total_seconds())

        in_extended = ext_start <= rec_start <= slot_end
        if overlap == 0.0 and not in_extended:
            continue

        # Tie-breaker: closer rec_start to slot_start
        dist = abs((rec_start - slot_start).total_seconds())
        if overlap > best_overlap or (
            overlap == best_overlap and (best_dist is None or dist < best_dist)
        ):
            best_overlap = overlap
            best_dist = dist
            best_pair = (int(slot["course_id"]), int(slot["id"]))

    return best_pair
