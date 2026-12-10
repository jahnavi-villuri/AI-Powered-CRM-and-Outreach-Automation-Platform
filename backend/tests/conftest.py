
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


<<<<<<< HEAD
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
def isolated_api_state():
    """
    Restore mutable API state after each test
    to prevent test data from leaking between tests.
    """

    from backend.app.api.v1 import error_center, suppression

    original_errors = deepcopy(error_center.SAMPLE_ERRORS)
    original_suppressions = deepcopy(suppression.SUPPRESSION_LIST)

    yield

    error_center.SAMPLE_ERRORS[:] = original_errors
    suppression.SUPPRESSION_LIST[:] = original_suppressions
=======
@pytest.fixture
def authenticated_user():
    """Override the current user dependency for role-based API tests."""
    from backend.app.core.security import get_current_user

    previous_override = app.dependency_overrides.get(get_current_user)
    had_previous_override = get_current_user in app.dependency_overrides

    def set_user(user):
        app.dependency_overrides[get_current_user] = lambda: user

    try:
        yield set_user
    finally:
        if had_previous_override:
            app.dependency_overrides[get_current_user] = previous_override
        else:
            app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def isolated_api_state():
    """Restore mutable API sample data after each test."""
    import copy
    from backend.app.api.v1.error_center import SAMPLE_ERRORS

    original_errors = copy.deepcopy(SAMPLE_ERRORS)

    try:
        yield
    finally:
        SAMPLE_ERRORS[:] = original_errors
<<<<<<< HEAD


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
=======
>>>>>>> upstream/main
>>>>>>> e1279965cbbae6c3e5f93179007520dba1870c9e
