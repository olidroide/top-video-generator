"""Application use case for toggling publisher state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.shared.logging import get_logger

if TYPE_CHECKING:
    from src.domain.ports import PublisherStateStore

logger = get_logger(__name__)
_VALID_PUBLISHER_SLUGS = frozenset({"youtube", "tiktok", "instagram"})


class TogglePublisherUseCase:
    """Validate and toggle persisted publisher enablement."""

    def __init__(self, publisher_state_store: PublisherStateStore) -> None:
        self._publisher_state_store = publisher_state_store

    def execute(self, slug: str) -> bool:
        normalized_slug = slug.strip().lower()
        if normalized_slug not in _VALID_PUBLISHER_SLUGS:
            raise ValueError(f"Unsupported publisher '{slug}'.")

        enabled = not self._publisher_state_store.is_enabled(normalized_slug)
        self._publisher_state_store.set_enabled(normalized_slug, enabled)
        logger.info(
            "admin.publisher_toggled",
            slug=normalized_slug,
            enabled=enabled,
        )
        return enabled
