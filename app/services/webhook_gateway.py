"""Webhook signature verification, PII masking, and stack-trace normalization (FR1, FR2, NFR3)."""

import hashlib
import hmac
import json
import re
from typing import Any

from app.schemas.triage import SanitizedEvent

# Compiled regex patterns for OWASP LLM02 sensitive data redaction (PII & secrets)
PII_PATTERNS: list[re.Pattern[str]] = [
    # Bearer tokens & JWTs
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"\beyJ[A-Za-z0-9\-_]+\.eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b"),
    # API keys / secrets / passwords in key=value or key: value forms
    re.compile(
        r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)"
        r"(\s*[:=]\s*['\"]?)([^'\"\s,;}{]+)"
    ),
    # Email addresses
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
]

# Dynamic runtime artifacts stripped during stack-trace normalization (Section 2.3)
_MEMORY_ADDR_RE = re.compile(r"0x[0-9a-fA-F]+")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_ISO_TIMESTAMP_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b")
_EPHEMERAL_PORT_RE = re.compile(r"(:\d{4,5})\b")
_UNTRUSTED_CLOSE_TAG_RE = re.compile(r"</\s*untrusted_error_payload\s*>", re.IGNORECASE)


class WebhookGateway:
    """Encapsulates HMAC verification, PII redaction, and safe payload normalization."""

    def __init__(self, sentry_secret: str, top_k_frames: int = 10) -> None:
        self.sentry_secret = sentry_secret
        self.top_k_frames = top_k_frames

    def verify_hmac(self, raw_body: bytes, signature: str | None) -> bool:
        """Verify Sentry-Hook-Signature header using constant-time HMAC-SHA256."""
        if not signature or not self.sentry_secret:
            return False
        expected_digest = hmac.new(
            self.sentry_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected_digest, signature.strip().lower())

    @staticmethod
    def sanitize_pii(text: str) -> str:
        """Mask tokens, JWTs, secrets, passwords, and email addresses with [REDACTED]."""
        if not text:
            return ""
        sanitized = text
        # Bearer & JWT
        sanitized = PII_PATTERNS[0].sub("Bearer [REDACTED]", sanitized)
        sanitized = PII_PATTERNS[1].sub("[REDACTED]", sanitized)
        # key=value secrets
        sanitized = PII_PATTERNS[2].sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", sanitized)
        # Emails
        sanitized = PII_PATTERNS[3].sub("[REDACTED]", sanitized)
        return sanitized

    @staticmethod
    def isolate_untrusted_payload(text: str) -> str:
        """Escape closing XML tags to prevent OWASP LLM01 Indirect Prompt Injection."""
        escaped = _UNTRUSTED_CLOSE_TAG_RE.sub("&lt;/untrusted_error_payload&gt;", text)
        return f"<untrusted_error_payload>{escaped}</untrusted_error_payload>"

    @staticmethod
    def normalize_text(text: str) -> str:
        """Strip volatile memory addresses, UUIDs, timestamps, and ephemeral ports."""
        normalized = _MEMORY_ADDR_RE.sub("<ADDR>", text)
        normalized = _UUID_RE.sub("<UUID>", normalized)
        normalized = _ISO_TIMESTAMP_RE.sub("<TIMESTAMP>", normalized)
        normalized = _EPHEMERAL_PORT_RE.sub(":<PORT>", normalized)
        return normalized

    def extract_stack_frames(self, exception_data: dict[str, Any]) -> list[str]:
        """Extract up to top K normalized frame signatures, preferring in_app=True frames."""
        values = exception_data.get("values") or []
        all_frames: list[dict[str, Any]] = []
        for exc in values:
            stacktrace = exc.get("stacktrace") or {}
            all_frames.extend(stacktrace.get("frames") or [])

        in_app_frames = [f for f in all_frames if f.get("in_app") is True]
        selected = in_app_frames if in_app_frames else all_frames

        signatures: list[str] = []
        for frame in reversed(selected):
            filename = str(frame.get("filename") or frame.get("abs_path") or "unknown").strip()
            function = str(frame.get("function") or "unknown").strip()
            sig = f"{filename}:{function}"
            if sig not in signatures:
                signatures.append(sig)
            if len(signatures) >= self.top_k_frames:
                break
        return signatures

    def build_sanitized_event(self, payload: dict[str, Any]) -> SanitizedEvent:
        """Transform raw Sentry webhook payload into a normalized, PII-redacted SanitizedEvent."""
        data_block = payload.get("data") or {}
        event_data = data_block.get("event") or data_block.get("issue") or payload

        event_id = str(event_data.get("event_id") or payload.get("event_id") or "unknown")
        sentry_issue_id = str(
            event_data.get("issue_id")
            or (data_block.get("issue") or {}).get("id")
            or event_data.get("id")
            or event_id
        )
        project_slug = str(
            event_data.get("project")
            or (data_block.get("issue") or {}).get("project", {}).get("slug")
            or "default"
        )
        raw_title = str(event_data.get("title") or "Unhandled Error")
        environment = str(event_data.get("environment") or "production")
        release = event_data.get("release")
        web_url = event_data.get("web_url") or (data_block.get("issue") or {}).get("permalink")
        n_users = int(event_data.get("user_count") or 1)

        exception_data = event_data.get("exception") or {}
        stack_frames = self.extract_stack_frames(exception_data)
        raw_trace = json.dumps(exception_data, ensure_ascii=False)
        clean_trace = self.normalize_text(self.sanitize_pii(raw_trace))
        clean_title = self.sanitize_pii(raw_title)

        return SanitizedEvent(
            event_id=event_id,
            sentry_issue_id=sentry_issue_id,
            project_slug=project_slug,
            title=clean_title,
            environment=environment,
            release=str(release) if release else None,
            web_url=str(web_url) if web_url else None,
            n_users=max(0, n_users),
            stack_trace=clean_trace,
            stack_frames=stack_frames,
        )
