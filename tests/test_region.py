"""Unit tests for YouTube regionRestriction availability (allowed whitelist vs blocked blacklist vs unrestricted)."""

from __future__ import annotations

from backend.services.region import is_upload_available_in_country


def test_unrestricted_worldwide() -> None:
    assert is_upload_available_in_country(None, None, "US") is True
    assert is_upload_available_in_country(None, None, "DE") is True
    assert is_upload_available_in_country(None, [], "JP") is True
    assert is_upload_available_in_country(None, None, "ALL") is True


def test_allowed_whitelist() -> None:
    allowed = ["US", "CA", "GB"]
    assert is_upload_available_in_country(allowed, None, "US") is True
    assert is_upload_available_in_country(allowed, None, "ca") is True
    assert is_upload_available_in_country(allowed, None, "DE") is False
    assert is_upload_available_in_country(allowed, None, "IN") is False
    assert is_upload_available_in_country(allowed, None, "ALL") is True


def test_empty_allowed_whitelist_blocks_specific_countries() -> None:
    assert is_upload_available_in_country([], None, "US") is False
    assert is_upload_available_in_country([], None, "ALL") is True


def test_blocked_blacklist() -> None:
    blocked = ["DE", "AT"]
    assert is_upload_available_in_country(None, blocked, "US") is True
    assert is_upload_available_in_country(None, blocked, "IN") is True
    assert is_upload_available_in_country(None, blocked, "DE") is False
    assert is_upload_available_in_country(None, blocked, "at") is False
    assert is_upload_available_in_country(None, blocked, "ALL") is True


def test_combined_whitelist_and_blacklist() -> None:
    assert is_upload_available_in_country(["US", "CA", "DE"], ["DE"], "US") is True
    assert is_upload_available_in_country(["US", "CA", "DE"], ["DE"], "DE") is False
    assert is_upload_available_in_country(["US", "CA", "DE"], ["DE"], "FR") is False
