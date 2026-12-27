from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import mapped_column as column
from .models import Base, utcnow


class Usage(Base):
    __tablename__ = "ai_usage_ledger"
    __table_args__ = (UniqueConstraint("run_id", "step_no"),)
    id = column(String(64), primary_key=True)
    org_id = column(String(128), nullable=False)
    task_id = column(ForeignKey("tasks.id"), nullable=False, index=True)
    revision_id = column(ForeignKey("task_revisions.id"), nullable=False)
    run_id = column(ForeignKey("task_runs.id"), nullable=False)
    step_no = column(Integer, nullable=False)
    executor_mode = column(String(32), nullable=False)
    role_profile = column(String(32), nullable=False)
    model_id = column(String(128), nullable=False)
    isolation_mode = column(String(32), nullable=False)
    input_tokens = column(Integer, default=0, nullable=False)
    output_tokens = column(Integer, default=0, nullable=False)
    cost_usd = column(Numeric(12, 6), nullable=False)
    cost_estimated = column(Boolean, nullable=False)
    status = column(String(32), nullable=False)
    error_code = column(String(64))
    duration_ms = column(Integer)
    sanitized_trace_steps = column(JSON, nullable=False)
    created_at = column(DateTime(timezone=True), default=utcnow, nullable=False)
