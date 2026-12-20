from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

from .config import get_config

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        db_path = Path(get_config()["data_dir"]) / "factcheck.db"
        _engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        from . import models  # noqa: F401  (register tables)

        SQLModel.metadata.create_all(_engine)
        _migrate(_engine)
    return _engine


# Columns added after the first release: (table, column, SQL type). create_all() never alters existing tables.
_ADDED_COLUMNS = [("job", "step", "VARCHAR NOT NULL DEFAULT ''"), ("job", "step_progress", "FLOAT"),
                  ("job", "transcription_model", "VARCHAR"),
                  ("claim", "topics", "JSON NOT NULL DEFAULT '[]'"), ("claim", "context", "VARCHAR NOT NULL DEFAULT ''"),
                  ("check", "defense", "JSON")]


def _migrate(engine):
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, col, sql_type in _ADDED_COLUMNS:
            if col not in {c["name"] for c in insp.get_columns(table)}:
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {col} {sql_type}'))
                if (table, col) == ("job", "step"):  # infer progress of jobs created before step tracking
                    conn.execute(text("UPDATE job SET step = 'download' WHERE audio_path IS NOT NULL"))
                    conn.execute(text("UPDATE job SET step = 'transcribe' WHERE id IN (SELECT job_id FROM segment)"))
                    conn.execute(text("UPDATE job SET step = 'extract' WHERE status = 'done'"))
                if (table, col) == ("claim", "topics"):  # best-effort topics for claims extracted before tagging
                    conn.execute(text("""UPDATE claim SET topics = CASE lower(category)
                        WHEN 'politics' THEN '["politics"]' WHEN 'law' THEN '["politics"]'
                        WHEN 'science' THEN '["science"]' WHEN 'health' THEN '["science"]'
                        WHEN 'economy' THEN '["economy"]' ELSE '[]' END"""))


def session() -> Session:
    return Session(get_engine(), expire_on_commit=False)
