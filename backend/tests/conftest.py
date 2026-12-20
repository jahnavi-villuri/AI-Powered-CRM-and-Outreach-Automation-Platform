
"""
Test fixtures and configuration for backend pytest suite.
"""

import os
import sys
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


# --------------------------------------------------
# Python import paths
# --------------------------------------------------

CWD = Path.cwd().resolve()
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO_ROOT / "backend"

for path in (CWD, REPO_ROOT, BACKEND_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


# --------------------------------------------------
# Test environment variables
# Set these before importing the application.
# --------------------------------------------------

os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = (
    "test-secret-key-for-unit-testing-min-32-chars-long!"
)
os.environ["GEMINI_MOCK_MODE"] = "true"


# --------------------------------------------------
# Application imports
# --------------------------------------------------

try:
    from backend.app.main import app
    from backend.app.core.security import create_access_token
except ModuleNotFoundError:
    from app.main import app
    from app.core.security import create_access_token


# --------------------------------------------------
# Test client
# --------------------------------------------------

@pytest.fixture(scope="session")
def client():
    """Provides a shared TestClient instance for API tests."""

    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------
# Authentication fixture
# --------------------------------------------------

@pytest.fixture
def authenticated_user(client):
    """
    Authenticate test users using real JWT tokens.

    Usage:
        authenticated_user(ADMIN)
        authenticated_user(CAMPAIGN_MANAGER)
    """

    previous_auth = client.headers.get("Authorization")

    def _authenticate(user):
        token = create_access_token(
            {
                "sub": str(user["id"]),
                "role": user["role"],
                "email": user.get("email"),
                "full_name": user.get("full_name"),
            }
        )

        client.headers["Authorization"] = f"Bearer {token}"

    yield _authenticate

    # Restore the previous authorization header.
    if previous_auth is None:
        client.headers.pop("Authorization", None)
    else:
        client.headers["Authorization"] = previous_auth


# --------------------------------------------------
# API state isolation fixture
# --------------------------------------------------

@pytest.fixture
def isolated_api_state(monkeypatch):
    """
    Restore mutable API state after each test
    to prevent test data from leaking between tests.
    """

    from backend.app.api.v1 import error_center, suppression
    from backend.app.repositories import error_center_repo

    original_errors = deepcopy(error_center.SAMPLE_ERRORS)
    original_suppressions = deepcopy(suppression.SUPPRESSION_LIST)

    def fake_list_errors(status=None, category=None, workflow=None, limit=50, offset=0):
        rows = list(error_center.SAMPLE_ERRORS)
        if status is not None:
            rows = [row for row in rows if row.get("status") == status]
        if category is not None:
            rows = [row for row in rows if row.get("category") == category]
        if workflow is not None:
            rows = [row for row in rows if row.get("workflow") == workflow]
        return deepcopy(rows[offset:offset + limit])

    def fake_replay_error(error_id):
        for error in error_center.SAMPLE_ERRORS:
            if error["id"] == error_id:
                if not error.get("replay_eligible", True):
                    return {"outcome": "ineligible", "reason": "replay_ineligible"}
                if error.get("status") != "open":
                    return {"outcome": "ineligible", "reason": "invalid_status"}
                error["status"] = "retrying"
                return {"outcome": "accepted", "error": deepcopy(error)}
        return {"outcome": "not_found", "reason": "missing", "error": None}

    monkeypatch.setattr(error_center_repo, "list_errors", fake_list_errors)
    monkeypatch.setattr(error_center_repo, "replay_error", fake_replay_error)

    yield

    error_center.SAMPLE_ERRORS[:] = original_errors
    suppression.SUPPRESSION_LIST[:] = original_suppressions

@pytest.fixture
def empty_test_database():
    """
    Provides an empty, isolated in-memory database for module unit tests.

    The backend suite uses repository and service fakes instead of requiring a
    live PostgreSQL server.  This fixture makes that isolation explicit and
    prevents tests from accidentally depending on persistent state.
    """
    return {
        "opportunities": {},
        "leads": {},
        "contacts": {},
        "campaigns": {},
        "outreach_messages": {},
        "suppressions": {},
        "events": {},
    }
