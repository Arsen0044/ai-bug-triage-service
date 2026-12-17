"""Mathematical model implementations from Section 2.2 of the thesis (Formulas 2.1–2.5)."""

import math
from collections.abc import Sequence


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Formula (2.1): Cosine similarity S_cos(e_new, e_i) between two embedding vectors."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def jaccard_frames(frames_a: set[str], frames_b: set[str]) -> float:
    """Jaccard similarity coefficient for normalized stack-trace frame signature sets."""
    if not frames_a and not frames_b:
        return 0.0
    union = frames_a | frames_b
    if not union:
        return 0.0
    return len(frames_a & frames_b) / len(union)


def hybrid_similarity(
    s_cos: float,
    frames_a: set[str],
    frames_b: set[str],
    alpha: float = 0.70,
) -> float:
    """Formula (2.2): Hybrid similarity S_hybrid = alpha * S_cos + (1 - alpha) * Jaccard."""
    j_sim = jaccard_frames(frames_a, frames_b)
    return round(alpha * s_cos + (1.0 - alpha) * j_sim, 6)


def priority_score(
    s_llm: float,
    n_users: int,
    environment: str,
    w1: float = 0.50,
    w2: float = 0.30,
    w3: float = 0.20,
) -> float:
    """Formula (2.3): Integral priority score P(e) in [0, 1].

    P(e) = w1 * s_llm + w2 * min(1, log10(1 + n_users) / 3) + w3 * I_prod
    """
    user_term = min(1.0, math.log10(1 + max(0, n_users)) / 3.0)
    is_prod = 1.0 if environment.strip().lower() in {"prod", "production"} else 0.0
    score = w1 * max(0.0, min(1.0, s_llm)) + w2 * user_term + w3 * is_prod
    return round(max(0.0, min(1.0, score)), 6)


def priority_label(score: float) -> str:
    """Map integral priority score P(e) to human-readable priority tier."""
    if score >= 0.85:
        return "Critical"
    if score >= 0.70:
        return "High"
    if score >= 0.45:
        return "Medium"
    return "Low"


def confidence_gate(
    c_model: float,
    a_owner: float,
    beta: float = 0.65,
) -> float:
    """Formula (2.4): Integral confidence C(e) = beta * c_model + (1 - beta) * a_owner."""
    c_clamped = max(0.0, min(1.0, c_model))
    a_clamped = max(0.0, min(1.0, a_owner))
    return round(beta * c_clamped + (1.0 - beta) * a_clamped, 6)


def expected_triage_time_savings(
    t_manual: float,
    t_auto: float,
    t_hitl: float,
    gamma_autonomous: float,
    delta_dedup: float,
) -> float:
    """Formula (2.5): Expected triage time reduction Delta T_triage (minutes)."""
    residual = (1.0 - delta_dedup) * (
        gamma_autonomous * t_auto + (1.0 - gamma_autonomous) * t_hitl
    )
    return round(t_manual - residual, 4)
