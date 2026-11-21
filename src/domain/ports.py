from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, TypeVar

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date, datetime

    from .models import (
        CanonicalVideo,
        DataSourceType,
        IntegrationCheckResult,
        IntegrationPlatform,
        Platform,
        PublishingResult,
        Release,
        SystemHealthSnapshot,
        TaskLogLine,
        TaskMethod,
        TaskRunState,
        TaskRunStatus,
        TikTokAuth,
        Video,
        VideoPoint,
        VideoVerificationResult,
        YtAuth,
    )

OAuthResultT_co = TypeVar("OAuthResultT_co", bound=BaseModel, covariant=True)


class TrendingVideoFetcher(Protocol):
    async def fetch_trending_videos(
        self,
        *,
        region: str,
        date: str | None = None,
        limit: int = 50,
    ) -> list[CanonicalVideo]: ...

    async def fetch_video_details_batch(self, video_ids: list[str]) -> list[CanonicalVideo]: ...


class VideoPublisher(Protocol):
    @property
    def platform_name(self) -> Platform: ...

    @property
    def is_enabled(self) -> bool: ...

    async def publish_video(
        self,
        video_list: Sequence[CanonicalVideo],
        file_path: str,
        title: str,
        description: str,
    ) -> PublishingResult: ...


class IntegrationChecker(Protocol):
    @property
    def platform_name(self) -> IntegrationPlatform: ...

    @property
    def is_configured(self) -> bool: ...

    @property
    def is_publish_target(self) -> bool: ...

    async def check_connection(self) -> IntegrationCheckResult: ...


class TimeSeriesReader(Protocol):
    def get_last_timestamp(self) -> datetime | None: ...

    def get_video_points_by_date_range(self, start_time: datetime, end_time: datetime) -> list[VideoPoint]: ...


class TimeSeriesWriter(Protocol):
    def add_video_point(self, video_point: VideoPoint) -> None: ...


class TimeSeriesStore(TimeSeriesReader, TimeSeriesWriter, Protocol): ...


class OperationalMetricsWriter(Protocol):
    def record_metric_event(
        self,
        *,
        stage: str,
        is_error: bool,
        event_time: datetime | None = None,
    ) -> None: ...


class OperationalMetricsReader(Protocol):
    def get_metric_counts(self, *, start_time: datetime, end_time: datetime) -> dict[str, dict[str, int]]: ...


class VideoMetadataReader(Protocol):
    def get(self, video_id: str) -> CanonicalVideo | None: ...


class VideoMetadataWriter(Protocol):
    def upsert(self, video: CanonicalVideo) -> None: ...


class VideoMetadataStore(VideoMetadataReader, VideoMetadataWriter, Protocol): ...


class AuthCredentialStore(Protocol):
    def get_tiktok_auth(self, client_id: str) -> TikTokAuth | None: ...

    def get_yt_auth(self, client_id: str) -> YtAuth | None: ...

    def add_or_update_tiktok_auth(self, tiktok_auth: TikTokAuth) -> TikTokAuth: ...

    def add_or_update_yt_auth(self, yt_auth: YtAuth) -> YtAuth: ...


class ReleaseDateValidator(Protocol):
    def is_release_at_date(self, platform: str, release_date: date) -> bool: ...


class ReleaseStore(Protocol):
    def get_release(self, platform: str, client_id: str, release_kind: str | None = None) -> Release | None: ...

    def get_latest_release(self, platform: str, release_kind: str | None = None) -> Release | None: ...

    def is_release_at_date(self, platform: str, release_date: date, release_kind: str | None = None) -> bool: ...

    def add_or_update_release(self, release: Release) -> Release: ...


class TaskRunStateWriter(Protocol):
    def record_task_event(
        self,
        *,
        task_method: TaskMethod,
        status: TaskRunStatus,
        error_message: str | None = None,
        event_time: datetime | None = None,
    ) -> None: ...


class TaskRunStateReader(Protocol):
    def get_latest_task_event(
        self,
        *,
        task_method: TaskMethod,
        status: TaskRunStatus | None = None,
    ) -> TaskRunState | None: ...

    def get_task_events_since(
        self,
        *,
        task_method: TaskMethod,
        since: datetime,
    ) -> list[TaskRunState]: ...


class VerticalVideoPipeline(Protocol):
    async def build_vertical_video(self, video_list: Sequence[Video]) -> str: ...


class HorizontalVideoPipeline(Protocol):
    async def build_horizontal_video(self, video_list: Sequence[Video]) -> tuple[str, str]: ...


class WeeklyYouTubeUploader(Protocol):
    async def upload_weekly_video(
        self,
        *,
        video_path: str,
        title: str,
        description: str,
        thumbnail_path: str,
        playlist_id: str | None,
        tags: list[str],
    ) -> str | None: ...


class VideoPublishExecutor(Protocol):
    async def publish(
        self,
        publisher: VideoPublisher,
        video_list: Sequence[CanonicalVideo],
        file_path: str,
        title: str,
        description: str,
    ) -> PublishingResult: ...


class OAuthProvider(Protocol[OAuthResultT_co]):
    async def step_1_get_authentication_url(self, state: str | None = None) -> str: ...

    async def step_2_exchange_code_authentication(self, authorization_value: str) -> OAuthResultT_co: ...


class VideoVerifier(Protocol):
    @property
    def platform_name(self) -> str: ...

    async def verify(self, release_id: str) -> VideoVerificationResult: ...


class DataSource(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def source_type(self) -> DataSourceType: ...

    @property
    def is_configured(self) -> bool: ...

    async def check_connection(self) -> IntegrationCheckResult: ...


class PublisherStateReader(Protocol):
    def is_enabled(self, platform: str) -> bool: ...

    def get_all(self) -> dict[str, bool]: ...


class PublisherStateWriter(Protocol):
    def set_enabled(self, platform: str, enabled: bool) -> None: ...


class PublisherStateStore(PublisherStateReader, PublisherStateWriter, Protocol): ...


class SystemHealthChecker(Protocol):
    def check_health(self) -> SystemHealthSnapshot: ...


class TaskLogReader(Protocol):
    def read_log_lines_since(
        self,
        since_timestamp: float | None,
        *,
        max_lines: int = 80,
    ) -> list[TaskLogLine]: ...
