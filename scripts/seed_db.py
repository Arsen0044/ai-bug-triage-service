"""Seed PostgreSQL routing_rules table with default rules from Table 2.4."""

import asyncio
import logging

from sqlalchemy import select

from app.db.models import RoutingRule
from app.db.session import AsyncSessionLocal, init_db

logger = logging.getLogger("triage")

DEFAULT_RULES = [
    {
        "project_slug": "billing-core",
        "component_pattern": "payments/*, stripe/*",
        "default_assignee": "o.koval@company.com",
        "backup_assignee": "d.melnyk@company.com",
        "confidence_threshold": 0.85,
    },
    {
        "project_slug": "auth-service",
        "component_pattern": "oauth/*, jwt/*",
        "default_assignee": "i.shevchuk@company.com",
        "backup_assignee": "o.koval@company.com",
        "confidence_threshold": 0.90,
    },
    {
        "project_slug": "web-frontend",
        "component_pattern": "src/checkout/*",
        "default_assignee": "a.bondar@company.com",
        "backup_assignee": "m.tkach@company.com",
        "confidence_threshold": 0.75,
    },
    {
        "project_slug": "analytics-etl",
        "component_pattern": "pipelines/sync/*",
        "default_assignee": "d.melnyk@company.com",
        "backup_assignee": "i.shevchuk@company.com",
        "confidence_threshold": 0.80,
    },
]


async def seed() -> None:
    await init_db()
    async with AsyncSessionLocal() as session:
        inserted = 0
        for item in DEFAULT_RULES:
            stmt = select(RoutingRule).where(
                RoutingRule.project_slug == item["project_slug"],
                RoutingRule.component_pattern == item["component_pattern"],
            )
            exists = (await session.execute(stmt)).scalar_one_or_none()
            if exists is None:
                session.add(RoutingRule(**item, is_active=True))
                inserted += 1
        await session.commit()
        print(f"Seed complete: {inserted} new routing rules inserted.")


if __name__ == "__main__":
    asyncio.run(seed())
