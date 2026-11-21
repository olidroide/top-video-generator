from __future__ import annotations

import pytest

from src.application.toggle_publisher_use_case import TogglePublisherUseCase


class _PublisherStateStoreStub:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.set_calls: list[tuple[str, bool]] = []

    def is_enabled(self, platform: str) -> bool:
        assert platform == "instagram"
        return self.enabled

    def set_enabled(self, platform: str, enabled: bool) -> None:
        self.set_calls.append((platform, enabled))


def test_toggle_publisher_returns_new_enabled_state() -> None:
    store = _PublisherStateStoreStub(enabled=True)

    enabled = TogglePublisherUseCase(store).execute("Instagram")

    assert enabled is False
    assert store.set_calls == [("instagram", False)]


def test_toggle_publisher_rejects_invalid_slug() -> None:
    store = _PublisherStateStoreStub(enabled=True)

    with pytest.raises(ValueError, match="Unsupported publisher"):
        TogglePublisherUseCase(store).execute("unknown")
