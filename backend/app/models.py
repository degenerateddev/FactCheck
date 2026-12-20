from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class Job(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    url: str
    platform: str
    status: str = "queued"  # queued|downloading|transcribing|extracting|done|error
    progress: str = ""
    # Last pipeline step that finished successfully ("" | download | transcribe | extract).
    # A retry resumes after it, so finished work (audio, transcript) is never redone.
    step: str = ""
    step_progress: Optional[float] = None  # 0..1 within the running step, if known
    error: Optional[str] = None
    title: Optional[str] = None
    uploader: Optional[str] = None
    description: Optional[str] = None
    duration: Optional[float] = None
    language: Optional[str] = None
    audio_path: Optional[str] = None
    extraction_model: Optional[str] = None
    transcription_model: Optional[str] = None  # Whisper model; None = config default
    created_at: datetime = Field(default_factory=now)


class Segment(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    start: float
    end: float
    speaker: Optional[str] = None
    text: str


class Claim(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    text: str
    speaker: Optional[str] = None
    timestamp: Optional[float] = None
    quote: str = ""
    context: str = ""  # what was being discussed and what the speaker meant
    checkable: bool = True
    category: str = "other"  # claim type: statistic, quote, history, ...
    topics: list[str] = Field(default_factory=list, sa_column=Column(JSON))  # politics, science, conspiracy, ...
    hidden: bool = False


class Check(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    claim_id: int = Field(foreign_key="claim.id", index=True)
    model: str  # "provider/model"
    status: str = "pending"  # pending|running|done|error
    progress: str = ""
    verdict: Optional[str] = None
    confidence: Optional[float] = None
    reasoning: Optional[str] = None
    queries: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    sources: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    error: Optional[str] = None
    # Speaker's "lawyer" + final ruling, started by hand for false/mixed verdicts (see pipeline/defense.py)
    defense: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=now)


class ChatMessage(SQLModel, table=True):
    """Follow-up conversation about one check, answered by the check's own model."""
    id: Optional[int] = Field(default=None, primary_key=True)
    check_id: int = Field(foreign_key="check.id", index=True)
    role: str  # user | assistant
    content: str
    created_at: datetime = Field(default_factory=now)


class Setting(SQLModel, table=True):
    """User-editable settings stored in the DB (prompts, source policy). Absent key = built-in default."""
    key: str = Field(primary_key=True)
    value: Any = Field(sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=now)


class SourceRule(SQLModel, table=True):
    """User-maintained source reliability list (e.g. propaganda spreaders). Overrides the built-in list."""
    domain: str = Field(primary_key=True)
    tier: str  # high | unknown | low
    reason: str = ""
    created_at: datetime = Field(default_factory=now)


class UsedSource(SQLModel, table=True):
    """Every site that finished checks used as evidence. Kept when the checks or jobs are deleted."""
    domain: str = Field(primary_key=True)
    kind: str  # web | factcheck, as last seen (fact-checks are trusted by default)
    checks: int = 1  # number of checks that used it
