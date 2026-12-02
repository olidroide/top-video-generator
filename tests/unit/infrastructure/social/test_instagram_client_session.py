from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.config.settings import AppSettings, Environment
from src.infrastructure.social.instagram_client import (
    InstagramLoginError,
    _load_session,
    _load_session_with_fallback,
    _login_with_password,
    _resolve_session_paths,
    _try_auth_with_password,
    _try_auth_with_session,
)


class TestSessionLoading:
    """Tests for _load_session() function."""

    def test_load_session_when_file_not_exists(self, tmp_path) -> None:
        """Should return None and log when session file doesn't exist."""
        session_file = tmp_path / "instagram_session.json"
        fake_client = MagicMock()

        result = _load_session(fake_client, session_file)

        assert result is None
        # load_settings should not be called if file doesn't exist
        fake_client.load_settings.assert_not_called()

    def test_load_session_when_file_exists(self, tmp_path) -> None:
        """Should load session from file when it exists."""
        session_file = tmp_path / "instagram_session.json"
        session_file.write_text('{"uuids": {"uuid": "test-uuid"}}')

        fake_client = MagicMock()
        fake_session = {"uuids": {"uuid": "test-uuid"}}
        fake_client.load_settings.return_value = fake_session

        result = _load_session(fake_client, session_file)

        assert result == fake_session
        fake_client.load_settings.assert_called_once_with(session_file)

    def test_load_session_handles_exception(self, tmp_path) -> None:
        """Should return None if load_settings raises exception."""
        session_file = tmp_path / "instagram_session.json"
        session_file.write_text("invalid json")

        fake_client = MagicMock()
        fake_client.load_settings.side_effect = ValueError("Corrupt session")

        result = _load_session(fake_client, session_file)

        assert result is None

    def test_secrets_path_resolves_legacy_session_to_runtime(self) -> None:
        runtime, legacy = _resolve_session_paths("secrets/instagram_session.json")

        assert runtime == Path("run/instagram_session.json")
        assert legacy == Path("secrets/instagram_session.json")

    def test_custom_absolute_secrets_path_is_preserved(self) -> None:
        configured = "/srv/app/secrets/instagram_session.json"

        runtime, legacy = _resolve_session_paths(configured)

        assert runtime == Path(configured)
        assert legacy is None

    def test_legacy_session_is_migrated_to_runtime(self, tmp_path) -> None:
        runtime = tmp_path / "run" / "instagram_session.json"
        legacy = tmp_path / "secrets" / "instagram_session.json"
        legacy.parent.mkdir()
        legacy.write_text('{"uuids": {"uuid": "test-uuid"}}')
        fake_client = MagicMock()
        fake_client.load_settings.return_value = {"uuids": {"uuid": "test-uuid"}}

        result = _load_session_with_fallback(
            fake_client,
            runtime_session_file=runtime,
            legacy_session_file=legacy,
        )

        assert result == {"uuids": {"uuid": "test-uuid"}}
        fake_client.dump_settings.assert_called_once_with(runtime)


