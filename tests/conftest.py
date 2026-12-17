import hashlib
import hmac
import json
from typing import Any

import pytest

from app.config import Settings


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_env="testing",
        sentry_client_secret="test-sentry-secret",
        asana_access_token="test-asana-token",
        asana_project_gid="123456789",
        asana_team_lead_email="lead@company.com",
        calamari_api_key="test-calamari-key",
        openai_api_key="test-openai-key",
    )


@pytest.fixture
def sample_sentry_payload() -> dict[str, Any]:
    return {
        "action": "created",
        "data": {
            "event": {
                "event_id": "evt-4923",
                "issue_id": "4923",
                "project": "billing-core",
                "title": "sqlalchemy.exc.TimeoutError: QueuePool limit reached",
                "environment": "production",
                "release": "billing-core@2.14.3",
                "web_url": "https://sentry.io/organizations/demo/issues/4923/",
                "user_count": 45,
                "exception": {
                    "values": [
                        {
                            "type": "TimeoutError",
                            "value": (
                                "Connection timed out for user@example.com "
                                "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig "
                                "password=supersecret123"
                            ),
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "payments/stripe_adapter.py",
                                        "function": "charge_customer",
                                        "in_app": True,
                                    },
                                    {
                                        "filename": "payments/checkout_service.py",
                                        "function": "finalize_order",
                                        "in_app": True,
                                    },
                                    {
                                        "filename": "sqlalchemy/pool/impl.py",
                                        "function": "_do_get",
                                        "in_app": False,
                                    },
                                ]
                            },
                        }
                    ]
                },
            }
        },
    }


def sign_sentry_body(payload: dict[str, Any], secret: str) -> tuple[bytes, str]:
    raw_body = json.dumps(payload).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return raw_body, sig
