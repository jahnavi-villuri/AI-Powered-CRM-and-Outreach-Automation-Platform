"""
BE-52 Unit Tests: Error Webhook, Secret Redaction, Classification & Storage.

All database interactions are exercised with an in-memory fake transaction/cursor
so tests run offline without requiring a live PostgreSQL instance.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from backend.app.api.v1 import guardrails

URL = "/api/v1/guardrails/error-webhook"

ALL_CATEGORIES = [
    "temporary_network",
    "rate_limit",
    "invalid_input",
    "expired_credential",
    "credit_exhaustion",
    "source_layout_changed",
    "ai_output_invalid",
    "send_timeout",
    "permanent_provider_rejection",
]


class FakeGuardrailDB:
    def __init__(self, known_job_ids=None):
        self.known_job_ids = set(known_job_ids or ())
        self.inserted_rows = []
        self.queries = []


class FakeCursor:
    def __init__(self, db: FakeGuardrailDB):
        self.db = db
        self._row = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        normalized = " ".join(sql.split()).upper()
        self.db.queries.append((normalized, params))
        self._row = None

        if normalized.startswith("SELECT ID FROM AUTOMATION_JOBS"):
            job_uuid = params[0]
            if job_uuid in self.db.known_job_ids:
                self._row = {"id": job_uuid}
        elif normalized.startswith("INSERT INTO AUTOMATION_ERRORS"):
            err_id = uuid4()
            record = {
                "id": err_id,
                "job_id": params[0],
                "workflow": params[1],
                "failed_step": params[2],
                "category": params[3],
                "redacted_message": params[4],
                "retry_count": params[5],
                "next_retry_at": params[6],
                "owner": params[7],
                "replay_eligible": params[8],
                "ai_suggestion": params[9],
                "resolution_notes": params[10],
                "status": "open",
                "created_at": datetime.now(timezone.utc),
            }
            self.db.inserted_rows.append(record)
            self._row = {
                "id": err_id,
                "category": record["category"],
                "replay_eligible": record["replay_eligible"],
                "status": record["status"],
                "created_at": record["created_at"],
            }
        else:  # pragma: no cover
            raise AssertionError(f"Unexpected SQL query: {normalized}")

    def fetchone(self):
        return self._row


class FakeConn:
    def __init__(self, db: FakeGuardrailDB):
        self.db = db

    def cursor(self, row_factory=None):
        return FakeCursor(self.db)


@pytest.fixture()
def fake_db(monkeypatch):
    db = FakeGuardrailDB()

    @contextmanager
    def _fake_transaction():
        yield FakeConn(db)

    monkeypatch.setattr(guardrails, "transaction", _fake_transaction)
    return db


# ----------------------------------------------------------------------
# 1. Explicit & Auto-Classified Error Categories (all 9 categories)
# ----------------------------------------------------------------------

@pytest.mark.parametrize("category", ALL_CATEGORIES)
def test_error_webhook_accepts_all_canonical_categories(client, fake_db, category):
    response = client.post(
        URL,
        json={
            "workflow": "daily_discovery",
            "job_id": "job_20261016_01",
            "correlation_id": "corr-123",
            "failed_step": "step_x",
            "category": category,
            "redacted_message": f"Error for {category}",
            "replay_eligible": True,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded"
    assert body["category"] == category
    expected_replay = category not in {"send_timeout", "permanent_provider_rejection"}
    assert body["replay_eligible"] is expected_replay

    assert len(fake_db.inserted_rows) == 1
    row = fake_db.inserted_rows[0]
    assert row["category"] == category
    assert row["replay_eligible"] is expected_replay
    assert row["status"] == "open"


@pytest.mark.parametrize(
    "payload_kwargs,expected_category",
    [
        (
            {"failed_step": "fetch_jobs", "message": "ConnectionResetError: 503 Service Unavailable"},
            "temporary_network",
        ),
        (
            {"failed_step": "fetch_naukri", "message": "HTTP 429 Too Many Requests from portal", "status_code": 429},
            "rate_limit",
        ),
        (
            {"failed_step": "validate_batch", "message": "ValidationError: missing required field title"},
            "invalid_input",
        ),
        (
            {"failed_step": "enrich_contact", "message": "HTTP 401 Unauthorized: API key expired"},
            "expired_credential",
        ),
        (
            {"failed_step": "contactout_lookup", "message": "BudgetExceededError: monthly credit limit reached"},
            "credit_exhaustion",
        ),
        (
            {"failed_step": "parse_html", "message": "SelectorNotFoundError: css selector .job-card missing"},
            "source_layout_changed",
        ),
        (
            {"failed_step": "generate_draft", "message": "Gemini model output failed fact-check schema"},
            "ai_output_invalid",
        ),
        (
            {"failed_step": "dispatch_email", "message": "Socket timeout while sending email via Resend"},
            "send_timeout",
        ),
        (
            {"failed_step": "dispatch_email", "message": "550 5.1.1 Hard bounce: invalid recipient address"},
            "permanent_provider_rejection",
        ),
    ],
)
def test_error_webhook_auto_classifies_all_nine_categories(
    client, fake_db, payload_kwargs, expected_category
):
    response = client.post(
        URL,
        json={
            "workflow": "automation_pipeline",
            "category": "auto",
            "replay_eligible": True,
            **payload_kwargs,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == expected_category
    assert fake_db.inserted_rows[0]["category"] == expected_category
    if expected_category in {"send_timeout", "permanent_provider_rejection"}:
        assert body["replay_eligible"] is False
        assert fake_db.inserted_rows[0]["replay_eligible"] is False


def test_provider_rejection_alias_maps_to_permanent_and_disables_replay(client, fake_db):
    response = client.post(
        URL,
        json={
            "workflow": "outreach_dispatch",
            "failed_step": "send_email",
            "category": "provider_rejection",
            "redacted_message": "Hard bounce from SMTP provider",
            "replay_eligible": True,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "permanent_provider_rejection"
    assert body["replay_eligible"] is False
    assert fake_db.inserted_rows[0]["category"] == "permanent_provider_rejection"
    assert fake_db.inserted_rows[0]["replay_eligible"] is False


def test_invalid_category_returns_422_without_db_write(client, fake_db):
    response = client.post(
        URL,
        json={
            "workflow": "daily_discovery",
            "failed_step": "fetch",
            "category": "completely_unknown_cat",
            "redacted_message": "Something broke",
        },
    )

    assert response.status_code == 422
    assert fake_db.inserted_rows == []


# ----------------------------------------------------------------------
# 2. Secret, Stack Trace, and Payload Redaction Before DB Write
# ----------------------------------------------------------------------

def test_stack_trace_and_payload_are_redacted_before_db_write(client, fake_db):
    db_secret = "Sup3rS3cretDBPass!"
    gemini_key = "AIzaSyDummyGeminiSecretKey1234567890"
    openai_key = "sk-live-superSecretKeyValue987654321"
    jwt_token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV"
    raw_email = "alice.recruiter@acmerobotics.com"
    raw_phone = "+91-9876543210"
    header_secret = "my-top-secret-webhook-token"

    stack_trace = (
        'Traceback (most recent call last):\n'
        '  File "backend/app/core/db.py", line 44, in init_db_pool\n'
        f'    conn = psycopg.connect("postgresql://crm_admin:{db_secret}@ep-db.neon.tech:5432/crm_db")\n'
        f'RuntimeError: Authorization: Bearer {jwt_token} failed for {raw_email} ({raw_phone}) '
        f'api_key={gemini_key}'
    )

    payload_snapshot = {
        "source": "naukri",
        "password": "plainTextPassword123",
        "api_key": openai_key,
        "database_url": f"postgresql://user:{db_secret}@localhost:5432/crm",
        "recipient_email": raw_email,
        "contact_phone": raw_phone,
        "nested": {
            "headers": {
                "Authorization": f"Bearer {jwt_token}",
                "X-Scraper-Secret": header_secret,
            },
            "note": f"Retry for {raw_email} with token={jwt_token}",
        },
    }

    response = client.post(
        URL,
        json={
            "workflow": "enrichment_pipeline",
            "failed_step": "call_provider",
            "category": "expired_credential",
            "message": f"Auth failed with api_key={gemini_key} for {raw_email}",
            "stack_trace": stack_trace,
            "payload_snapshot": payload_snapshot,
            "ai_suggestion": f"Rotate token={jwt_token} and notify {raw_email}",
        },
    )

    assert response.status_code == 200
    assert len(fake_db.inserted_rows) == 1

    stored_row = fake_db.inserted_rows[0]
    stored_text = stored_row["redacted_message"]
    stored_suggestion = stored_row["ai_suggestion"]

    # None of the sensitive values may appear anywhere in the DB write payload
    for secret_val in (
        db_secret,
        gemini_key,
        openai_key,
        jwt_token,
        raw_email,
        raw_phone,
        header_secret,
        "plainTextPassword123",
    ):
        assert secret_val not in stored_text
        assert secret_val not in (stored_suggestion or "")

    assert "[REDACTED_SECRET]" in stored_text
    assert "a***@acmerobotics.com" in stored_text
    assert "[REDACTED_PHONE]" in stored_text
    assert "[stack_trace]" in stored_text
    assert "[payload_snapshot]" in stored_text

    body = response.json()
    assert db_secret not in body["redacted_stack_trace"]
    assert body["redacted_payload"]["password"] == "[REDACTED_SECRET]"
    assert body["redacted_payload"]["api_key"] == "[REDACTED_SECRET]"
    assert body["redacted_payload"]["recipient_email"] == "a***@acmerobotics.com"
    assert body["redacted_payload"]["contact_phone"] == "[REDACTED_PHONE]"
    assert body["redacted_payload"]["nested"]["headers"]["Authorization"] == "[REDACTED_SECRET]"
    assert body["redacted_payload"]["nested"]["headers"]["X-Scraper-Secret"] == "[REDACTED_SECRET]"


def test_redact_secrets_preserves_classification_keywords_and_masks_dsn():
    text = (
        "psycopg.OperationalError: host=localhost user=crm password='secret 123' "
        "HTTP 401 Unauthorized: token expired for bob@example.org"
    )
    redacted = guardrails.redact_secrets(text)
    assert "secret 123" not in redacted
    assert "bob@example.org" not in redacted
    assert "b***@example.org" in redacted
    assert "password='[REDACTED_SECRET]'" in redacted
    assert guardrails.classify_error(message=redacted) == "expired_credential"


# ----------------------------------------------------------------------
# 3. Job ID FK Safety, Header Secret Auth & Input Validation
# ----------------------------------------------------------------------

def test_valid_known_job_uuid_is_linked_and_unknown_is_null(client, fake_db):
    known_uuid = uuid4()
    unknown_uuid = uuid4()
    fake_db.known_job_ids.add(known_uuid)

    resp_known = client.post(
        URL,
        json={
            "workflow": "daily_discovery",
            "job_id": str(known_uuid),
            "failed_step": "fetch",
            "category": "temporary_network",
            "redacted_message": "DNS timeout",
        },
    )
    assert resp_known.status_code == 200
    assert fake_db.inserted_rows[0]["job_id"] == known_uuid

    resp_unknown = client.post(
        URL,
        json={
            "workflow": "daily_discovery",
            "job_id": str(unknown_uuid),
            "failed_step": "fetch",
            "category": "temporary_network",
            "redacted_message": "DNS timeout",
        },
    )
    assert resp_unknown.status_code == 200
    assert fake_db.inserted_rows[1]["job_id"] is None


def test_guardrail_secret_enforced_when_configured(client, fake_db, monkeypatch):
    monkeypatch.setattr(
        guardrails,
        "get_settings",
        lambda: SimpleNamespace(GUARDRAIL_SECRET="super-guardrail-secret"),
    )

    payload = {
        "workflow": "daily_discovery",
        "failed_step": "fetch",
        "category": "rate_limit",
        "redacted_message": "HTTP 429",
    }

    missing = client.post(URL, json=payload)
    assert missing.status_code == 401
    assert fake_db.inserted_rows == []

    wrong = client.post(URL, json=payload, headers={"X-Error-Secret": "wrong"})
    assert wrong.status_code == 401
    assert fake_db.inserted_rows == []

    valid = client.post(
        URL,
        json=payload,
        headers={"X-Error-Secret": "super-guardrail-secret"},
    )
    assert valid.status_code == 200
    assert len(fake_db.inserted_rows) == 1


def test_n8n_global_error_payload_and_iso_timestamp(client, fake_db):
    response = client.post(
        URL,
        json={
            "workflow": "global_error_trap",
            "job_id": "12345",
            "failed_step": "HTTP Request",
            "category": "temporary_network",
            "redacted_message": "ECONNRESET while calling upstream",
            "next_retry_at": "2026-10-16T14:30:00Z",
            "owner": "  ",
            "payload": {"attempt": 1},
        },
    )

    assert response.status_code == 200
    row = fake_db.inserted_rows[0]
    assert row["job_id"] is None
    assert row["owner"] == "unassigned"
    assert row["next_retry_at"] == datetime(2026, 10, 16, 14, 30, tzinfo=timezone.utc)
    assert row["replay_eligible"] is True


@pytest.mark.parametrize(
    "bad_body",
    [
        {"workflow": "   ", "failed_step": "step", "redacted_message": "err"},
        {"workflow": "wf", "failed_step": "  ", "redacted_message": "err"},
        {"workflow": "wf", "failed_step": "step"},
        {"workflow": "wf", "failed_step": "step", "redacted_message": "err", "retry_count": -1},
    ],
)
def test_invalid_payloads_return_422(client, fake_db, bad_body):
    response = client.post(URL, json=bad_body)
    assert response.status_code == 422
    assert fake_db.inserted_rows == []


def test_sql_uses_parameterised_queries_only(client, fake_db):
    client.post(
        URL,
        json={
            "workflow": "daily_discovery",
            "failed_step": "fetch",
            "category": "rate_limit",
            "redacted_message": "'; DROP TABLE automation_errors; --",
        },
    )

    insert_queries = [q for q in fake_db.queries if q[0].startswith("INSERT INTO AUTOMATION_ERRORS")]
    assert len(insert_queries) == 1
    sql_text, params = insert_queries[0]
    assert "DROP TABLE" not in sql_text
    assert "%S" in sql_text
    assert params[4] == "'; DROP TABLE automation_errors; --"
