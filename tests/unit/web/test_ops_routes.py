"""Unit tests for web operational routes."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi.testclient import TestClient

from src.config.settings import AppSettings
from src.domain.models import HealthCheckItem, SystemHealthSnapshot
from src.web.dependencies import get_system_health_use_case
from src.web.main import create_app

app = create_app(AppSettings(yt_search_region_code="ES"))


@dataclass
class _HealthUseCaseStub:
    snapshot: SystemHealthSnapshot

    def execute(self) -> SystemHealthSnapshot:
        return self.snapshot


def test_health_returns_structured_checks() -> None:
    snapshot = SystemHealthSnapshot(
        status="healthy",
        version="1.2.3",
        checks={
            "ffmpeg": HealthCheckItem(name="ffmpeg", status="ok", message="available"),
            "templates": HealthCheckItem(name="templates", status="ok", message="present"),
            "database": HealthCheckItem(name="database", status="ok", message="accessible"),
            "timeseries": HealthCheckItem(name="timeseries", status="ok", message="fresh"),
        },
    )
    app.dependency_overrides[get_system_health_use_case] = lambda: _HealthUseCaseStub(snapshot)

    with TestClient(app) as client:
        response = client.get("/health")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert "status" in body
    assert "checks" in body
    assert set(body["checks"].keys()) == {"ffmpeg", "templates", "database", "timeseries"}


def test_metrics_routes_are_not_exposed() -> None:
    with TestClient(app) as client:
        read_response = client.get("/metrics")
        write_response = client.post("/metrics/increment/fetch")

    assert read_response.status_code == 404
    assert write_response.status_code == 404
