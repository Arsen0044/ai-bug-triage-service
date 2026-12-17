import asyncio
import logging

import httpx

logger = logging.getLogger("triage")


class SentryClient:
    """Async client for Sentry REST API (bidirectional resolution sync)."""

    def __init__(
        self,
        api_token: str,
        base_url: str = "https://sentry.io/api/0",
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
    ) -> None:
        self.api_token = api_token
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    async def resolve_issue(self, issue_id: str) -> bool:
        """Mark a Sentry issue as resolved when its linked Asana task is completed."""
        if not self.api_token:
            logger.info(
                "sentry_mock_issue_resolved",
                extra={
                    "structured": {
                        "event": "sentry_mock_issue_resolved",
                        "sentry_issue_id": issue_id,
                    }
                },
            )
            return True

        url = f"{self.base_url}/issues/{issue_id}/"
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        payload = {"status": "resolved"}

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.put(url, headers=headers, json=payload)
                if response.status_code in (429, 503) and attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                response.raise_for_status()
                logger.info(
                    "sentry_issue_resolved",
                    extra={
                        "structured": {
                            "event": "sentry_issue_resolved",
                            "sentry_issue_id": issue_id,
                        }
                    },
                )
                return True
            except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                logger.error(
                    "sentry_resolve_failed",
                    extra={
                        "structured": {
                            "event": "sentry_resolve_failed",
                            "sentry_issue_id": issue_id,
                            "error": str(exc),
                        }
                    },
                )
                if attempt < self.max_retries and isinstance(exc, httpx.TimeoutException):
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                return False
        return False
