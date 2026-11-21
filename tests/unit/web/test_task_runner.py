"""Unit tests for admin task runner delivery resolution."""

from __future__ import annotations

from typing import Any

import pytest

from src.entrypoints import fetch_data, publish_vertical, publish_video
from src.web.task_runner import EntrypointAdminTaskRunnerResolver


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "force", "publisher", "expected_call"),
    [
        ("fetch", True, None, ("fetch", True)),
        ("daily", False, "instagram", ("daily", ("instagram",))),
        ("weekly", False, None, ("weekly",)),
    ],
)
async def test_resolver_binds_entrypoint_arguments(
    monkeypatch,
    method: str,
    force: bool,
    publisher: str | None,
    expected_call: tuple[Any, ...],
) -> None:
    calls: list[tuple[Any, ...]] = []

    async def _fetch(*, force_fetch: bool = False) -> bool:
        calls.append(("fetch", force_fetch))
        return True

    async def _daily(*, target_publishers: tuple[str, ...] | None = None) -> bool:
        calls.append(("daily", target_publishers))
        return True

    async def _weekly() -> bool:
        calls.append(("weekly",))
        return True

    monkeypatch.setattr(fetch_data, "main_async", _fetch)
    monkeypatch.setattr(publish_vertical, "main_async", _daily)
    monkeypatch.setattr(publish_video, "main_async", _weekly)

    runner = EntrypointAdminTaskRunnerResolver().resolve(method, force, publisher)

    assert await runner() is True
    assert calls == [expected_call]


def test_resolver_rejects_unsupported_method() -> None:
    with pytest.raises(ValueError, match="Unsupported task method 'unknown'"):
        EntrypointAdminTaskRunnerResolver().resolve("unknown", False, None)
