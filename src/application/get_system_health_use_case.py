"""Application use case for retrieving a system health snapshot."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.models import SystemHealthSnapshot
    from src.domain.ports import SystemHealthChecker


class GetSystemHealthUseCase:
    """Delegate system-health collection to the configured runtime checker."""

    def __init__(self, health_checker: SystemHealthChecker) -> None:
        self._health_checker = health_checker

    def execute(self) -> SystemHealthSnapshot:
        return self._health_checker.check_health()
