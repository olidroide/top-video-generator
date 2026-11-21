from __future__ import annotations

from datetime import datetime

from src.config.settings import AppSettings
from src.domain.models import HealthCheckItem
from src.infrastructure.runtime_health_checker import RuntimeHealthChecker


class _TimeseriesReaderStub:
    def get_last_timestamp(self) -> datetime | None:
        return None

    def get_video_points_by_date_range(
        self,
        _start: datetime,
        _end: datetime,
    ) -> tuple[object, ...]:
        return ()


def test_timeseries_warning_keeps_overall_health_healthy(monkeypatch) -> None:
    checker = RuntimeHealthChecker(
        AppSettings(yt_search_region_code="ES"),
        _TimeseriesReaderStub(),
    )
    monkeypatch.setattr(
        checker,
        "_check_ffmpeg",
        lambda: HealthCheckItem(name="ffmpeg", status="ok", message="available"),
    )
    monkeypatch.setattr(
        checker,
        "_check_templates",
        lambda: HealthCheckItem(name="templates", status="ok", message="present"),
    )
    monkeypatch.setattr(
        checker,
        "_check_database",
        lambda: HealthCheckItem(name="database", status="ok", message="accessible"),
    )
    monkeypatch.setattr(
        checker,
        "_check_timeseries",
        lambda: HealthCheckItem(name="timeseries", status="warning", message="No data"),
    )

    snapshot = checker.check_health()

    assert snapshot.status == "healthy"
    assert snapshot.checks["timeseries"].status == "warning"
