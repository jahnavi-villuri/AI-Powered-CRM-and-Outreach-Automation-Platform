"""API route tests for authentication, campaigns, approvals and guardrails."""

import hashlib
<<<<<<< HEAD
import hmac
import pytest
from uuid import UUID
=======

import pytest
>>>>>>> upstream/main


ADMIN = {
    "id": "test-admin",
    "email": "admin@test.com",
    "full_name": "Test Admin",
    "role": "admin",
}

RESEARCHER = {
    "id": "test-researcher",
    "email": "researcher@test.com",
    "full_name": "Test Researcher",
    "role": "researcher",
}

DEVELOPER = {
    "id": "test-developer",
    "email": "developer@test.com",
    "full_name": "Test Developer",
    "role": "developer",
}

CAMPAIGN_MANAGER = {
    "id": "test-manager",
    "email": "manager@test.com",
    "full_name": "Test Manager",
    "role": "campaign_manager",
}


# ---------------- AUTH ----------------

def test_login_success(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "Password123!"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["user"]["role"] == "admin"
    assert body["access_token"]


def test_login_invalid_credentials(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "wrong@example.com", "password": "wrong"},
    )

    assert response.status_code == 401


def test_login_missing_password(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com"},
    )

    assert response.status_code == 422


def test_me_without_token_returns_unauthorized(client):
    response = client.get("/api/v1/auth/me")

    assert response.status_code in (401, 403)


def test_me_with_valid_token(client):
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "Password123!"},
    )
    token = login.json()["access_token"]

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "admin"


# ---------------- APPROVALS ----------------

def test_approve_draft_success(client, authenticated_user):
    authenticated_user(ADMIN)

    response = client.post(
        "/api/v1/approvals",
        json={
            "draft_id": "draft-test-1",
            "approved": True,
            "edited_subject": "Test subject",
            "edited_body": "Test body",
        },
    )

    assert response.status_code == 200
    body = response.json()
    expected_hash = hashlib.sha256(
        b"Test subject:Test body"
    ).hexdigest()

    assert body["draft_id"] == "draft-test-1"
    assert body["content_hash"] == expected_hash
    assert body["approved_by"] == ADMIN["id"]


def test_reject_draft(client, authenticated_user):
    authenticated_user(CAMPAIGN_MANAGER)

    response = client.post(
        "/api/v1/approvals",
        json={"draft_id": "draft-test-2", "approved": False},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "rejected",
        "draft_id": "draft-test-2",
    }


def test_approval_missing_fields_returns_422(client, authenticated_user):
    authenticated_user(ADMIN)

    response = client.post(
        "/api/v1/approvals",
        json={"draft_id": "draft-test"},
    )

    assert response.status_code == 422


def test_researcher_cannot_approve_draft(client, authenticated_user):
    authenticated_user(RESEARCHER)

    response = client.post(
        "/api/v1/approvals",
        json={"draft_id": "draft-test", "approved": True},
    )

    assert response.status_code == 403


# ---------------- CAMPAIGNS ----------------

def test_list_campaigns_success(client, authenticated_user, monkeypatch):
    authenticated_user(ADMIN)
    campaign = {
        "id": "00000000-0000-4000-8000-000000000001",
        "name": "Placement drive",
        "purpose": "Invite employers",
        "status": "active",
        "daily_limit": 50,
    }
    monkeypatch.setattr("backend.app.repositories.campaigns_repo.list_campaigns", lambda: [campaign])

    response = client.get("/api/v1/campaigns")

    assert response.status_code == 200
    assert response.json() == [campaign]


