"""Application use case for admin publisher status."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.domain.models import ReleaseKind

if TYPE_CHECKING:
    from src.domain.ports import PublisherStateReader, ReleaseStore


@dataclass(frozen=True)
class AdminPublisherStatus:
    """Publisher status used by the admin presentation layer."""

    slug: str
    name: str
    icon_class: str
    enabled: bool
    oauth_configured: bool
    latest_publish_timestamp: float | None


@dataclass(frozen=True)
class AdminPublishersStatusResult:
    """Point-in-time status for all admin publishers."""

    publishers: tuple[AdminPublisherStatus, ...]


class GetAdminPublishersUseCase:
    """Read persisted publisher state and latest daily release status."""

    def __init__(
        self,
        publisher_state_reader: PublisherStateReader,
        release_store: ReleaseStore,
        youtube_configured: bool,
        tiktok_configured: bool,
        instagram_configured: bool,
    ) -> None:
        self._publisher_state_reader = publisher_state_reader
        self._release_store = release_store
        self._oauth_configured_by_slug = {
            "youtube": youtube_configured,
            "tiktok": tiktok_configured,
            "instagram": instagram_configured,
        }

    def execute(self) -> AdminPublishersStatusResult:
        publishers: list[AdminPublisherStatus] = []
        for slug, name, icon_class in (
            ("youtube", "YouTube", "fab fa-youtube"),
            ("tiktok", "TikTok", "fab fa-tiktok"),
            ("instagram", "Instagram", "fab fa-instagram"),
        ):
            latest_release = self._release_store.get_latest_release(
                platform=slug.upper(),
                release_kind=ReleaseKind.DAILY_VERTICAL.value,
            )
            publishers.append(
                AdminPublisherStatus(
                    slug=slug,
                    name=name,
                    icon_class=icon_class,
                    enabled=self._publisher_state_reader.is_enabled(slug),
                    oauth_configured=self._oauth_configured_by_slug[slug],
                    latest_publish_timestamp=(latest_release.published_at if latest_release is not None else None),
                )
            )
        return AdminPublishersStatusResult(publishers=tuple(publishers))
