import hmac
import json
import logging
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, Response
from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.asana_client import AsanaClient
from app.clients.calamari_client import CalamariClient
from app.clients.sentry_client import SentryClient
from app.config import Settings, get_settings
from app.db.models import Incident, RoutingRule, TaskMapping
from app.db.session import AsyncSessionLocal, check_db_health, get_db_session
from app.schemas.triage import (
    HealthResponse,
    IncidentOut,
    RoutingRuleCreate,
    RoutingRuleOut,
    RoutingRuleUpdate,
    SanitizedEvent,
    WebhookAcceptedResponse,
)
from app.services.pipeline import TriagePipeline
from app.services.webhook_gateway import WebhookGateway

logger = logging.getLogger("triage")
router = APIRouter()


async def _run_triage_background(event: SanitizedEvent, settings: Settings) -> None:
    """Execute TriagePipeline inside a dedicated background DB session."""
    async with AsyncSessionLocal() as session:
        openai_client = AsyncOpenAI(api_key=settings.openai_api_key or "missing-key")
        asana_client = AsanaClient(
            access_token=settings.asana_access_token,
            project_gid=settings.asana_project_gid,
            base_url=settings.asana_base_url,
            hitl_tag_name=settings.asana_hitl_tag_name,
            timeout_seconds=settings.http_timeout_seconds,
            max_retries=settings.http_max_retries,
        )
        calamari_client = CalamariClient(
            api_key=settings.calamari_api_key,
            base_url=settings.calamari_base_url,
            timeout_seconds=settings.http_timeout_seconds,
            max_retries=settings.http_max_retries,
        )
        pipeline = TriagePipeline(
            settings=settings,
            db_session=session,
            openai_client=openai_client,
            asana_client=asana_client,
            calamari_client=calamari_client,
        )
        try:
            await pipeline.run(event)
        except Exception as exc:
            logger.error(
                "background_triage_failed",
                extra={
                    "structured": {
                        "event": "background_triage_failed",
                        "event_id": event.event_id,
                        "error": str(exc),
                    }
                },
            )


@router.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Verify service availability and PostgreSQL connectivity (Table 2.3)."""
    db_ok = await check_db_health()
    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        database="connected" if db_ok else "unreachable",
        version=settings.app_version,
    )


@router.post(
    "/api/v1/webhooks/sentry",
    response_model=WebhookAcceptedResponse,
    status_code=200,
    tags=["Webhooks"],
)
async def receive_sentry_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    sentry_hook_signature: str | None = Header(default=None, alias="Sentry-Hook-Signature"),
    settings: Settings = Depends(get_settings),
) -> WebhookAcceptedResponse:
    """Verify HMAC-SHA256 signature, mask PII, enqueue background triage, respond immediately."""
    raw_body = await request.body()
    gateway = WebhookGateway(
        sentry_secret=settings.sentry_client_secret,
        top_k_frames=settings.top_k_frames,
    )
    if not gateway.verify_hmac(raw_body, sentry_hook_signature):
        logger.warning(
            "invalid_sentry_signature",
            extra={"structured": {"event": "invalid_sentry_signature"}},
        )
        raise HTTPException(status_code=401, detail="Invalid Sentry HMAC signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        logger.error(
            "malformed_sentry_json",
            extra={"structured": {"event": "malformed_sentry_json", "error": str(exc)}},
        )
        raise HTTPException(status_code=400, detail="Malformed JSON payload") from exc

    sanitized_event = gateway.build_sanitized_event(payload)
    background_tasks.add_task(_run_triage_background, sanitized_event, settings)

    logger.info(
        "webhook_accepted",
        extra={
            "structured": {
                "event": "webhook_accepted",
                "event_id": sanitized_event.event_id,
                "sentry_issue_id": sanitized_event.sentry_issue_id,
                "project_slug": sanitized_event.project_slug,
            }
        },
    )
    return WebhookAcceptedResponse(
        status="accepted",
        event_id=sanitized_event.event_id,
        sentry_issue_id=sanitized_event.sentry_issue_id,
    )


@router.post("/api/v1/webhooks/asana", status_code=200, tags=["Webhooks"])
async def receive_asana_webhook(
    request: Request,
    response: Response,
    x_hook_secret: str | None = Header(default=None, alias="X-Hook-Secret"),
    x_hook_signature: str | None = Header(default=None, alias="X-Hook-Signature"),
    db_session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Handle Asana webhook handshake and bidirectional task completion -> Sentry resolve."""
    # Asana initial handshake echoes X-Hook-Secret header
    if x_hook_secret is not None:
        response.headers["X-Hook-Secret"] = x_hook_secret
        return {"status": "handshake_ok"}

    raw_body = await request.body()
    if settings.asana_webhook_secret and x_hook_signature:
        expected = hmac.new(
            settings.asana_webhook_secret.encode("utf-8"),
            raw_body,
            "sha256",
        ).hexdigest()
        if not hmac.compare_digest(expected, x_hook_signature.strip().lower()):
            raise HTTPException(status_code=401, detail="Invalid Asana webhook signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON payload") from exc

    completed_gids = AsanaClient.extract_completed_task_gids(payload)
    resolved_issues: list[str] = []

    sentry_client = SentryClient(
        api_token=settings.sentry_api_token,
        base_url=settings.sentry_base_url,
        timeout_seconds=settings.http_timeout_seconds,
        max_retries=settings.http_max_retries,
    )

    for gid in completed_gids:
        stmt = (
            select(Incident, TaskMapping)
            .join(TaskMapping, TaskMapping.incident_id == Incident.id)
            .where(TaskMapping.asana_task_gid == gid)
        )
        rows = (await db_session.execute(stmt)).all()
        for incident, mapping in rows:
            if await sentry_client.resolve_issue(incident.sentry_issue_id):
                incident.status = "Resolved"
                mapping.sync_status = "resolved"
                resolved_issues.append(incident.sentry_issue_id)

    if resolved_issues:
        await db_session.commit()

    return {"status": "ok", "resolved_sentry_issues": resolved_issues}


