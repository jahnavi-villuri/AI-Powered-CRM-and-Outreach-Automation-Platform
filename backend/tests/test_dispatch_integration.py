
import hashlib
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.v1 import approvals
from backend.app.core.security import get_current_user
from backend.app.services import dispatch_service


EMAIL = "test@example.com"
DRAFT_ID = "123e4567-e89b-12d3-a456-426614174000"
IDEMPOTENCY_KEY = "message-123"


def create_db_context(responses):
    cursor = MagicMock()
    cursor.fetchone.side_effect = responses

    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor

    db_context = MagicMock()
    db_context.__enter__.return_value = connection

    return db_context, cursor


def create_test_client():
    app = FastAPI()
    app.include_router(approvals.router, prefix="/api/v1")

    app.dependency_overrides[get_current_user] = lambda: {
        "id": "user-123",
        "role": "admin"
    }

    return TestClient(app)


def test_dispatch_runs_pre_send_validation(monkeypatch):
    subject = "Hello"
    body = "This is a test message."

    content_hash = hashlib.sha256(
        f"{EMAIL}:{subject}:{body}".encode("utf-8")
    ).hexdigest()

    recipient_db, recipient_cursor = create_db_context([
        (EMAIL,)
    ])

    validation_db, validation_cursor = create_db_context([
        ("deliverable",),  # Recipient verification
        None,              # Suppression check
        (
            "campaign-123",
            subject,
            body,
            {},
            "approval-123",
            content_hash,
            EMAIL
        ),                 # Approval and draft content
        None,              # Idempotency check
        ("active", 50),    # Campaign status and daily limit
        (5,)               # Current daily send count
    ])

    monkeypatch.setattr(
        approvals,
        "get_conn",
        lambda: recipient_db
    )
    monkeypatch.setattr(
        dispatch_service,
        "get_conn",
        lambda: validation_db
    )

    with create_test_client() as client:
        response = client.post(
            "/api/v1/dispatch/send",
            json={
                "draft_id": DRAFT_ID,
                "idempotency_key": IDEMPOTENCY_KEY
            }
        )

    assert response.status_code == 200
    assert response.json()["status"] == "sent"

    # Recipient lookup and all six validation queries ran.
    assert recipient_cursor.execute.call_count == 1
    assert validation_cursor.execute.call_count == 6


def test_dispatch_stops_when_validation_rejects(monkeypatch):
    recipient_db, _ = create_db_context([
        ("invalid-email",)
    ])

    validation_get_conn = MagicMock()

    monkeypatch.setattr(
        approvals,
        "get_conn",
        lambda: recipient_db
    )
    monkeypatch.setattr(
        dispatch_service,
        "get_conn",
        validation_get_conn
    )

    with create_test_client() as client:
        response = client.post(
            "/api/v1/dispatch/send",
            json={
                "draft_id": DRAFT_ID,
                "idempotency_key": IDEMPOTENCY_KEY
            }
        )

    assert response.status_code == 409
    assert response.json()["detail"] == "Invalid recipient email format."

    # Invalid email is rejected before the validator accesses the database.
    validation_get_conn.assert_not_called()


def test_dispatch_stops_when_email_is_suppressed(monkeypatch):
    recipient_db, _ = create_db_context([
        (EMAIL,)
    ])

    validation_db, validation_cursor = create_db_context([
        ("deliverable",),  # Recipient verification passes
        (1,)                # Suppression entry exists
    ])

    monkeypatch.setattr(
        approvals,
        "get_conn",
        lambda: recipient_db
    )
    monkeypatch.setattr(
        dispatch_service,
        "get_conn",
        lambda: validation_db
    )

    with create_test_client() as client:
        response = client.post(
            "/api/v1/dispatch/send",
            json={
                "draft_id": DRAFT_ID,
                "idempotency_key": IDEMPOTENCY_KEY
            }
        )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Recipient email or domain is suppressed."
    )
    assert validation_cursor.execute.call_count == 2
    assert response.json().get("status") != "sent"