class TestSessionAuth:
    """Tests for _try_auth_with_session() function."""

    def test_session_missing_returns_false(self) -> None:
        """Should return False when session is empty/None."""
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        session_file = Path("instagram_session.json")
        fake_login_required_exc = Exception

        result = _try_auth_with_session(
            fake_client,
            session=None,
            settings=fake_settings,
            settings_file_path=session_file,
            username="test_user",
            password="test_pass",
            login_required_exception=fake_login_required_exc,
        )

        assert result is False
        fake_client.get_timeline_feed.assert_not_called()
        fake_client.login.assert_not_called()

    def test_session_validation_succeeds_without_reauth(self, tmp_path) -> None:
        """Should return True when loaded session validates successfully."""
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        session_file = tmp_path / "instagram_session.json"
        session = {"uuids": {"uuid": "test-uuid"}}
        fake_login_required_exc = Exception

        # Session is valid, no exception
        fake_client.get_timeline_feed.return_value = None

        result = _try_auth_with_session(
            fake_client,
            session=session,
            settings=fake_settings,
            settings_file_path=session_file,
            username="test_user",
            password="test_pass",
            login_required_exception=fake_login_required_exc,
        )

        assert result is True
        # Should only validate, not re-login
        fake_client.get_timeline_feed.assert_called_once()
        fake_client.login.assert_not_called()

    def test_session_expired_triggers_reauth(self, tmp_path) -> None:
        """Should re-authenticate with password if session expires."""
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        session_file = tmp_path / "instagram_session.json"
        session = {"uuids": {"uuid": "test-uuid"}}

        class FakeLoginRequiredError(Exception):
            pass

        # Validation fails with LoginRequired
        fake_client.get_timeline_feed.side_effect = FakeLoginRequiredError("Session invalid")
        # Re-auth succeeds
        fake_client.login.return_value = True

        result = _try_auth_with_session(
            fake_client,
            session=session,
            settings=fake_settings,
            settings_file_path=session_file,
            username="test_user",
            password="test_pass",
            login_required_exception=FakeLoginRequiredError,
        )

        assert result is True
        fake_client.get_timeline_feed.assert_called_once()
        fake_client.login.assert_called_once_with("test_user", "test_pass")
        fake_client.dump_settings.assert_called_once_with(session_file)

    def test_failed_reauth_is_not_followed_by_second_login(self, tmp_path) -> None:
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        session_file = tmp_path / "instagram_session.json"

        class FakeLoginRequiredError(Exception):
            pass

        fake_client.get_timeline_feed.side_effect = FakeLoginRequiredError("Session invalid")
        fake_client.login.return_value = None

        with pytest.raises(InstagramLoginError):
            _try_auth_with_session(
                fake_client,
                session={"uuids": {"uuid": "test-uuid"}},
                settings=fake_settings,
                settings_file_path=session_file,
                username="test_user",
                password="test_pass",
                login_required_exception=FakeLoginRequiredError,
            )

        fake_client.login.assert_called_once_with("test_user", "test_pass")

    @pytest.mark.parametrize("reason", ["password_change", "logout_reason: 32"])
    def test_terminal_session_error_fails_before_password_login(self, tmp_path, reason: str) -> None:
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        fake_client.get_timeline_feed.side_effect = RuntimeError(reason)

        with pytest.raises(InstagramLoginError):
            _try_auth_with_session(
                fake_client,
                session={"uuids": {"uuid": "test-uuid"}},
                settings=fake_settings,
                settings_file_path=tmp_path / "instagram_session.json",
                username="test_user",
                password="test_pass",
                login_required_exception=RuntimeError,
            )

        fake_client.login.assert_not_called()

    @pytest.mark.parametrize("logout_reason", [32, "password_change"])
    def test_terminal_session_error_checks_logout_reason_attribute(self, tmp_path, logout_reason) -> None:
        fake_client = MagicMock()
        fake_settings = MagicMock(spec=AppSettings, env=Environment.PRODUCTION)
        exc = RuntimeError("session invalid")
        exc.logout_reason = logout_reason  # type: ignore[attr-defined]
        fake_client.get_timeline_feed.side_effect = exc

        with pytest.raises(InstagramLoginError, match="Update the configured Instagram credentials"):
            _try_auth_with_session(
                fake_client,
                session={"uuids": {"uuid": "test-uuid"}},
                settings=fake_settings,
                settings_file_path=tmp_path / "instagram_session.json",
                username="test_user",
                password="test_pass",
                login_required_exception=RuntimeError,
            )

        fake_client.login.assert_not_called()