@router.get("/api/v1/incidents", response_model=list[IncidentOut], tags=["Incidents"])
async def list_incidents(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[Incident]:
    """List processed incidents and triage decisions (Table 2.3)."""
    stmt = select(Incident).order_by(Incident.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Incident.status == status)
    if category:
        stmt = stmt.where(Incident.category == category)
    result = await db_session.execute(stmt)
    return list(result.scalars().all())


@router.get("/api/v1/incidents/{incident_id}", response_model=IncidentOut, tags=["Incidents"])
async def get_incident(
    incident_id: UUID,
    db_session: AsyncSession = Depends(get_db_session),
) -> Incident:
    """Retrieve details of a single processed incident."""
    incident = await db_session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.get("/api/v1/routing-rules", response_model=list[RoutingRuleOut], tags=["Routing Rules"])
async def list_routing_rules(
    db_session: AsyncSession = Depends(get_db_session),
) -> list[RoutingRule]:
    """List all routing rules configured in routing_rules table (UC6, Table 2.4)."""
    stmt = select(RoutingRule).order_by(RoutingRule.project_slug, RoutingRule.component_pattern)
    result = await db_session.execute(stmt)
    return list(result.scalars().all())


@router.post(
    "/api/v1/routing-rules",
    response_model=RoutingRuleOut,
    status_code=201,
    tags=["Routing Rules"],
)
async def create_routing_rule(
    body: RoutingRuleCreate,
    db_session: AsyncSession = Depends(get_db_session),
) -> RoutingRule:
    """Create a new component routing rule."""
    rule = RoutingRule(**body.model_dump())
    db_session.add(rule)
    await db_session.commit()
    await db_session.refresh(rule)
    return rule


@router.put("/api/v1/routing-rules/{rule_id}", response_model=RoutingRuleOut, tags=["Routing Rules"])
async def update_routing_rule(
    rule_id: UUID,
    body: RoutingRuleUpdate,
    db_session: AsyncSession = Depends(get_db_session),
) -> RoutingRule:
    """Update an existing routing rule."""
    rule = await db_session.get(RoutingRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Routing rule not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db_session.commit()
    await db_session.refresh(rule)
    return rule


@router.delete("/api/v1/routing-rules/{rule_id}", status_code=204, tags=["Routing Rules"])
async def delete_routing_rule(
    rule_id: UUID,
    db_session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete a routing rule."""
    rule = await db_session.get(RoutingRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Routing rule not found")
    await db_session.delete(rule)
    await db_session.commit()
    return Response(status_code=204)
