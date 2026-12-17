"""Tests for mathematical models (Formulas 2.1–2.5) and hybrid deduplication (TC4)."""

import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.deduplicator import VectorDeduplicator
from app.services.math_models import (
    confidence_gate,
    cosine_similarity,
    expected_triage_time_savings,
    hybrid_similarity,
    jaccard_frames,
    priority_label,
    priority_score,
)


def test_cosine_similarity_identical_and_orthogonal() -> None:
    assert math.isclose(cosine_similarity([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]), 1.0, rel_tol=1e-6)
    assert math.isclose(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, abs_tol=1e-6)
    assert cosine_similarity([], []) == 0.0


def test_jaccard_frames() -> None:
    f1 = {"a.py:f1", "b.py:f2", "c.py:f3"}
    f2 = {"a.py:f1", "b.py:f2", "d.py:f4"}
    assert math.isclose(jaccard_frames(f1, f2), 0.5, rel_tol=1e-6)
    assert jaccard_frames(set(), set()) == 0.0


def test_thesis_numerical_example_section_2_2() -> None:
    """Verify exact numerical example from Section 2.2 of the thesis."""
    # Formula (2.2): 0.7 * 0.84 + 0.3 * 0.72 = 0.804 < 0.88
    assert math.isclose(0.70 * 0.84 + 0.30 * 0.72, 0.804, rel_tol=1e-6)

    # Formula (2.3): P(e) = 0.5 * 0.85 + 0.3 * min(1, log10(46)/3) + 0.2 * 1 ≈ 0.791
    p = priority_score(s_llm=0.85, n_users=45, environment="production")
    assert 0.78 <= p <= 0.80
    assert priority_label(p) == "High"

    # Formula (2.4): C(e) = 0.65 * 0.92 + 0.35 * 1.0 = 0.948 >= 0.80
    c = confidence_gate(c_model=0.92, a_owner=1.0, beta=0.65)
    assert math.isclose(c, 0.948, rel_tol=1e-6)

    # Formula (2.5): Expected triage time savings
    saved = expected_triage_time_savings(
        t_manual=18.50,
        t_auto=0.12,
        t_hitl=1.50,
        gamma_autonomous=0.85,
        delta_dedup=0.387,
    )
    assert saved > 18.0


def test_hybrid_similarity_threshold_behavior() -> None:
    frames_a = {"payments/stripe.py:charge", "payments/order.py:submit"}
    frames_b = {"payments/stripe.py:charge", "payments/order.py:submit"}
    score = hybrid_similarity(0.84, frames_a, frames_b, alpha=0.70)
    assert math.isclose(score, 0.888, rel_tol=1e-6)


@pytest.mark.asyncio
async def test_tc4_vector_deduplicator_detects_semantic_duplicate() -> None:
    """TC4: High hybrid similarity (S_hybrid >= 0.88) returns existing Asana task GID."""
    existing_incident = SimpleNamespace(
        id=uuid4(),
        embedding=[0.9, 0.1, 0.0],
        stack_frames=["payments/stripe_adapter.py:charge_customer", "payments/checkout.py:pay"],
    )
    existing_mapping = SimpleNamespace(asana_task_gid="asana-gid-4900")

    mock_session = AsyncMock()
    mock_incident_result = MagicMock()
    mock_incident_result.scalars.return_value.all.return_value = [existing_incident]
    mock_mapping_result = MagicMock()
    mock_mapping_result.scalar_one_or_none.return_value = existing_mapping
    mock_session.execute.side_effect = [mock_incident_result, mock_mapping_result]

    mock_openai = AsyncMock()
    dedup = VectorDeduplicator(
        db_session=mock_session,
        openai_client=mock_openai,
        alpha=0.70,
        theta=0.88,
    )
    matched, asana_gid, s_hyb, _ = await dedup.find_duplicate(
        title="TimeoutError",
        stack_trace="trace",
        frames=["payments/stripe_adapter.py:charge_customer", "payments/checkout.py:pay"],
        embedding=[0.9, 0.1, 0.0],
    )
    assert matched is existing_incident
    assert asana_gid == "asana-gid-4900"
    assert s_hyb >= 0.88