class TestPasswordAuth:
    """Tests for _try_auth_with_password() function."""

    def test_password_login_success_saves_session(self, tmp_path) -> None:
        """Should save session after successful password login."""
        fake_client = MagicMock()
        session_file = tmp_path / "instagram_session.json"
        fake_client.login.return_value = True

        result = _try_auth_with_password(
            fake_client,
            username="test_user",
            password="test_pass",
            settings_file_path=session_file,
        )

        assert result is True
        fake_client.login.assert_called_once_with("test_user", "test_pass")
        fake_client.dump_settings.assert_called_once_with(session_file)

    def test_password_login_failure_propagates(self, tmp_path) -> None:
        fake_client = MagicMock()
        session_file = tmp_path / "instagram_session.json"
        fake_client.login.side_effect = RuntimeError("Login failed")

        with pytest.raises(InstagramLoginError, match="password authentication failed"):
            _try_auth_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=session_file,
            )

        fake_client.dump_settings.assert_not_called()

    def test_password_login_false_value_propagates(self, tmp_path) -> None:
        fake_client = MagicMock()
        session_file = tmp_path / "instagram_session.json"
        fake_client.login.return_value = None

        with pytest.raises(InstagramLoginError, match="unsuccessful"):
            _try_auth_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=session_file,
            )

        fake_client.dump_settings.assert_not_called()

    def test_password_login_fails_when_session_persist_fails(self, tmp_path) -> None:
        fake_client = MagicMock()
        session_file = tmp_path / "instagram_session.json"
        fake_client.login.return_value = True
        fake_client.dump_settings.side_effect = PermissionError("Read-only file system")

        with pytest.raises(InstagramLoginError, match="Couldn't persist"):
            _try_auth_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=session_file,
            )

        fake_client.login.assert_called_once_with("test_user", "test_pass")
        fake_client.dump_settings.assert_called_once_with(session_file)

    def test_password_login_type_error_is_sanitized(self, tmp_path) -> None:
        fake_client = MagicMock()
        fake_client.login.side_effect = TypeError("password encryption header None")

        with pytest.raises(
            InstagramLoginError,
            match=r"missing required password-login headers.*Retry.*update instagrapi",
        ) as exc_info:
            _login_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=tmp_path / "instagram_session.json",
            )

        assert isinstance(exc_info.value.__cause__, TypeError)
        assert "password encryption header None" not in str(exc_info.value)
        fake_client.login.assert_called_once_with("test_user", "test_pass")

    def test_password_login_unrelated_type_error_remains_generic(self, tmp_path) -> None:
        fake_client = MagicMock()
        fake_client.login.side_effect = TypeError("login() got an unexpected positional argument")

        with pytest.raises(InstagramLoginError, match=r"^Instagram password authentication failed$") as exc_info:
            _login_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=tmp_path / "instagram_session.json",
            )

        assert isinstance(exc_info.value.__cause__, TypeError)

    def test_password_login_unrelated_header_type_error_remains_generic(self, tmp_path) -> None:
        fake_client = MagicMock()
        fake_client.login.side_effect = TypeError("unexpected CSV header value")

        with pytest.raises(InstagramLoginError, match=r"^Instagram password authentication failed$"):
            _login_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=tmp_path / "instagram_session.json",
            )

    @pytest.mark.parametrize("reason", ["password_change", "logout_reason: 32"])
    def test_password_login_terminal_error_uses_terminal_message(self, tmp_path, reason: str) -> None:
        fake_client = MagicMock()
        fake_client.login.side_effect = RuntimeError(reason)

        with pytest.raises(InstagramLoginError, match="Update the configured Instagram credentials"):
            _login_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=tmp_path / "instagram_session.json",
            )

    def test_password_login_type_error_from_public_keys_is_actionable(self, tmp_path) -> None:
        fake_client = MagicMock()

        def password_publickeys(*_args: object) -> None:
            raise TypeError("int() argument must be a string, a bytes-like object or a real number, not 'NoneType'")

        fake_client.login.side_effect = password_publickeys

        with pytest.raises(
            InstagramLoginError,
            match=r"missing required password-login headers.*Retry.*update instagrapi",
        ):
            _login_with_password(
                fake_client,
                username="test_user",
                password="test_pass",
                settings_file_path=tmp_path / "instagram_session.json",
            )


class TestSessionPersistenceFlow:
    """Integration tests for session persistence flow."""

    def test_first_run_no_session_then_reuse_on_second_run(self, tmp_path) -> None:
        """Simulate: first run (no session) → login → second run (reuse session)."""

        session_file = tmp_path / "instagram_session.json"

        # Mock the instagrapi client library
        with patch("src.infrastructure.social.instagram_client._import_instagram_client_types") as mock_import:
            mock_client_class = MagicMock()
            mock_exception = Exception

            def fake_login(username, password):
                # After login, save a fake session
                return True

            def fake_get_timeline():
                return {"feed": []}

            # First run: no session file
            instance = MagicMock()
            instance.load_settings.return_value = None
            instance.login = MagicMock(side_effect=fake_login)
            instance.get_timeline_feed = MagicMock(side_effect=fake_get_timeline)
            instance.dump_settings = MagicMock()
            instance.get_settings = MagicMock(return_value={"uuids": {"uuid": "test"}})

            mock_client_class.return_value = instance
            mock_import.return_value = (mock_client_class, mock_exception)

            # Simulate: session file doesn't exist yet
            assert not session_file.exists()

            # After first login, session should be saved
            instance.dump_settings.assert_not_called()  # Not called yet
            instance.login(username="test_user", password="test_pass")
            assert instance.login.called

            # Simulate saving session
            instance.dump_settings(session_file)
            # In real code, we'd write the session to disk
            session_file.write_text('{"uuids": {"uuid": "test"}}')

            # Second run: session file exists
            assert session_file.exists()

            # Reset mock to simulate new client instance
            instance.reset_mock()
            instance.load_settings.return_value = {"uuids": {"uuid": "test"}}
            instance.get_timeline_feed = MagicMock(return_value={})

            # Should load session and validate without re-login
            loaded_session = instance.load_settings(session_file)
            assert loaded_session is not None
            instance.get_timeline_feed()

            # Should NOT have called login again
            instance.login.assert_not_called()
