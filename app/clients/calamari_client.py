import asyncio
import logging
from datetime import date
from typing import Any

import httpx

logger = logging.getLogger("triage")


class CalamariClient:
    """Async client for Calamari Time Off REST API (absence/vacation checks)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://company.calamari.io/api",
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    async def is_on_vacation(self, email: str, check_date: date | None = None) -> bool:
        """Return True if employee is absent/on leave on check_date (defaults to today)."""
        if not self.api_key:
            return False

        target_date = (check_date or date.today()).isoformat()
        url = f"{self.base_url}/leave/v1/requests/find"
        payload: dict[str, Any] = {
            "employee": email,
            "from": target_date,
            "to": target_date,
        }

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.post(
                        url,
                        auth=("calamari", self.api_key),
                        json=payload,
                    )
                if response.status_code in (429, 503) and attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                response.raise_for_status()
                requests_data = response.json()
                if isinstance(requests_data, list):
                    return any(
                        str(req.get("status", "")).upper() in {"ACCEPTED", "APPROVED"}
                        for req in requests_data
                    )
                return False
            except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                logger.warning(
                    "calamari_check_failed",
                    extra={
                        "structured": {
                            "event": "calamari_check_failed",
                            "employee": email,
                            "error": str(exc),
                            "attempt": attempt,
                        }
                    },
                )
                if attempt < self.max_retries and isinstance(exc, httpx.TimeoutException):
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                return False
        return False

    async def pick_assignee(
        self,
        default_assignee: str,
        backup_assignee: str,
        fallback_team_lead: str,
    ) -> tuple[str, float]:
        """Select available assignee and return (email, a_owner coefficient).

        a_owner (Formula 2.4):
          - 1.0: exact routing rule match and default assignee available in Calamari
          - 0.5: default assignee on vacation, backup assignee selected
          - 0.0: neither available, fallback to Team Lead
        """
        if not await self.is_on_vacation(default_assignee):
            return default_assignee, 1.0
        if backup_assignee and not await self.is_on_vacation(backup_assignee):
            return backup_assignee, 0.5
        return fallback_team_lead, 0.0
