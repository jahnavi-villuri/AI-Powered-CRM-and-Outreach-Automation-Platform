
from unittest.mock import MagicMock, patch

import pytest

from backend.app.services.followup_service import cancel_pending_followups


def run_cancel(**kwargs):
    cursor = MagicMock()
    cursor.rowcount = 2

    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor

    db_context = MagicMock()
    db_context.__enter__.return_value = connection

    with patch(
        "backend.app.services.followup_service.transaction",
        return_value=db_context,
    ):
        result = cancel_pending_followups(**kwargs)

    return result, cursor


def test_reply_cancels_pending_messages_for_recipient():
    result, cursor = run_cancel(reason="replied", recipient="HR@Acme.example.com")

    assert result == 2
    sql, params = cursor.execute.call_args[0]
    assert "status = 'cancelled'" in sql
    assert "status = 'queued'" in sql
    assert "LOWER(recipient) = %s" in sql
    assert params == ("hr@acme.example.com",)


def test_bounce_cancels_pending_messages_for_recipient():
    result, cursor = run_cancel(reason="bounced", recipient="hr@acme.example.com")

    assert result == 2
    cursor.execute.assert_called_once()


def test_unsubscribe_cancels_pending_messages_for_recipient():
    result, cursor = run_cancel(reason="unsubscribed", recipient="hr@acme.example.com")

    assert result == 2
    cursor.execute.assert_called_once()


def test_campaign_paused_cancels_pending_messages_for_campaign():
    result, cursor = run_cancel(reason="campaign_paused", campaign_id="campaign-123")

    assert result == 2
    sql, params = cursor.execute.call_args[0]
    assert "campaign_drafts WHERE campaign_id = %s" in sql
    assert params == ("campaign-123",)


def test_cancels_pending_messages_for_opportunity():
    result, cursor = run_cancel(reason="replied", opportunity_id="opp-123")

    assert result == 2
    sql, params = cursor.execute.call_args[0]
    assert "campaign_drafts WHERE opportunity_id = %s" in sql
    assert params == ("opp-123",)


def test_invalid_reason_is_rejected():
    with pytest.raises(ValueError, match="reason must be one of"):
        cancel_pending_followups(reason="made_up", recipient="hr@acme.example.com")


def test_no_scope_is_rejected():
    with pytest.raises(ValueError, match="Exactly one of"):
        cancel_pending_followups(reason="replied")


def test_multiple_scopes_is_rejected():
    with pytest.raises(ValueError, match="Exactly one of"):
        cancel_pending_followups(
            reason="replied",
            recipient="hr@acme.example.com",
            campaign_id="campaign-123",
        )


def test_runs_inside_caller_supplied_connection_without_opening_new_transaction():
    cursor = MagicMock()
    cursor.rowcount = 1

    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor

    with patch("backend.app.services.followup_service.transaction") as transaction_mock:
        result = cancel_pending_followups(
            reason="bounced", recipient="hr@acme.example.com", connection=connection,
        )

    assert result == 1
    transaction_mock.assert_not_called()
