"""
Tests for core.auth_client.create_student_auth()'s return value.

create_student_auth() used to return None unconditionally and discard
auth-service's response. It now returns the real default password
auth-service assigned (Optional[str]) so callers can surface it instead of
assuming/hardcoding a value that can silently drift out of sync with
auth-service's own STUDENT_DEFAULT_PASSWORD setting (the root cause of the
default-password-drift incident this was patched for).

These tests mock core.auth_client._call directly (the function's only
collaborator) rather than hitting the network, matching how _call itself is
exercised elsewhere in this codebase only indirectly through its public
wrappers.
"""

from unittest.mock import patch

from core.auth_client import create_student_auth


def test_create_student_auth_returns_password_from_response():
    """Positive case: auth-service's response includes the password — it
    must be returned to the caller unchanged."""
    fake_response = {
        "success": True,
        "message": "Created",
        "data": {"student_id": "STU001", "password": "ANITS@123"},
    }
    with patch("core.auth_client._call", return_value=fake_response) as mock_call:
        result = create_student_auth(
            user_id="11111111-1111-1111-1111-111111111111",
            student_id="STU001",
            institution_id="22222222-2222-2222-2222-222222222222",
        )
    assert result == "ANITS@123"
    mock_call.assert_called_once()


def test_create_student_auth_returns_none_when_password_field_missing():
    """
    Edge case: an older/mismatched auth-service build whose response has a
    data object but no password field. Must return None gracefully rather
    than raising — the auth account was still created successfully, and a
    missing password is something callers already handle (fallback text),
    not a reason to fail the whole student-creation flow.
    """
    fake_response = {
        "success": True,
        "message": "Created",
        "data": {"student_id": "STU002"},
    }
    with patch("core.auth_client._call", return_value=fake_response):
        result = create_student_auth(
            user_id="33333333-3333-3333-3333-333333333333",
            student_id="STU002",
            institution_id="22222222-2222-2222-2222-222222222222",
        )
    assert result is None


def test_create_student_auth_returns_none_when_data_key_missing():
    """
    Edge case: a response with no "data" key at all (e.g. success_response()
    omits "data" entirely when its data argument is None — see
    core/responses.py). (response.get("data") or {}) must not raise
    AttributeError on None, and must fall back to None cleanly.
    """
    fake_response = {"success": True, "message": "Created"}
    with patch("core.auth_client._call", return_value=fake_response):
        result = create_student_auth(
            user_id="44444444-4444-4444-4444-444444444444",
            student_id="STU003",
            institution_id="22222222-2222-2222-2222-222222222222",
        )
    assert result is None
