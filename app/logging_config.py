import json
import logging
from datetime import datetime, timezone
from typing import Any


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter for auditability (NFR4)."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_data = getattr(record, "structured", None)
        if isinstance(extra_data, dict):
            log_entry.update(extra_data)
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure root/triage logger to output single-line JSON records."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())

    triage_logger = logging.getLogger("triage")
    triage_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    triage_logger.handlers.clear()
    triage_logger.addHandler(handler)
    triage_logger.propagate = False
    return triage_logger
