"""Integration tests for TriagePipeline, Calamari vacation fallback, and HITL gate (TC5–TC7)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.clients.calamari_client import CalamariClient
from app.schemas.triage import SanitizedEvent, TriageDecision
from app.services.pipeline import TriagePipeline


def _make_event() -> SanitizedEvent:
    return SanitizedEvent(
        event_id="evt-5001",
        sentry_issue_id="5001",
        project_slug="billing-core",
        title="TimeoutError in Stripe checkout",
        environment="production",
        release="billing-core@2.14.3",
        n_users=45,
        stack_trace="payments/stripe_adapter.py:charge_customer",
        stack_frames=["payments/stripe_adapter.py:charge_customer"],
    )


def _mock_db_no_existing_no_dup(rule=None) -> AsyncMock:
    session = AsyncMock()
    session.add = MagicMock()
    existing_res = MagicMock()
    existing_res.scalar_one_or_none.return_value = None
    rules_res = MagicMock()
    rules_res.scalars.return_value.all.return_value = [rule] if rule else []
    session.execute.side_effect = [existing_res, rules_res]
    return session


@pytest.mark.asyncio
async def test_tc5_auto_create_and_assign_high_confidence(test_settings) -> None:
    """TC5: C(e) >= tau auto-assigns task directly to matched owner without HITL tag."""
    rule = SimpleNamespace(
        project_slug="billing-core",
        component_pattern="payments/*, stripe/*",
        default_assignee="o.koval@company.com",
        backup_assignee="d.melnyk@company.com",
        confidence_threshold=0.85,
        is_active=True,
    )
    session = _mock_db_no_existing_no_dup(rule=rule)
    asana = AsyncMock()
    asana.create_task.return_value = "asana-gid-5001"
    calamari = AsyncMock()
    calamari.pick_assignee.return_value = ("o.koval@company.com", 1.0)

    pipeline = TriagePipeline(test_settings, session, AsyncMock(), asana, calamari)
    pipeline.deduplicator.find_duplicate = AsyncMock(return_value=(None, None, 0.42, [0.1] * 3))
    pipeline.classify_llm = AsyncMock(
        return_value=(
            TriageDecision(
                category="Backend",
                severity="high",
                severity_score=0.85,
                root_cause_summary="Перевищено ліміт пулу з'єднань до БД під час платежу Stripe.",
                suggested_component="payments/stripe_adapter.py",
                confidence=0.92,
                recommended_actions=["Перевірити pool_size у SQLAlchemy"],
            ),
            1400,
        )
    )

    result = await pipeline.run(_make_event())
    assert result["status"] == "TaskCreated"
    assert result["hitl"] is False
    assert result["assignee_email"] == "o.koval@company.com"
    assert result["confidence"] == pytest.approx(0.948, rel=1e-3)
    asana.create_task.assert_awaited_once()
    assert asana.create_task.call_args.kwargs["needs_manual_review"] is False


@pytest.mark.asyncio
async def test_tc6_calamari_vacation_selects_backup_assignee() -> None:
    """TC6: When default owner is on vacation in Calamari, backup owner is picked with a_owner=0.5."""
    client = CalamariClient(api_key="key")
    client.is_on_vacation = AsyncMock(side_effect=[True, False])

    email, a_owner = await client.pick_assignee(
        default_assignee="o.koval@company.com",
        backup_assignee="d.melnyk@company.com",
        fallback_team_lead="lead@company.com",
    )
    assert email == "d.melnyk@company.com"
    assert a_owner == 0.5


@pytest.mark.asyncio
async def test_tc7_low_confidence_routes_to_hitl_team_lead(test_settings) -> None:
    """TC7: C(e) < tau creates task with [HITL: Перевірити] assigned to Team Lead."""
    session = _mock_db_no_existing_no_dup(rule=None)
    asana = AsyncMock()
    asana.create_task.return_value = "asana-gid-hitl"
    calamari = AsyncMock()

    pipeline = TriagePipeline(test_settings, session, AsyncMock(), asana, calamari)
    pipeline.deduplicator.find_duplicate = AsyncMock(return_value=(None, None, 0.25, [0.1] * 3))
    pipeline.classify_llm = AsyncMock(
        return_value=(
            TriageDecision(
                category="Infrastructure",
                severity="medium",
                severity_score=0.55,
                root_cause_summary="Неоднозначний мережевий тайм-аут між сервісами.",
                suggested_component="infra/gateway",
                confidence=0.60,
                recommended_actions=["Перевірити логи балансувальника"],
            ),
            1200,
        )
    )

    result = await pipeline.run(_make_event())
    assert result["status"] == "PendingReview"
    assert result["hitl"] is True
    assert result["assignee_email"] == test_settings.asana_team_lead_email
    assert asana.create_task.call_args.kwargs["needs_manual_review"] is True


@pytest.mark.asyncio
async def test_graceful_degradation_when_openai_unavailable(test_settings) -> None:
    """NFR2: On OpenAI failure, pipeline degrades gracefully to HITL review instead of crashing."""
    session = _mock_db_no_existing_no_dup(rule=None)
    asana = AsyncMock()
    asana.create_task.return_value = "asana-gid-fallback"
    calamari = AsyncMock()

    pipeline = TriagePipeline(test_settings, session, AsyncMock(), asana, calamari)
    pipeline.deduplicator.find_duplicate = AsyncMock(side_effect=RuntimeError("OpenAI 503"))
    pipeline.classify_llm = AsyncMock(side_effect=RuntimeError("OpenAI timeout"))

    result = await pipeline.run(_make_event())
    assert result["status"] == "PendingReview"
    assert result["hitl"] is True
    asana.create_task.assert_awaited_once()
