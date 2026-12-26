from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


DUE_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")


# ---------- AI / CLI Analysis Schemas ----------

class ScheduleSlot(BaseModel):
    name: str
    teacher: Optional[str] = None
    location: Optional[str] = None
    weekday: int = Field(ge=1, le=7)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    start_period: Optional[int] = None
    end_period: Optional[int] = None
    weeks: list[int] = Field(default_factory=list)
    weeks_text: Optional[str] = None


class ScheduleResult(BaseModel):
    courses: list[ScheduleSlot] = Field(default_factory=list)


class TaskItem(BaseModel):
    title: str
    description: str = ""
    kind: Literal["assignment", "exam", "quiz", "presentation", "reading", "other"] = "assignment"
    due_at: Optional[str] = None
    due_text: str = ""
    submission: Optional[str] = None
    existing_task_id: Optional[int] = None
    evidence: str = ""
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)

    @field_validator("due_at")
    @classmethod
    def validate_due_at(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if not DUE_AT_RE.match(v):
            raise ValueError("due_at 必须为 YYYY-MM-DDTHH:MM 格式或 null")
        return v[:16]


class ExamInfo(BaseModel):
    format: Optional[str] = None
    time: Optional[str] = None
    scope: Optional[str] = None
    notes: Optional[str] = None


class GradingItem(BaseModel):
    component: str
    weight_percent: Optional[float] = None
    notes: Optional[str] = None


class LectureAnalysis(BaseModel):
    title: str = ""
    summary_md: str = ""
    key_points: list[str] = Field(default_factory=list)
    tasks: list[TaskItem] = Field(default_factory=list)
    exam_info: Optional[ExamInfo] = None
    grading_mentioned: bool = False
    grading: list[GradingItem] = Field(default_factory=list)
    announcements: list[str] = Field(default_factory=list)


# ---------- API Request Schemas ----------

class PeriodTimeIn(BaseModel):
    index: int = Field(ge=1)
    start: str
    end: str


class SettingsIn(BaseModel):
    semester_start: Optional[str] = None
    period_times: Optional[list[PeriodTimeIn]] = None
    match_tolerance_min: Optional[int] = Field(default=None, ge=0, le=120)
    analysis_mode: Optional[Literal["audio", "transcript"]] = None
    segment_minutes: Optional[int] = Field(default=None, ge=1, le=60)
    whisper_model: Optional[str] = None
    whisper_device: Optional[Literal["auto", "cuda", "cpu"]] = None
    auto_transcribe: Optional[bool] = None
    hf_endpoint: Optional[str] = None


class SlotIn(BaseModel):
    weekday: int = Field(ge=1, le=7)
    start_time: str
    end_time: str
    weeks: list[int] = Field(default_factory=list)
    weeks_text: str = ""
    location: str = ""


class CourseIn(BaseModel):
    name: str
    teacher: str = ""
    location: str = ""
    color: str = "#3b82f6"
    note: str = ""
    slots: list[SlotIn] = Field(default_factory=list)


class CourseUpdateIn(BaseModel):
    name: Optional[str] = None
    teacher: Optional[str] = None
    location: Optional[str] = None
    color: Optional[str] = None
    note: Optional[str] = None
    grading: Optional[list[GradingItem]] = None
    exam_info: Optional[ExamInfo] = None


class ScheduleImportIn(BaseModel):
    mode: Literal["replace", "merge"] = "merge"
    courses: list[ScheduleSlot] = Field(default_factory=list)


class LectureUpdateIn(BaseModel):
    course_id: Optional[int] = None
    title: Optional[str] = None
    start_at: Optional[str] = None


class TaskIn(BaseModel):
    course_id: int
    lecture_id: Optional[int] = None
    title: str
    description: str = ""
    kind: Literal["assignment", "exam", "quiz", "presentation", "reading", "other"] = "assignment"
    due_at: Optional[str] = None
    due_text: str = ""
    submission: str = ""
    evidence: str = ""
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class TaskUpdateIn(BaseModel):
    course_id: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    kind: Optional[Literal["assignment", "exam", "quiz", "presentation", "reading", "other"]] = None
    due_at: Optional[str] = None
    due_text: Optional[str] = None
    submission: Optional[str] = None
    evidence: Optional[str] = None
    done: Optional[bool] = None
