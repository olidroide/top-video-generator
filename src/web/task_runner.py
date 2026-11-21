"""Web delivery adapter for resolving admin background task runners."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol

AdminTaskRunner = Callable[[], Awaitable[bool]]


class AdminTaskRunnerResolver(Protocol):
    """Resolve a validated admin task into a schedulable runner."""

    def resolve(
        self,
        method: str,
        force: bool,
        normalized_publisher: str | None,
    ) -> AdminTaskRunner: ...


class EntrypointAdminTaskRunnerResolver:
    """Resolve runners while keeping entrypoint imports outside route modules."""

    def resolve(
        self,
        method: str,
        force: bool,
        normalized_publisher: str | None,
    ) -> AdminTaskRunner:
        if method == "fetch":
            from src.entrypoints.fetch_data import main_async as fetch_main_async

            async def _run_fetch_task() -> bool:
                return await fetch_main_async(force_fetch=force)

            return _run_fetch_task

        if method == "daily":
            from src.entrypoints.publish_vertical import main_async as publish_vertical_main_async

            async def _run_daily_task() -> bool:
                return await publish_vertical_main_async(
                    target_publishers=(normalized_publisher,) if normalized_publisher else None,
                )

            return _run_daily_task

        if method == "weekly":
            from src.entrypoints.publish_video import main_async as publish_weekly_main_async

            async def _run_weekly_task() -> bool:
                return await publish_weekly_main_async()

            return _run_weekly_task

        msg = f"Unsupported task method '{method}'"
        raise ValueError(msg)
