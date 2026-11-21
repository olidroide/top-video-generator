"""Tests for admin publisher status use case."""

from __future__ import annotations

from unittest.mock import MagicMock

from src.application.get_admin_publishers_use_case import GetAdminPublishersUseCase
from src.domain.models import Release


def test_execute_returns_status_for_all_publishers() -> None:
    publisher_state_reader = MagicMock(spec=["is_enabled", "get_all"])
    publisher_state_reader.is_enabled.side_effect = lambda slug: slug != "tiktok"
    release_store = MagicMock(spec=["get_latest_release"])
    release_store.get_latest_release.side_effect = lambda *, platform, **_: {
        "YOUTUBE": Release(platform="YOUTUBE", published_at=100.0),
        "TIKTOK": None,
        "INSTAGRAM": Release(platform="INSTAGRAM", published_at=0.0),
    }.get(platform)

    use_case = GetAdminPublishersUseCase(
        publisher_state_reader=publisher_state_reader,
        release_store=release_store,
        youtube_configured=True,
        tiktok_configured=False,
        instagram_configured=True,
    )

    result = use_case.execute()

    assert [(status.slug, status.enabled, status.oauth_configured) for status in result.publishers] == [
        ("youtube", True, True),
        ("tiktok", False, False),
        ("instagram", True, True),
    ]
    assert [status.latest_publish_timestamp for status in result.publishers] == [100.0, None, 0.0]
    assert release_store.get_latest_release.call_count == 3
    assert release_store.get_latest_release.call_args_list[0].kwargs == {
        "platform": "YOUTUBE",
        "release_kind": "DAILY_VERTICAL",
    }
