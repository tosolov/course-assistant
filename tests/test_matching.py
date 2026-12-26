from __future__ import annotations

from datetime import date, datetime

from app.matching import match_course, parse_weeks, week_of


def test_parse_weeks_variants():
    assert parse_weeks("1-4") == [1, 2, 3, 4]
    assert parse_weeks("1-3,5,7-8周") == [1, 2, 3, 5, 7, 8]
    assert parse_weeks("1-8单") == [1, 3, 5, 7]
    assert parse_weeks("1-8(双)") == [2, 4, 6, 8]
    assert parse_weeks("1-4，6-7") == [1, 2, 3, 4, 6, 7]
    assert parse_weeks("") == []


def test_week_of():
    # 2026-09-07 is Monday (week 1), 2026-11-27 is Friday of week 12
    assert week_of(date(2026, 11, 27), "2026-09-07") == 12
    assert week_of(date(2026, 9, 9), "2026-09-07") == 1
    assert week_of(date(2026, 11, 27), None) is None


def test_match_course_basic_odd_even_tolerance_and_overlap():
    slots = [
        {
            "id": 1,
            "course_id": 10,
            "weekday": 5,
            "start_time": "08:00",
            "end_time": "09:40",
            "weeks": list(range(1, 17)),
        },
        {
            "id": 2,
            "course_id": 20,
            "weekday": 5,
            "start_time": "10:00",
            "end_time": "11:40",
            "weeks": [1, 3, 5, 7, 9, 11, 13, 15],  # odd weeks only
        },
        {
            "id": 3,
            "course_id": 30,
            "weekday": 5,
            "start_time": "10:00",
            "end_time": "11:40",
            "weeks": [2, 4, 6, 8, 10, 12, 14, 16],  # even weeks only
        },
    ]

    # 2026-11-27 is Friday (week 12)
    assert match_course(datetime(2026, 11, 27, 8, 15, 30), 2700, slots, "2026-09-07", 15) == (10, 1)

    # Week 12 matches even-week slot (30, 3), not odd-week slot (20, 2)
    assert match_course(datetime(2026, 11, 27, 10, 5, 0), 2700, slots, "2026-09-07", 15) == (30, 3)

    # Starts 07:50 within 15 min tolerance before 08:00
    assert match_course(datetime(2026, 11, 27, 7, 50, 0), 300, slots, "2026-09-07", 15) == (10, 1)

    # Saturday recording matches nothing
    assert match_course(datetime(2026, 11, 28, 8, 15, 0), 2700, slots, "2026-09-07", 15) is None

    # Overlap picks slot with larger overlap: starts 09:30 for 60 min -> 10m in [08:00,09:40], 30m in [10:00,11:40]
    assert match_course(datetime(2026, 11, 27, 9, 30, 0), 3600, slots, "2026-09-07", 15) == (30, 3)
