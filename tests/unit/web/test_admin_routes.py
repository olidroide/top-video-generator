"""Unit tests for admin routes."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from src.application.get_admin_publishers_use_case import (
    AdminPublishersStatusResult,
    AdminPublisherStatus,
)
from src.application.get_admin_task_status_use_case import TaskStatusResult
from src.application.get_operational_metrics_use_case import OperationalMetricsResult
from src.application.get_setup_page_use_case import GetSetupPageResult
from src.application.trigger_admin_task_use_case import TriggerAdminTaskRequest, TriggerAdminTaskResult
from src.config.settings import AppSettings
from src.domain.models import (
    HealthCheckItem,
    IntegrationCheckResult,
    IntegrationCheckStatus,
    IntegrationPlatform,
    SystemHealthSnapshot,
    TaskLogSnapshot,
    TikTokAuth,
)
from src.web.dependencies import (
    get_admin_publishers_use_case,
    get_admin_task_logs_use_case,
    get_admin_task_runner_resolver,
    get_admin_task_status_use_case,
    get_check_platform_connection_use_case,
    get_operational_metrics_use_case,
    get_setup_page_use_case,
    get_system_health_use_case,
    get_toggle_publisher_use_case,
    get_trigger_admin_task_use_case,
)
from src.web.main import create_app


def _login_admin(client: TestClient) -> object:
    login_page = client.get("/admin/login")
    match = re.search(r'name="csrf_token" value="([^"]+)"', login_page.text)
    assert match is not None
    csrf_token = match.group(1)
    client.headers["X-CSRF-Token"] = csrf_token
    client.headers["HX-Request"] = "true"
    return client.post(
        "/admin/login",
        data={"password": "admin-pass", "csrf_token": csrf_token},
        follow_redirects=False,
    )


def _assert_htmx_v4_disable_contract(markup: str, expected_actions: tuple[str, ...]) -> None:
    assert "hx-disabled-elt" not in markup
    disabled_controls = [
        control
        for control in re.findall(r"<(?:button|input)\b[^>]*>", markup, flags=re.DOTALL)
        if 'hx-disable="this"' in control
    ]
    assert len(disabled_controls) == len(expected_actions)
    for action in expected_actions:
        assert any(action in control for control in disabled_controls)


@dataclass
class _SetupPageUseCaseStub:
    result: GetSetupPageResult

    async def execute(self, _request: object) -> GetSetupPageResult:
        return self.result


@dataclass
class _TriggerAdminTaskUseCaseStub:
    completed_methods: list[str]
    failed_methods: list[tuple[str, str]]

    def preflight(self, request: TriggerAdminTaskRequest) -> TriggerAdminTaskResult:
        return TriggerAdminTaskResult(
            queued=True,
            message=f"Task '{request.task_method}' scheduled. Background execution will begin shortly.",
            normalized_publisher=request.publisher.lower() if request.publisher else None,
        )

    def execute(self, request: TriggerAdminTaskRequest) -> TriggerAdminTaskResult:
        return self.preflight(request)

    async def execute_tracked(
        self,
        request: TriggerAdminTaskRequest,
        task,
    ) -> bool:
        preflight = self.preflight(request)
        if not preflight.queued:
            return False
        acquired = await task()
        if acquired is False:
            self.mark_failed(
                task_method=request.task_method,
                error_message="Task skipped because the execution lock is busy.",
            )
            return False
        self.mark_completed(task_method=request.task_method)
        return True

    def mark_completed(self, *, task_method: str) -> None:
        self.completed_methods.append(task_method)

    def mark_failed(self, *, task_method: str, error_message: str) -> None:
        self.failed_methods.append((task_method, error_message))


@dataclass
class _CheckPlatformConnectionUseCaseStub:
    result: IntegrationCheckResult
    requests: list[object] = field(default_factory=list)

    async def execute(self, request: object) -> IntegrationCheckResult:
        self.requests.append(request)
        return self.result


@dataclass
class _OperationalMetricsUseCaseStub:
    result: OperationalMetricsResult

    def execute(self) -> OperationalMetricsResult:
        return self.result


@dataclass
class _SystemHealthUseCaseStub:
    snapshot: SystemHealthSnapshot

    def execute(self) -> SystemHealthSnapshot:
        return self.snapshot


@dataclass
class _AdminTaskStatusUseCaseStub:
    result: TaskStatusResult

    def execute(self) -> TaskStatusResult:
        return self.result

    def get_task_started_at(self, _task_method: str) -> float | None:
        return None


@dataclass
class _AdminTaskLogsUseCaseStub:
    def execute(self, method: str) -> TaskLogSnapshot:
        slot_ids = {
            "fetch": "task-logs-fetch-data",
            "daily": "task-logs-daily-vertical",
            "weekly": "task-logs-weekly-horizontal",
        }
        if method not in slot_ids:
            raise ValueError(f"Invalid task method '{method}'.")
        return TaskLogSnapshot(
            method=method,
            logs_slot_id=slot_ids[method],
            lines=(),
            task_complete=False,
        )


@dataclass
class _TogglePublisherUseCaseStub:
    enabled: bool = False
    slugs: list[str] = field(default_factory=list)

    def execute(self, slug: str) -> bool:
        self.slugs.append(slug)
        return self.enabled


@dataclass
class _AdminPublishersUseCaseStub:
    result: AdminPublishersStatusResult

    def execute(self) -> AdminPublishersStatusResult:
        return self.result


def _build_admin_publishers_status(enabled_by_slug: dict[str, bool] | None = None) -> AdminPublishersStatusResult:
    enabled = enabled_by_slug or {}
    return AdminPublishersStatusResult(
        publishers=(
            AdminPublisherStatus(
                slug="youtube",
                name="YouTube",
                icon_class="fab fa-youtube",
                enabled=enabled.get("youtube", False),
                oauth_configured=False,
                latest_publish_timestamp=None,
            ),
            AdminPublisherStatus(
                slug="tiktok",
                name="TikTok",
                icon_class="fab fa-tiktok",
                enabled=enabled.get("tiktok", False),
                oauth_configured=False,
                latest_publish_timestamp=None,
            ),
            AdminPublisherStatus(
                slug="instagram",
                name="Instagram",
                icon_class="fab fa-instagram",
                enabled=enabled.get("instagram", False),
                oauth_configured=True,
                latest_publish_timestamp=None,
            ),
        )
    )


class _AdminTaskRunnerResolverStub:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.resolve_requests: list[tuple[str, bool, str | None]] = []
        self.run_count = 0

    def resolve(
        self,
        method: str,
        force: bool,
        normalized_publisher: str | None,
    ) -> Callable[[], Awaitable[bool]]:
        self.resolve_requests.append((method, force, normalized_publisher))

        async def _run() -> bool:
            self.run_count += 1
            return self.result

        return _run


def _build_setup_result() -> GetSetupPageResult:
    return GetSetupPageResult(
        yt_authentication_url="https://yt.example/auth",
        yt_credentials=None,
        tiktok_authentication_url="https://tt.example/auth",
        tiktok_credentials=None,
        is_completed=False,
    )


def _build_check_result() -> IntegrationCheckResult:
    return IntegrationCheckResult(
        platform=IntegrationPlatform.INSTAGRAM,
        status=IntegrationCheckStatus.OK,
        is_configured=True,
        is_publish_target=True,
        message="Instagram session verified.",
    )


def _build_instagram_not_configured_check_result() -> IntegrationCheckResult:
    return IntegrationCheckResult(
        platform=IntegrationPlatform.INSTAGRAM,
        status=IntegrationCheckStatus.NOT_CONFIGURED,
        is_configured=False,
        is_publish_target=True,
        message="Missing Instagram credentials or dependency.",
    )


def _build_instagram_verified_check_result() -> IntegrationCheckResult:
    return IntegrationCheckResult(
        platform=IntegrationPlatform.INSTAGRAM,
        status=IntegrationCheckStatus.OK,
        is_configured=True,
        is_publish_target=True,
        message="Instagram session verified.",
    )


def test_admin_index_redirects_to_login_when_session_missing(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.get("/admin", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_admin_index_returns_503_when_admin_password_missing(monkeypatch) -> None:
    monkeypatch.delenv("TOP_MUSIC_ADMIN_PASSWORD", raising=False)
    app = create_app(
        AppSettings(
            yt_search_region_code="ES",
            app_secret_key="session-secret",
            admin_password=None,
        )
    )

    with TestClient(app) as client:
        response = client.get("/admin", follow_redirects=False)

    assert response.status_code == 503


def test_admin_login_accepts_admin_password_env_var(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status()
    )
    app.dependency_overrides[get_system_health_use_case] = lambda: _SystemHealthUseCaseStub(
        SystemHealthSnapshot(
            status="healthy",
            version="1.2.3",
            checks={
                "ffmpeg": HealthCheckItem(name="ffmpeg", status="ok", message="available"),
                "templates": HealthCheckItem(name="templates", status="ok", message="present"),
                "database": HealthCheckItem(name="database", status="ok", message="accessible"),
                "timeseries": HealthCheckItem(name="timeseries", status="ok", message="fresh"),
            },
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)

        dashboard_response = client.get("/admin")
        health_response = client.get("/admin/health/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert login_response.headers["location"] == "/admin"
    assert dashboard_response.status_code == 200
    assert "Data Connectors" in dashboard_response.text
    assert health_response.status_code == 200
    assert "v1.2.3" in health_response.text


def test_admin_login_rejects_invalid_csrf(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        client.get("/admin/login")
        response = client.post(
            "/admin/login",
            data={"password": "admin-pass", "csrf_token": "invalid"},
            follow_redirects=False,
        )

    assert response.status_code == 403
    assert "Invalid or expired security token." in response.text


def test_admin_logout_revokes_captured_session(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        login_response = _login_admin(client)
        captured_session = client.cookies["session"]
        logout_response = client.post(
            "/admin/logout",
            data={"csrf_token": client.headers["X-CSRF-Token"]},
            follow_redirects=False,
        )
        client.cookies.set("session", captured_session)
        replay_response = client.get("/admin", follow_redirects=False)

    assert login_response.status_code == 303
    assert logout_response.status_code == 303
    assert replay_response.status_code == 303
    assert replay_response.headers["location"] == "/admin/login"


@pytest.mark.parametrize(
    ("path", "target_id"),
    [
        ("/admin/tasks/fetch/trigger", "tasks-feedback"),
        ("/admin/connections/instagram/check", "platform-card-instagram"),
        ("/admin/publishers/instagram/toggle", "publisher-card-instagram"),
        ("/admin/publishers/instagram/check-auth", "publisher-card-instagram"),
    ],
)
def test_admin_mutation_rejects_invalid_csrf(monkeypatch, path: str, target_id: str) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    resolver = _AdminTaskRunnerResolverStub()
    check_use_case = _CheckPlatformConnectionUseCaseStub(_build_check_result())
    app.dependency_overrides[get_admin_task_runner_resolver] = lambda: resolver
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status(enabled_by_slug={"instagram": True})
    )
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: check_use_case

    with TestClient(app) as client:
        login_response = _login_admin(client)
        client.headers["X-CSRF-Token"] = "invalid"
        response = client.post(path)

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 403
    assert f'id="{target_id}"' in response.text
    assert 'role="alert"' in response.text
    assert 'aria-live="assertive"' in response.text
    assert "Invalid CSRF token" in response.text
    assert resolver.resolve_requests == []
    assert resolver.run_count == 0
    assert check_use_case.requests == []


def test_admin_status_requires_authenticated_session() -> None:
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.get("/admin/connections/status")

    assert response.status_code == 403
    assert 'id="admin-auth-error"' in response.text
    assert "Admin session expired or required." in response.text
    assert response.headers["hx-redirect"] == "/admin/login"


def test_admin_fragment_redirects_to_full_page_without_htmx(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        login_response = _login_admin(client)
        client.headers.pop("HX-Request", None)
        response = client.get("/admin/tasks/status", follow_redirects=False)

    assert login_response.status_code == 303
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"


def test_admin_fragment_returns_partial_with_htmx(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_task_status_use_case] = lambda: _AdminTaskStatusUseCaseStub(
        TaskStatusResult(
            fetch_last_timestamp=None,
            daily_last_timestamp=None,
            weekly_last_timestamp=None,
            latest_status_by_method={},
            timeline_data={},
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/tasks/status", headers={"HX-Request": "true"})

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert 'id="tasks-grid"' in response.text


def test_admin_status_returns_partial_when_authenticated(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())

    with TestClient(app) as client:
        login_response = _login_admin(client)
        status_response = client.get("/admin/connections/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert status_response.status_code == 200
    assert "connections-grid" in status_response.text
    assert "Check publish" in status_response.text
    assert "YouTube" in status_response.text


def test_admin_tiktok_connected_card_without_auth_url_has_no_reauth(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(
        AppSettings(
            yt_search_region_code="ES",
            app_secret_key="session-secret",
            tiktok_user_openid="tt-openid",
        )
    )
    setup_result = GetSetupPageResult(
        yt_authentication_url="https://yt.example/auth",
        yt_credentials=None,
        tiktok_authentication_url=None,
        tiktok_credentials=TikTokAuth(client_id="tt-session"),
        is_completed=True,
    )
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(setup_result)

    with TestClient(app) as client:
        login_response = _login_admin(client)
        status_response = client.get("/admin/connections/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert status_response.status_code == 200
    assert 'id="platform-card-tiktok"' in status_response.text
    assert "CONNECTED" in status_response.text
    assert "Re-auth" not in status_response.text
    assert 'href="#"' not in status_response.text


def test_admin_connection_check_returns_single_card_partial(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: _CheckPlatformConnectionUseCaseStub(
        _build_check_result()
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        check_response = client.post("/admin/connections/INSTAGRAM/check")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert check_response.status_code == 200
    assert "platform-card-instagram" in check_response.text
    _assert_htmx_v4_disable_contract(
        check_response.text,
        ('hx-post="/admin/connections/instagram/check"',),
    )
    assert "VERIFIED" in check_response.text
    assert "Instagram session verified." in check_response.text
    rendered_label = next(label for label in ("Check publish", "Check connection") if label in check_response.text)
    assert check_response.text.rindex(rendered_label) < check_response.text.index("platform-card__check-spinner")


def test_admin_connection_check_normalizes_uppercase_slug(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    check_use_case = _CheckPlatformConnectionUseCaseStub(_build_check_result())
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: check_use_case

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/connections/INSTAGRAM/check")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert 'id="platform-card-instagram"' in response.text
    assert len(check_use_case.requests) == 1


def test_admin_publisher_toggle_returns_single_publisher_card_fragment(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_toggle_publisher_use_case] = lambda: _TogglePublisherUseCaseStub(enabled=False)
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status(
            enabled_by_slug={
                "youtube": True,
                "tiktok": True,
                "instagram": False,
            }
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        toggle_response = client.post("/admin/publishers/instagram/toggle")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert toggle_response.status_code == 200
    assert "publisher-card-instagram" in toggle_response.text
    assert "publishers-grid" not in toggle_response.text
    assert "publisher-card-tiktok" not in toggle_response.text
    _assert_htmx_v4_disable_contract(
        toggle_response.text,
        (
            'hx-post="/admin/publishers/instagram/check-auth"',
            'hx-post="/admin/publishers/instagram/toggle"',
        ),
    )


def test_admin_publisher_toggle_normalizes_uppercase_slug(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    toggle_use_case = _TogglePublisherUseCaseStub(enabled=True)
    app.dependency_overrides[get_toggle_publisher_use_case] = lambda: toggle_use_case
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status(enabled_by_slug={"tiktok": True})
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/publishers/TIKTOK/toggle")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert 'id="publisher-card-tiktok"' in response.text
    assert toggle_use_case.slugs == ["tiktok"]


def test_admin_publisher_toggle_requires_authenticated_session() -> None:
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.post("/admin/publishers/instagram/toggle")

    assert response.status_code == 403


def test_admin_publishers_status_shows_instagram_check_auth_button(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status(
            enabled_by_slug={
                "youtube": True,
                "tiktok": True,
                "instagram": True,
            }
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/publishers/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert 'hx-post="/admin/publishers/instagram/check-auth"' in response.text
    assert "Check auth" in response.text


def test_admin_publisher_check_auth_returns_single_card_fragment(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status(
            enabled_by_slug={
                "youtube": True,
                "tiktok": True,
                "instagram": True,
            }
        )
    )
    check_use_case = _CheckPlatformConnectionUseCaseStub(_build_instagram_verified_check_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: check_use_case

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/publishers/INSTAGRAM/check-auth")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert "publisher-card-instagram" in response.text
    assert "AUTH CHECK" in response.text
    assert "VERIFIED" in response.text
    assert "Instagram session verified." in response.text
    assert "publisher-card-youtube" not in response.text
    assert len(check_use_case.requests) == 1


def test_admin_publisher_toggle_returns_404_for_invalid_slug(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status()
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/publishers/not-a-slug/toggle")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 404
    assert 'id="publisher-card-not-a-slug"' in response.text
    assert 'role="alert"' in response.text


def test_admin_connection_check_returns_visible_error_for_invalid_platform(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    check_use_case = _CheckPlatformConnectionUseCaseStub(_build_check_result())
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: check_use_case

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/connections/not-a-platform/check")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 404
    assert 'id="platform-card-not-a-platform"' in response.text
    assert 'role="alert"' in response.text
    assert check_use_case.requests == []


def test_admin_health_status_returns_partial(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        login_response = _login_admin(client)
        health_response = client.get("/admin/health/status")

    assert login_response.status_code == 303
    assert health_response.status_code == 200
    assert "health-checks" in health_response.text
    assert "Database accessible" in health_response.text


def test_admin_health_status_renders_timeseries_warning(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_system_health_use_case] = lambda: _SystemHealthUseCaseStub(
        SystemHealthSnapshot(
            status="healthy",
            version="1.2.3",
            checks={
                "timeseries": HealthCheckItem(
                    name="timeseries",
                    status="warning",
                    message="No timeseries data recorded",
                )
            },
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        health_response = client.get("/admin/health/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert health_response.status_code == 200
    assert 'n-status__dot--na"' in health_response.text
    assert 'n-status__label--na">WARNING</span>' in health_response.text
    assert "ERROR" not in health_response.text


def test_admin_metrics_status_requires_authenticated_session() -> None:
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.get("/admin/metrics/status")

    assert response.status_code == 403


def test_admin_metrics_status_returns_partial_when_authenticated(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_operational_metrics_use_case] = lambda: _OperationalMetricsUseCaseStub(
        OperationalMetricsResult(
            fetch_count=10,
            fetch_errors=2,
            upload_count=3,
            upload_errors=1,
            processing_count=5,
            processing_errors=0,
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/metrics/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert "metrics-grid" in response.text
    assert "FETCH" in response.text
    assert "COUNT" in response.text
    assert "ERROR RATE" in response.text


def test_admin_tasks_status_renders_retry_and_video_details(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_task_status_use_case] = lambda: _AdminTaskStatusUseCaseStub(
        TaskStatusResult(
            fetch_last_timestamp=None,
            daily_last_timestamp=None,
            weekly_last_timestamp=None,
            latest_status_by_method={"daily": "failed"},
            latest_error_by_method={"daily": "challenge_required"},
            daily_publish_timestamps_by_platform={"YOUTUBE": (datetime.now(UTC) - timedelta(hours=2)).timestamp()},
            latest_video_artifact_path="videos/20260515/20260515_vertical_format.mp4",
            latest_video_artifact_timestamp=(datetime.now(UTC) - timedelta(hours=1)).timestamp(),
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/tasks/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert "Retry Daily" in response.text
    assert "Last Error:" in response.text
    assert "challenge_required" in response.text
    assert "Last processed video:" in response.text
    assert "Artifact path: videos/20260515/20260515_vertical_format.mp4" in response.text
    assert "Trigger Instagram" in response.text
    assert 'hx-post="/admin/tasks/daily/trigger?publisher=instagram"' in response.text


def test_admin_dashboard_renders_metrics_section(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_admin_task_status_use_case] = lambda: _AdminTaskStatusUseCaseStub(
        TaskStatusResult(
            fetch_last_timestamp=None,
            daily_last_timestamp=None,
            weekly_last_timestamp=None,
            latest_status_by_method={},
            timeline_data={},
        )
    )
    app.dependency_overrides[get_operational_metrics_use_case] = lambda: _OperationalMetricsUseCaseStub(
        OperationalMetricsResult(
            fetch_count=10,
            fetch_errors=2,
            upload_count=3,
            upload_errors=1,
            processing_count=5,
            processing_errors=0,
        )
    )
    app.dependency_overrides[get_admin_publishers_use_case] = lambda: _AdminPublishersUseCaseStub(
        _build_admin_publishers_status()
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        dashboard_response = client.get("/admin")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert dashboard_response.status_code == 200
    assert "Runtime Metrics" in dashboard_response.text
    assert 'id="metrics-grid"' in dashboard_response.text
    assert 'id="tasks-grid"' in dashboard_response.text
    assert 'id="connectors-grid"' in dashboard_response.text
    assert 'id="publishers-grid"' in dashboard_response.text
    assert 'id="health-checks"' in dashboard_response.text
    assert (
        '<script src="https://cdn.jsdelivr.net/npm/htmx.org@4.0.2" '
        'integrity="sha384-6NzMyCdh08UZ4b4M17SJJKQLdDijx4z2IqqKLKD0Q/PzCFQLpFuk3konY0WgqbTy" '
        'crossorigin="anonymous"></script>' in dashboard_response.text
    )
    assert "htmx.org@2.0.10" not in dashboard_response.text
    assert "hx-disabled-elt" not in dashboard_response.text


def test_admin_task_trigger_requires_authenticated_session() -> None:
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.post("/admin/tasks/fetch/trigger")

    assert response.status_code == 403


def test_admin_task_trigger_returns_400_for_invalid_method(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/not-a-method/trigger")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 400
    assert "Invalid task method" in response.text
    assert 'id="tasks-feedback"' in response.text
    assert 'role="alert"' in response.text


def test_admin_task_trigger_returns_feedback_fragment_when_authenticated(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    resolver = _AdminTaskRunnerResolverStub()
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_admin_task_runner_resolver] = lambda: resolver

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/fetch/trigger")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert 'id="tasks-feedback"' in response.text
    assert "Requested:" in response.text
    assert "Task &#39;fetch&#39; scheduled. Background execution will begin shortly." in response.text
    assert resolver.resolve_requests == [("fetch", False, None)]
    assert resolver.run_count == 1


def test_admin_task_trigger_records_failed_when_execution_lock_is_busy(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    trigger_stub = _TriggerAdminTaskUseCaseStub(completed_methods=[], failed_methods=[])
    app.dependency_overrides[get_trigger_admin_task_use_case] = lambda: trigger_stub
    app.dependency_overrides[get_admin_task_runner_resolver] = lambda: _AdminTaskRunnerResolverStub(result=False)

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/fetch/trigger")

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert trigger_stub.completed_methods == []
    assert trigger_stub.failed_methods == [
        ("fetch", "Task skipped because the execution lock is busy."),
    ]


def test_admin_task_trigger_force_fetch_query_param(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    resolver = _AdminTaskRunnerResolverStub()
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_admin_task_runner_resolver] = lambda: resolver

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/fetch/trigger?force=true")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert resolver.resolve_requests == [("fetch", True, None)]


def test_admin_connection_check_instagram_not_configured_aligns_card_state(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(
        AppSettings(
            yt_search_region_code="ES",
            app_secret_key="session-secret",
            instagram_client_username="ig-user",
            instagram_client_password="ig-pass",
        )
    )
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_check_platform_connection_use_case] = lambda: _CheckPlatformConnectionUseCaseStub(
        _build_instagram_not_configured_check_result()
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        check_response = client.post("/admin/connections/instagram/check")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert check_response.status_code == 200
    assert "platform-card-instagram" in check_response.text
    assert "Status: NOT CONFIGURED" in check_response.text
    assert "Missing Instagram credentials or dependency." in check_response.text
    assert 'n-status__label--na">NOT CONFIGURED</span>' in check_response.text
    assert "Check publish" in check_response.text
    assert 'hx-post="/admin/connections/instagram/check"' in check_response.text
    assert '<button\n      disabled\n      class="secondary outline"' in check_response.text


def test_admin_tasks_status_shows_running_indicator(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_task_status_use_case] = lambda: _AdminTaskStatusUseCaseStub(
        TaskStatusResult(
            fetch_last_timestamp=None,
            daily_last_timestamp=None,
            weekly_last_timestamp=None,
            latest_status_by_method={
                "fetch": "queued",
                "daily": "queued",
                "weekly": "queued",
            },
            running_methods={"fetch", "daily", "weekly"},
        )
    )

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/tasks/status")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert "Running" in response.text
    assert "Task running" in response.text
    _assert_htmx_v4_disable_contract(
        response.text,
        (
            'hx-post="/admin/tasks/fetch/trigger?force=true"',
            'hx-post="/admin/tasks/daily/trigger"',
            'hx-post="/admin/tasks/daily/trigger?publisher=instagram"',
            'hx-post="/admin/tasks/weekly/trigger"',
            'hx-get="/admin/verify"',
        ),
    )
    for method, target in (
        ("fetch", "task-logs-fetch-data"),
        ("daily", "task-logs-daily-vertical"),
        ("weekly", "task-logs-weekly-horizontal"),
    ):
        assert re.search(
            rf'hx-get="/admin/tasks/logs/{method}".*?hx-target="#{target}".*?hx-swap="outerHTML"',
            response.text,
            flags=re.DOTALL,
        )


def test_admin_task_logs_requires_authenticated_session() -> None:
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        response = client.get("/admin/tasks/logs/daily")

    assert response.status_code == 403


def test_admin_task_logs_returns_404_for_invalid_method(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get("/admin/tasks/logs/not-a-method")

    assert login_response.status_code == 303
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("method", "slot_id"),
    [
        ("fetch", "task-logs-fetch-data"),
        ("daily", "task-logs-daily-vertical"),
        ("weekly", "task-logs-weekly-horizontal"),
    ],
)
def test_admin_task_logs_keep_stable_swap_target(
    monkeypatch,
    method: str,
    slot_id: str,
) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_admin_task_logs_use_case] = lambda: _AdminTaskLogsUseCaseStub()

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.get(f"/admin/tasks/logs/{method}")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert f'id="{slot_id}"' in response.text
    assert f'hx-target="#{slot_id}"' in response.text
    assert 'hx-swap="outerHTML"' in response.text


def test_admin_task_trigger_daily_with_publisher_filter(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    resolver = _AdminTaskRunnerResolverStub()
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())
    app.dependency_overrides[get_admin_task_runner_resolver] = lambda: resolver

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/daily/trigger?publisher=instagram")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 200
    assert resolver.resolve_requests == [("daily", False, "instagram")]
    assert resolver.run_count == 1


def test_admin_route_uses_injected_task_runner_resolver() -> None:
    from inspect import getsource

    from src.web.routes import admin as admin_routes

    source = getsource(admin_routes)
    assert "src.entrypoints" not in source
    assert "_resolve_task_runner" not in source


def test_admin_task_trigger_daily_rejects_invalid_publisher(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/daily/trigger?publisher=invalid")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 400
    assert "Invalid publisher" in response.text
    assert 'id="tasks-feedback"' in response.text
    assert 'role="alert"' in response.text


def test_admin_task_trigger_fetch_rejects_publisher_filter(monkeypatch) -> None:
    monkeypatch.setenv("TOP_MUSIC_ADMIN_PASSWORD", "admin-pass")
    app = create_app(AppSettings(yt_search_region_code="ES", app_secret_key="session-secret"))
    app.dependency_overrides[get_setup_page_use_case] = lambda: _SetupPageUseCaseStub(_build_setup_result())

    with TestClient(app) as client:
        login_response = _login_admin(client)
        response = client.post("/admin/tasks/fetch/trigger?publisher=instagram")

    app.dependency_overrides.clear()

    assert login_response.status_code == 303
    assert response.status_code == 400
    assert "only supported for daily task" in response.text
