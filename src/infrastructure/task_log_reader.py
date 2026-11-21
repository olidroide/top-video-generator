"""Infrastructure adapter for reading task log files."""

from __future__ import annotations

from pathlib import Path

from src.domain.models import TaskLogLine
from src.shared.log_utils import read_log_lines_since


class TaskLogReader:
    """Read and translate classified task log lines into domain models."""

    def __init__(self, log_file_path: str | Path) -> None:
        self._log_path = Path(log_file_path)

    def read_log_lines_since(
        self,
        since_timestamp: float | None,
        *,
        max_lines: int = 80,
    ) -> list[TaskLogLine]:
        raw_lines = read_log_lines_since(
            self._log_path,
            since_timestamp,
            max_lines=max_lines,
        )
        return [TaskLogLine(text=line["text"], level=line["level"]) for line in raw_lines]
