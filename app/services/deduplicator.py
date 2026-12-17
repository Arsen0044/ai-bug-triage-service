"""Hybrid vector + stack-trace deduplication using OpenAI Embeddings and PostgreSQL/pgvector."""

import logging

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Incident, TaskMapping
from app.services.math_models import cosine_similarity, hybrid_similarity

logger = logging.getLogger("triage")


class VectorDeduplicator:
    """Computes OpenAI embeddings and detects semantic duplicates via hybrid similarity S_hybrid."""

    def __init__(
        self,
        db_session: AsyncSession,
        openai_client: AsyncOpenAI,
        embedding_model: str = "text-embedding-3-small",
        alpha: float = 0.70,
        theta: float = 0.88,
        top_k: int = 5,
    ) -> None:
        self.db_session = db_session
        self.openai_client = openai_client
        self.embedding_model = embedding_model
        self.alpha = alpha
        self.theta = theta
        self.top_k = top_k

    async def get_embedding(self, text: str) -> list[float]:
        """Generate a 1536-dimensional embedding vector via OpenAI Embeddings API."""
        response = await self.openai_client.embeddings.create(
            model=self.embedding_model,
            input=text[:8000],
        )
        return response.data[0].embedding

    async def find_duplicate(
        self,
        title: str,
        stack_trace: str,
        frames: list[str],
        embedding: list[float] | None = None,
    ) -> tuple[Incident | None, str | None, float, list[float]]:
        """Search top-K nearest incidents in pgvector and evaluate S_hybrid >= theta.

        Returns: (matched_incident, asana_task_gid, best_s_hybrid, query_embedding)
        """
        query_text = f"{title}\n{stack_trace}"
        query_embedding = embedding if embedding is not None else await self.get_embedding(query_text)

        stmt = (
            select(Incident)
            .where(Incident.embedding.is_not(None))
            .order_by(Incident.embedding.cosine_distance(query_embedding))
            .limit(self.top_k)
        )
        result = await self.db_session.execute(stmt)
        candidates = list(result.scalars().all())

        new_frames = set(frames)
        best_incident: Incident | None = None
        best_score = 0.0

        for candidate in candidates:
            if candidate.embedding is None:
                continue
            s_cos = cosine_similarity(query_embedding, list(candidate.embedding))
            cand_frames = set(candidate.stack_frames or [])
            s_hyb = hybrid_similarity(s_cos, new_frames, cand_frames, alpha=self.alpha)
            if s_hyb > best_score:
                best_score = s_hyb
                best_incident = candidate

        if best_incident is not None and best_score >= self.theta:
            mapping_stmt = (
                select(TaskMapping)
                .where(TaskMapping.incident_id == best_incident.id)
                .order_by(TaskMapping.created_at.desc())
                .limit(1)
            )
            mapping_result = await self.db_session.execute(mapping_stmt)
            mapping = mapping_result.scalar_one_or_none()
            asana_gid = mapping.asana_task_gid if mapping else None

            logger.info(
                "duplicate_detected",
                extra={
                    "structured": {
                        "event": "duplicate_detected",
                        "matched_incident_id": str(best_incident.id),
                        "asana_task_gid": asana_gid,
                        "s_hybrid": best_score,
                        "theta": self.theta,
                    }
                },
            )
            return best_incident, asana_gid, best_score, query_embedding

        return None, None, best_score, query_embedding
