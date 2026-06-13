"""Tests for freshness + confidence banding."""

from datetime import datetime, timedelta, timezone

from app.services.freshness import confidence_from_sample, freshness_for


def test_freshness_unknown_when_none():
    f = freshness_for(None)
    assert f.label == "unknown"
    assert f.is_stale is True


def test_freshness_recent_not_stale():
    dt = datetime.now(timezone.utc) - timedelta(seconds=30)
    f = freshness_for(dt, stale_after_s=3600)
    assert f.label == "just now"
    assert f.is_stale is False


def test_freshness_old_is_stale():
    dt = datetime.now(timezone.utc) - timedelta(days=3)
    f = freshness_for(dt, stale_after_s=3600)
    assert f.is_stale is True
    assert f.label.endswith("d ago")


def test_confidence_bands():
    assert confidence_from_sample(None, None) == "insufficient"
    assert confidence_from_sample(2, 180) == "low"
    assert confidence_from_sample(12, 1000) == "medium"
    assert confidence_from_sample(30, 2500) == "high"


def test_stale_caps_confidence():
    # High sample but stale data is demoted a notch.
    assert confidence_from_sample(30, 2500, stale=True) == "medium"
    assert confidence_from_sample(12, 1000, stale=True) == "low"