<<<<<<< HEAD
def test_generate_campaign_draft_success(client, authenticated_user, monkeypatch):
    from backend.app.repositories import drafts_repo

    authenticated_user(CAMPAIGN_MANAGER)
    campaign_id = "00000000-0000-4000-8000-000000000010"
    opportunity_id = "00000000-0000-4000-8000-000000000011"
    contact_method_id = "00000000-0000-4000-8000-000000000012"
    generated = {
        "draft_id": "00000000-0000-4000-8000-000000000013",
        "campaign_id": campaign_id,
        "opportunity_id": opportunity_id,
        "recipient_contact_method_id": contact_method_id,
        "model": "server-template",
        "prompt_version": "draft-template-v1",
        "input_refs": {},
        "ai_output": {"subject": "Regarding your open role", "body": "Hello"},
        "edited_subject": None,
        "edited_body": None,
        "status": "generated",
    }
    monkeypatch.setattr(drafts_repo, "create_draft", lambda **kwargs: generated)

    response = client.post(
        f"/api/v1/campaigns/{campaign_id}/drafts",
        json={
            "opportunity_id": opportunity_id,
            "recipient_contact_method_id": contact_method_id,
=======
def test_generate_campaign_draft_success(client, authenticated_user):
    authenticated_user(CAMPAIGN_MANAGER)

    response = client.post(
        "/api/v1/campaigns/campaign-test/drafts",
        json={
            "opportunity_id": "opportunity-test",
            "recipient_contact_method_id": "contact-test",
>>>>>>> upstream/main
        },
    )

    assert response.status_code == 200
    body = response.json()
<<<<<<< HEAD
    assert body["campaign_id"] == campaign_id
    assert body["draft_id"] == generated["draft_id"]
    assert body["model"] == "server-template"



def test_get_draft_success(client, authenticated_user, monkeypatch):
    from backend.app.repositories import drafts_repo

    authenticated_user(CAMPAIGN_MANAGER)
    draft_id = "00000000-0000-4000-8000-000000000013"
    draft = {
        "draft_id": draft_id,
        "campaign_id": "00000000-0000-4000-8000-000000000010",
        "opportunity_id": "00000000-0000-4000-8000-000000000011",
        "recipient_contact_method_id": "00000000-0000-4000-8000-000000000012",
        "model": "server-template",
        "prompt_version": "draft-template-v1",
        "input_refs": {},
        "ai_output": {"subject": "Original", "body": "Original body"},
        "edited_subject": None,
        "edited_body": None,
        "status": "generated",
    }
    monkeypatch.setattr(drafts_repo, "get_draft", lambda _draft_id: draft)

    response = client.get(f"/api/v1/drafts/{draft_id}")

    assert response.status_code == 200
    assert response.json()["draft_id"] == draft_id
    assert response.json()["ai_output"]["subject"] == "Original"


def test_update_draft_persists_edits(client, authenticated_user, monkeypatch):
    from backend.app.repositories import drafts_repo

    authenticated_user(CAMPAIGN_MANAGER)
    draft_id = "00000000-0000-4000-8000-000000000013"
    updated = {
        "draft_id": draft_id,
        "ai_output": {"subject": "Original", "body": "Original body"},
        "edited_subject": "Updated subject",
        "edited_body": "Updated body",
        "status": "needs_review",
    }
    calls = {}

    def fake_update(**kwargs):
        calls.update(kwargs)
        return updated

    monkeypatch.setattr(drafts_repo, "update_draft", fake_update)
    response = client.patch(
        f"/api/v1/drafts/{draft_id}",
        json={"subject": "Updated subject", "body": "Updated body"},
    )

    assert response.status_code == 200
    assert calls == {"draft_id": UUID(draft_id), "subject": "Updated subject", "body": "Updated body"}
    assert response.json()["edited_subject"] == "Updated subject"


def test_update_draft_rejects_empty_content(client, authenticated_user):
    authenticated_user(CAMPAIGN_MANAGER)
    draft_id = "00000000-0000-4000-8000-000000000013"

    response = client.patch(
        f"/api/v1/drafts/{draft_id}",
        json={"subject": "   ", "body": "Body"},
    )

    assert response.status_code == 422

=======
    assert body["campaign_id"] == "campaign-test"
    assert body["draft_id"]


>>>>>>> upstream/main
def test_generate_draft_missing_fields_returns_422(client, authenticated_user):
    authenticated_user(ADMIN)

    response = client.post(
        "/api/v1/campaigns/campaign-test/drafts",
        json={"opportunity_id": "opportunity-test"},
    )

    assert response.status_code == 422


def test_researcher_cannot_list_campaigns(client, authenticated_user):
    authenticated_user(RESEARCHER)

    response = client.get("/api/v1/campaigns")

    assert response.status_code == 403


# ---------------- SUPPRESSION ----------------

def test_list_suppressions_success(
    client, authenticated_user, isolated_api_state, monkeypatch
):
    from backend.app.services import suppression_service

    authenticated_user(RESEARCHER)
    monkeypatch.setattr(
        suppression_service,
        "list_suppressions",
        lambda **kwargs: {
            "items": [
                {"value": "optout@example.com", "kind": "email"},
                {"value": "example.org", "kind": "domain"},
            ],
            "total": 2,
            "limit": kwargs["limit"],
            "offset": kwargs["offset"],
        },
    )

    response = client.get("/api/v1/suppression")

    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


def test_add_suppression_success(
    client, authenticated_user, isolated_api_state, monkeypatch
):
    from backend.app.services import suppression_service

    authenticated_user(ADMIN)
    monkeypatch.setattr(
        suppression_service,
        "create_suppression",
        lambda **kwargs: {
            "value": kwargs["value"].strip().lower(),
            "kind": kwargs["kind"],
            "reason": kwargs["reason"],
            "source": kwargs["source"],
            "created_by": kwargs["created_by"],
        },
    )

    response = client.post(
        "/api/v1/suppression",
        json={
            "value": "  NEW@EXAMPLE.COM ",
            "kind": "email",
            "reason": "Test opt out",
        },
    )

    assert response.status_code == 201
    assert response.json()["value"] == "new@example.com"
    assert response.json()["kind"] == "email"


def test_duplicate_suppression_returns_409(
    client, authenticated_user, isolated_api_state, monkeypatch
):
    from fastapi import HTTPException

    from backend.app.services import suppression_service

    authenticated_user(ADMIN)

    def create_duplicate(**kwargs):
        raise HTTPException(status_code=409, detail="Suppression entry already exists.")

    monkeypatch.setattr(
        suppression_service,
        "create_suppression",
        create_duplicate,
    )

    response = client.post(
        "/api/v1/suppression",
        json={
            "value": "optout@example.com",
            "kind": "email",
            "reason": "Duplicate test",
        },
    )

    assert response.status_code == 409


def test_suppression_missing_fields_returns_422(
    client, authenticated_user, isolated_api_state
):
    authenticated_user(ADMIN)

    response = client.post(
        "/api/v1/suppression",
        json={"value": "new@example.com"},
    )

    assert response.status_code == 422


def test_researcher_cannot_add_suppression(
    client, authenticated_user, isolated_api_state
):
    authenticated_user(RESEARCHER)

    response = client.post(
        "/api/v1/suppression",
        json={
            "value": "new@example.com",
            "kind": "email",
            "reason": "Test",
        },
    )

    assert response.status_code == 403


# ---------------- ERROR CENTER ----------------

def test_error_webhook_records_error(client, isolated_api_state, monkeypatch):
    from contextlib import contextmanager
    from uuid import uuid4

    inserted = []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=()):
            self._row = None
            if "INSERT INTO AUTOMATION_ERRORS" in " ".join(sql.split()).upper():
                inserted.append(params)
                self._row = {
                    "id": uuid4(),
                    "category": params[3],
                    "replay_eligible": params[8],
                    "status": "open",
                    "created_at": "2026-10-16T14:30:00Z",
                }

        def fetchone(self):
            return self._row

    class FakeConn:
        def cursor(self, row_factory=None):
            return FakeCursor()

    @contextmanager
    def fake_transaction():
        yield FakeConn()

    monkeypatch.setattr("backend.app.api.v1.guardrails.transaction", fake_transaction)

    response = client.post(
        "/api/v1/guardrails/error-webhook",
        json={
            "workflow": "test_workflow",
            "job_id": "test_job",
            "correlation_id": "test-correlation",
            "failed_step": "test_step",
            "category": "rate_limit",
            "redacted_message": "Test error",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "recorded"
    assert response.json()["error_id"]
    assert len(inserted) == 1


def test_error_webhook_disables_replay_for_send_timeout(
    client, isolated_api_state, monkeypatch
):
    from contextlib import contextmanager
    from uuid import uuid4

    inserted = []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=()):
            self._row = None
            if "INSERT INTO AUTOMATION_ERRORS" in " ".join(sql.split()).upper():
                inserted.append(params)
                self._row = {
                    "id": uuid4(),
                    "category": params[3],
                    "replay_eligible": params[8],
                    "status": "open",
                    "created_at": "2026-10-16T14:30:00Z",
                }

        def fetchone(self):
            return self._row

    class FakeConn:
        def cursor(self, row_factory=None):
            return FakeCursor()

    @contextmanager
    def fake_transaction():
        yield FakeConn()

    monkeypatch.setattr("backend.app.api.v1.guardrails.transaction", fake_transaction)

    response = client.post(
        "/api/v1/guardrails/error-webhook",
        json={
            "workflow": "test_workflow",
            "job_id": "test_job",
            "correlation_id": "test-correlation",
            "failed_step": "send",
            "category": "send_timeout",
            "redacted_message": "Send timed out",
            "replay_eligible": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["replay_eligible"] is False
    assert inserted[0][8] is False


def test_list_errors_requires_developer_or_admin(
    client, authenticated_user, isolated_api_state
):
    authenticated_user(DEVELOPER)

    response = client.get("/api/v1/error_center")

    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_replay_eligible_error(client, authenticated_user, isolated_api_state):
    authenticated_user(ADMIN)

    response = client.post("/api/v1/error_center/err_001/replay")

    assert response.status_code == 200
    assert response.json()["status"] == "replay_queued"


def test_replay_missing_error_returns_404(
    client, authenticated_user, isolated_api_state
):
    authenticated_user(ADMIN)

    response = client.post("/api/v1/error_center/missing-error/replay")

    assert response.status_code == 404


def test_replay_ineligible_error_returns_409(
    client, authenticated_user, isolated_api_state
):
    authenticated_user(ADMIN)

    from backend.app.api.v1.error_center import SAMPLE_ERRORS
    SAMPLE_ERRORS.append(
        {
            "id": "err_send_timeout_test",
            "workflow": "test_workflow",
            "job_id": "test_job",
            "correlation_id": "test-correlation",
            "failed_step": "send",
            "category": "send_timeout",
            "redacted_message": "Send timed out",
            "replay_eligible": False,
            "status": "open",
        }
    )

    response = client.post(
        "/api/v1/error_center/err_send_timeout_test/replay"
    )

    assert response.status_code == 409


# ---------------- PROVIDER CALLBACKS ----------------

def test_list_errors_forbidden_for_researcher(client, authenticated_user):
    authenticated_user(RESEARCHER)

    response = client.get("/api/v1/error_center")

    assert response.status_code == 403


def test_replay_error_forbidden_for_researcher(client, authenticated_user):
    authenticated_user(RESEARCHER)

    response = client.post("/api/v1/error_center/err_001/replay")

    assert response.status_code == 403


def test_admin_can_list_errors(client, authenticated_user):
    authenticated_user(ADMIN)

    response = client.get("/api/v1/error_center")

    assert response.status_code == 200


def test_list_errors_requires_authentication(client):
    response = client.get("/api/v1/error_center")

    assert response.status_code == 403

def test_provider_callback_requires_signature(client):
    response = client.post("/api/v1/callbacks", json={})

    assert response.status_code == 401
<<<<<<< HEAD

    
def test_provider_callback_accepts_valid_signature(
    client, monkeypatch
):
    from types import SimpleNamespace
    import hmac
    import hashlib

    secret = "test-webhook-secret"
    raw_body = b'{"provider_event_id":"event-123"}'

    signature = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    monkeypatch.setattr(
        "backend.app.api.v1.webhooks.get_settings",
        lambda: SimpleNamespace(
            PROVIDER_WEBHOOK_SECRET=secret
        ),
    )

    response = client.post(
        "/api/v1/callbacks",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Provider-Signature": signature,
        },
    )

    assert response.status_code == 200
    assert response.json()["event_id"] == "event-123"


def test_provider_callback_accepts_sha256_prefixed_signature(
    client, monkeypatch
):
    import hashlib
    import hmac
    from types import SimpleNamespace

    secret = "test-webhook-secret"
    raw_body = b'{"provider_event_id":"event-123"}'

    signature = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    monkeypatch.setattr(
        "backend.app.api.v1.webhooks.get_settings",
        lambda: SimpleNamespace(
            PROVIDER_WEBHOOK_SECRET=secret
        ),
    )

    response = client.post(
        "/api/v1/callbacks",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Provider-Signature": f"sha256={signature}",
        },
    )

    assert response.status_code == 200

def test_provider_callback_rejects_missing_signature(
    client, monkeypatch
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "backend.app.api.v1.webhooks.get_settings",
        lambda: SimpleNamespace(
            PROVIDER_WEBHOOK_SECRET="test-webhook-secret"
        ),
    )

    response = client.post(
        "/api/v1/callbacks",
        json={"provider_event_id": "event-123"},
    )

    assert response.status_code == 401

def test_provider_callback_rejects_invalid_signature(
    client, monkeypatch
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "backend.app.api.v1.webhooks.get_settings",
        lambda: SimpleNamespace(
            PROVIDER_WEBHOOK_SECRET="test-webhook-secret"
        ),
    )

    response = client.post(
        "/api/v1/callbacks",
        json={"provider_event_id": "event-123"},
        headers={
            "X-Provider-Signature": "invalid-signature"
        },
    )

    assert response.status_code == 401


def test_provider_callback_fails_when_secret_missing(
    client, monkeypatch
):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "backend.app.api.v1.webhooks.get_settings",
        lambda: SimpleNamespace(
            PROVIDER_WEBHOOK_SECRET=None
        ),
    )

    response = client.post(
        "/api/v1/callbacks",
        json={"provider_event_id": "event-123"},
        headers={
            "X-Provider-Signature": "some-signature"
        },
    )

    assert response.status_code == 500

=======
>>>>>>> upstream/main
