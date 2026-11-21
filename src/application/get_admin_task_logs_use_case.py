"""Application use case for reading live admin task logs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.domain.models import TaskLogSnapshot

if TYPE_CHECKING:
    from src.application.get_admin_task_status_use_case import GetAdminTaskStatusUseCase
    from src.domain.ports import TaskLogReader


_VALID_METHODS = frozenset({"fetch", "daily", "weekly"})
_LOG_SLOT_IDS = {
    "fetch": "task-logs-fetch-data",
    "daily": "task-logs-daily-vertical",
    "weekly": "task-logs-weekly-horizontal",
}


class GetAdminTaskLogsUseCase:
    """Combine task status and log-reader ports for the admin log fragment."""

    def __init__(
        self,
        task_log_reader: TaskLogReader,
        task_status_use_case: GetAdminTaskStatusUseCase,
        *,
        max_lines: int = 80,
    ) -> None:
        self._task_log_reader = task_log_reader
        self._task_status_use_case = task_status_use_case
        self._max_lines = max_lines

    def execute(self, method: str) -> TaskLogSnapshot:
        normalized_method = method.lower()
        if normalized_method not in _VALID_METHODS:
            raise ValueError(f"Invalid task method '{method}'.")

        started_at = self._task_status_use_case.get_task_started_at(normalized_method)
        status = self._task_status_use_case.execute().latest_status_by_method.get(normalized_method)
        task_complete = status not in ("queued", None)
        lines = self._task_log_reader.read_log_lines_since(
            started_at,
            max_lines=self._max_lines,
        )

        return TaskLogSnapshot(
            method=normalized_method,
            logs_slot_id=_LOG_SLOT_IDS[normalized_method],
            lines=tuple(lines),
            task_complete=task_complete,
        )
