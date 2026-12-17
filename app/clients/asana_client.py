import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger("triage")


class AsanaClient:
    """Async client for Asana REST API with retry policy on HTTP 429/503."""

    def __init__(
        self,
        access_token: str,
        project_gid: str,
        base_url: str = "https://app.asana.com/api/1.0",
        hitl_tag_name: str = "[HITL: Перевірити]",
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
    ) -> None:
        self.access_token = access_token
        self.project_gid = project_gid
        self.base_url = base_url.rstrip("/")
        self.hitl_tag_name = hitl_tag_name
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(self, method: str, path: str, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.request(method, url, headers=self._headers, json=json_body)
                if response.status_code in (429, 503) and attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                response.raise_for_status()
                return response.json()
            except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt < self.max_retries and isinstance(exc, httpx.TimeoutException):
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise
        raise RuntimeError(f"Asana request failed: {last_exc}")

    async def create_task(
        self,
        name: str,
        notes: str,
        assignee_email: str | None = None,
        needs_manual_review: bool = False,
        tag_names: list[str] | None = None,
    ) -> str:
        """Create a structured bug task in Asana and return its GID."""
        if not self.access_token or not self.project_gid:
            logger.warning(
                "asana_mock_task_created",
                extra={
                    "structured": {
                        "event": "asana_mock_task_created",
                        "name": name,
                        "assignee_email": assignee_email,
                        "hitl": needs_manual_review,
                    }
                },
            )
            return "mock-task-gid"

        final_name = f"{self.hitl_tag_name} {name}" if needs_manual_review else name
        payload: dict[str, Any] = {
            "data": {
                "name": final_name,
                "notes": notes,
                "projects": [self.project_gid],
            }
        }
        if assignee_email:
            payload["data"]["assignee"] = assignee_email

        data = await self._request("POST", "/tasks", json_body=payload)
        task_gid: str = data["data"]["gid"]

        logger.info(
            "asana_task_created",
            extra={
                "structured": {
                    "event": "asana_task_created",
                    "asana_task_gid": task_gid,
                    "assignee_email": assignee_email,
                    "hitl": needs_manual_review,
                    "tags": tag_names or ([] if not needs_manual_review else [self.hitl_tag_name]),
                }
            },
        )
        return task_gid

    async def add_comment(self, task_gid: str, text: str) -> None:
        """Add a duplicate-occurrence comment (story) to an existing Asana task."""
        if not self.access_token or task_gid.startswith("mock-"):
            logger.info(
                "asana_mock_comment_added",
                extra={
                    "structured": {
                        "event": "asana_mock_comment_added",
                        "asana_task_gid": task_gid,
                    }
                },
            )
            return

        payload = {"data": {"text": text}}
        await self._request("POST", f"/tasks/{task_gid}/stories", json_body=payload)
        logger.info(
            "asana_comment_added",
            extra={
                "structured": {
                    "event": "asana_comment_added",
                    "asana_task_gid": task_gid,
                }
            },
        )

    @staticmethod
    def extract_completed_task_gids(webhook_payload: dict[str, Any]) -> list[str]:
        """Parse Asana webhook payload and return GIDs of tasks transitioned to completed."""
        completed_gids: list[str] = []
        for event in webhook_payload.get("events", []):
            resource = event.get("resource") or {}
            change = event.get("change") or {}
            if resource.get("resource_type") != "task":
                continue
            field = change.get("field")
            new_value = change.get("new_value")
            if event.get("action") == "changed" and field == "completed" and new_value is True:
                gid = resource.get("gid")
                if gid:
                    completed_gids.append(str(gid))
        return completed_gids
