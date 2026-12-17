import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base declarative class for SQLAlchemy 2.0 ORM models."""


class Incident(Base):
    """Normalized Sentry incident with LLM triage output and 1536-dim embedding (Table 2.2)."""

    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sentry_issue_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    project_slug: Mapped[str] = mapped_column(String(128), default="default", nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    stack_trace: Mapped[str] = mapped_column(Text, nullable=False)
    stack_frames: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    environment: Mapped[str] = mapped_column(String(64), default="production", nullable=False)
    release: Mapped[str | None] = mapped_column(String(128), nullable=True)
    n_users: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    severity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    hybrid_similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    root_cause_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_component: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recommended_actions: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="Ingested", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    task_mappings: Mapped[list["TaskMapping"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )


class TaskMapping(Base):
    """Link between a Sentry incident and an Asana task (Table 2.2)."""

    __tablename__ = "task_mappings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    asana_task_gid: Mapped[str] = mapped_column(String(128), nullable=False)
    assignee_email: Mapped[str] = mapped_column(String(255), nullable=False)
    sync_status: Mapped[str] = mapped_column(String(32), default="synced", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    incident: Mapped[Incident] = relationship(back_populates="task_mappings")


class RoutingRule(Base):
    """Configurable ownership rules, backups, and per-module thresholds (Table 2.4)."""

    __tablename__ = "routing_rules"
    __table_args__ = (
        UniqueConstraint("project_slug", "component_pattern", name="uq_routing_project_pattern"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_slug: Mapped[str] = mapped_column(String(128), nullable=False)
    component_pattern: Mapped[str] = mapped_column(Text, nullable=False)
    default_assignee: Mapped[str] = mapped_column(String(255), nullable=False)
    backup_assignee: Mapped[str] = mapped_column(String(255), nullable=False)
    confidence_threshold: Mapped[float] = mapped_column(Float, default=0.80, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
