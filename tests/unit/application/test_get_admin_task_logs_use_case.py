from __future__ import annotations

import pytest

from src.application.get_admin_task_logs_use_case import GetAdminTaskLogsUseCase
from src.application.get_admin_task_status_use_case import TaskStatusResult
from src.domain.models import TaskLogLine


class _TaskLogReaderStub:
    def __init__(self) -> None:
        self.since_timestamp: float | None = None
        self.max_lines: int | None = None

    def read_log_lines_since(
        self,
        since_timestamp: float | None,
        *,
        max_lines: int = 80,
    ) -> list[TaskLogLine]:
        self.since_timestamp = since_timestamp
        self.max_lines = max_lines
        return [TaskLogLine(text="line", level="info")]


class _TaskStatusUseCaseStub:
    def __init__(self, status: str | None, started_at: float | None) -> None:
        self.status = status
        self.started_at = started_at

    def execute(self) -> TaskStatusResult:
        return TaskStatusResult(
            fetch_last_timestamp=None,
            daily_last_timestamp=None,
            weekly_last_timestamp=None,
            latest_status_by_method={"daily": self.status} if self.status else {},
        )

    def get_task_started_at(self, _method: str) -> float | None:
        return self.started_at


def test_get_admin_task_logs_validates_method_and_returns_stable_snapshot() -> None:
    reader = _TaskLogReaderStub()
    status_use_case = _TaskStatusUseCaseStub("queued", 1234.5)

    snapshot = GetAdminTaskLogsUseCase(reader, status_use_case).execute("daily")

    assert snapshot.logs_slot_id == "task-logs-daily-vertical"
    assert snapshot.task_complete is False
    assert snapshot.lines[0].text == "line"
    assert reader.since_timestamp == 1234.5
    assert reader.max_lines == 80


def test_get_admin_task_logs_marks_terminal_status_complete() -> None:
    reader = _TaskLogReaderStub()
    status_use_case = _TaskStatusUseCaseStub("success", None)

    snapshot = GetAdminTaskLogsUseCase(reader, status_use_case).execute("daily")

    assert snapshot.task_complete is True


def test_get_admin_task_logs_rejects_invalid_method() -> None:
    reader = _TaskLogReaderStub()
    status_use_case = _TaskStatusUseCaseStub(None, None)
    use_case = GetAdminTaskLogsUseCase(reader, status_use_case)

    with pytest.raises(ValueError, match="Invalid task method"):
        use_case.execute("invalid")
