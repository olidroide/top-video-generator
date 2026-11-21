"""Runtime system-health adapter."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING

from src.domain.models import HealthCheckItem, SystemHealthSnapshot

if TYPE_CHECKING:
    from src.config.settings import AppSettings
    from src.domain.ports import TimeSeriesReader


class RuntimeHealthChecker:
    """Check external binaries, templates, database, and data freshness."""

    def __init__(self, settings: AppSettings, timeseries_reader: TimeSeriesReader) -> None:
        self._settings = settings
        self._timeseries_reader = timeseries_reader

    def check_health(self) -> SystemHealthSnapshot:
        checks = {
            "ffmpeg": self._check_ffmpeg(),
            "templates": self._check_templates(),
            "database": self._check_database(),
            "timeseries": self._check_timeseries(),
        }
        overall_status = "healthy" if all(item.status in {"ok", "warning"} for item in checks.values()) else "unhealthy"
        return SystemHealthSnapshot(
            status=overall_status,
            version=self._get_app_version(),
            checks=checks,
        )

    def _check_ffmpeg(self) -> HealthCheckItem:
        try:
            ffmpeg_path = shutil.which("ffmpeg")
            if not ffmpeg_path:
                return HealthCheckItem(name="ffmpeg", status="error", message="ffmpeg not found")

            result = subprocess.run(  # noqa: S603
                [ffmpeg_path, "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return HealthCheckItem(
                name="ffmpeg",
                status="ok" if result.returncode == 0 else "error",
                message="ffmpeg available" if result.returncode == 0 else "ffmpeg error",
            )
        except Exception as exc:  # noqa: BLE001
            return HealthCheckItem(name="ffmpeg", status="error", message=f"ffmpeg not found: {exc}")

    def _check_templates(self) -> HealthCheckItem:
        required_files = [
            self._settings.video_template_file,
            self._settings.video_template_vertical_file,
            self._settings.video_template_thumbnail_file,
            self._settings.video_template_thumbnail_font_file,
        ]
        required_paths = [file_path for file_path in required_files if file_path]
        missing = [file_path for file_path in required_paths if not Path(file_path).exists()]

        return HealthCheckItem(
            name="templates",
            status="ok" if not missing else "error",
            message="All templates present" if not missing else f"Missing templates: {missing}",
        )

    def _check_database(self) -> HealthCheckItem:
        try:
            end_time = datetime.now(UTC)
            self._timeseries_reader.get_video_points_by_date_range(end_time - timedelta(days=1), end_time)
            return HealthCheckItem(name="database", status="ok", message="Database accessible")
        except Exception as exc:  # noqa: BLE001
            return HealthCheckItem(name="database", status="error", message=f"Database error: {exc}")

    def _check_timeseries(self) -> HealthCheckItem:
        try:
            last_timestamp = self._timeseries_reader.get_last_timestamp()
            if last_timestamp is None:
                return HealthCheckItem(name="timeseries", status="warning", message="No timeseries data recorded")

            age = datetime.now(UTC) - last_timestamp
            if age > timedelta(hours=24):
                return HealthCheckItem(
                    name="timeseries",
                    status="warning",
                    message=f"Last data point {age.days}d ago",
                )
            return HealthCheckItem(name="timeseries", status="ok", message="Timeseries data fresh")
        except Exception as exc:  # noqa: BLE001
            return HealthCheckItem(
                name="timeseries",
                status="error",
                message=f"Timeseries check error: {exc}",
            )

    @staticmethod
    def _get_app_version() -> str:
        try:
            return version("top-video-generator")
        except PackageNotFoundError:
            return "0.0.0"
