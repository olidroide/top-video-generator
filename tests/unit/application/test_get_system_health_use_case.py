from __future__ import annotations

from src.application.get_system_health_use_case import GetSystemHealthUseCase
from src.domain.models import HealthCheckItem, SystemHealthSnapshot


class _HealthCheckerStub:
    def __init__(self, snapshot: SystemHealthSnapshot) -> None:
        self.snapshot = snapshot

    def check_health(self) -> SystemHealthSnapshot:
        return self.snapshot


def test_get_system_health_delegates_to_checker() -> None:
    snapshot = SystemHealthSnapshot(
        status="healthy",
        checks={
            "ffmpeg": HealthCheckItem(name="ffmpeg", status="ok", message="available"),
        },
    )

    result = GetSystemHealthUseCase(_HealthCheckerStub(snapshot)).execute()

    assert result == snapshot
