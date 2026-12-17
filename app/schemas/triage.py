from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

IncidentCategory = Literal["Backend", "Frontend", "Database", "Infrastructure", "Security"]
IncidentSeverity = Literal["critical", "high", "medium", "low"]
IncidentStatus = Literal[
    "Ingested",
    "Deduplicating",
    "Merged",
    "Triaging",
    "PendingReview",
    "TaskCreated",
    "Resolved",
]


class TriageDecision(BaseModel):
    """Strict Pydantic schema for OpenAI Structured Outputs (Listing 2.1)."""

    category: IncidentCategory
    severity: IncidentSeverity
    severity_score: float = Field(ge=0.0, le=1.0)
    root_cause_summary: str = Field(max_length=600)
    suggested_component: str = Field(max_length=255)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_actions: list[str] = Field(min_length=1, max_length=5)


class SanitizedEvent(BaseModel):
    """Normalized, PII-redacted Sentry event passed to TriagePipeline."""

    event_id: str
    sentry_issue_id: str
    project_slug: str = "default"
    title: str
    environment: str = "production"
    release: str | None = None
    web_url: str | None = None
    n_users: int = Field(default=1, ge=0)
    stack_trace: str
    stack_frames: list[str] = Field(default_factory=list)


class WebhookAcceptedResponse(BaseModel):
    """Immediate HTTP response for accepted Sentry webhooks (< 1 s requirement)."""

    status: str = "accepted"
    event_id: str
    sentry_issue_id: str


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    database: str
    version: str


class TaskMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    asana_task_gid: str
    assignee_email: str
    sync_status: str
    created_at: datetime


class IncidentOut(BaseModel):
    """API representation of a stored incident."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sentry_issue_id: str
    project_slug: str
    title: str
    environment: str
    release: str | None = None
    n_users: int
    category: str | None = None
    severity: str | None = None
    severity_score: float | None = None
    priority_score: float | None = None
    confidence: float | None = None
    hybrid_similarity: float | None = None
    root_cause_summary: str | None = None
    suggested_component: str | None = None
    recommended_actions: list[str] | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class RoutingRuleCreate(BaseModel):
    """Create a new routing rule (Table 2.4)."""

    project_slug: str = Field(min_length=1, max_length=128)
    component_pattern: str = Field(min_length=1, max_length=512)
    default_assignee: str = Field(min_length=3, max_length=255)
    backup_assignee: str = Field(min_length=3, max_length=255)
    confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    is_active: bool = True


class RoutingRuleUpdate(BaseModel):
    """Partial update for a routing rule."""

    component_pattern: str | None = Field(default=None, min_length=1, max_length=512)
    default_assignee: str | None = Field(default=None, min_length=3, max_length=255)
    backup_assignee: str | None = Field(default=None, min_length=3, max_length=255)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    is_active: bool | None = None


class RoutingRuleOut(BaseModel):
    """API representation of a routing rule."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_slug: str
    component_pattern: str
    default_assignee: str
    backup_assignee: str
    confidence_threshold: float
    is_active: bool
