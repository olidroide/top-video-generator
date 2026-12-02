import asyncio
import importlib
import importlib.util
import logging
from pathlib import Path
from typing import Any

from src.config.settings import AppSettings, Environment, get_app_settings
from src.infrastructure.social.ssl_context_factory import configure_process_wide_certifi_bundle
from src.shared.logging import get_logger

logger = get_logger(__name__)

_TERMINAL_SESSION_MESSAGE = (
    "Instagram session authentication is terminal. Update the configured Instagram credentials before retrying."
)
_LOGIN_HEADERS_MESSAGE = (
    "Instagram password login is missing required password-login headers. "
    "Retry the login, or update instagrapi if the problem persists."
)


class InstagramLoginError(RuntimeError):
    """Raised when the Instagram client cannot authenticate."""


class InstagramDependencyError(RuntimeError):
    """Raised when the optional Instagram dependency is not installed."""


def _development_ssl_mode(settings: AppSettings) -> str:
    if settings.env == Environment.DEVELOPMENT and settings.use_certifi:
        return "development_certifi_and_bypass"
    return "default"


def is_instagrapi_available() -> bool:
    """Return whether the optional instagrapi dependency is installed."""
    return importlib.util.find_spec("instagrapi") is not None


def _import_instagram_client_types() -> tuple[
    type[Any],
    type[Exception],
    type[Exception],
    type[Exception],
    type[Exception],
    type[Exception],
    type[Exception],
    type[Any],
]:
    if not is_instagrapi_available():
        raise InstagramDependencyError(
            "instagrapi is not installed. Install the 'instagram' optional dependency to enable Instagram publishing."
        )

    instagrapi_module = importlib.import_module("instagrapi")
    exceptions_module = importlib.import_module("instagrapi.exceptions")
    challenge_module = importlib.import_module("instagrapi.mixins.challenge")
    return (
        instagrapi_module.Client,
        exceptions_module.LoginRequired,
        exceptions_module.ClipNotUpload,
        exceptions_module.ClientThrottledError,
        exceptions_module.PleaseWaitFewMinutes,
        exceptions_module.FeedbackRequired,
        exceptions_module.ChallengeRequired,
        challenge_module.ChallengeChoice,
    )


def _configure_optional_certifi_for_development(settings: AppSettings) -> None:
    if settings.env != Environment.DEVELOPMENT or not settings.use_certifi:
        logger.debug(
            "instagram_client.certifi_not_enabled",
            env=settings.env,
            use_certifi=settings.use_certifi,
        )
        return

    cert_bundle = configure_process_wide_certifi_bundle(settings)
    if cert_bundle is None:
        return

    logger.info("instagram_client.certifi_enabled_for_development", cert_bundle=cert_bundle)


def _configure_optional_ssl_bypass_for_development(instagram_client_instance: Any, settings: AppSettings) -> None:
    if settings.env != Environment.DEVELOPMENT or not settings.use_certifi:
        logger.debug(
            "instagram_client.ssl_bypass_not_enabled",
            env=settings.env,
            use_certifi=settings.use_certifi,
        )
        return

    for session_name in ("private", "public"):
        session = getattr(instagram_client_instance, session_name, None)
        if session is not None and hasattr(session, "verify"):
            session.verify = False

    logger.warning("instagram_client.ssl_verify_disabled_for_development")


def _should_skip_session_timeline_probe(settings: AppSettings) -> bool:
    return settings.env == Environment.DEVELOPMENT and settings.use_certifi


def _configure_http_noise_reduction_for_development(settings: AppSettings) -> None:
    if settings.env != Environment.DEVELOPMENT:
        return

    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("urllib3.connectionpool").setLevel(logging.WARNING)
    logging.getLogger("requests").setLevel(logging.WARNING)
    logger.info("instagram_client.http_noise_reduction_enabled_for_development")


def _configure_delay_range(instagram_client_instance: Any) -> None:
    instagram_client_instance.delay_range = [2, 6]
    logger.debug("instagram_client.delay_range_configured", min_delay=2, max_delay=6)


def _configure_challenge_handler(instagram_client_instance: Any) -> None:
    def challenge_code_handler(user: str, choice: Any) -> str:
        channel = getattr(choice, "name", str(choice))
        logger.warning(
            "instagram_client.challenge_required",
            username=user,
            channel=channel,
            message=f"Instagram requires verification via {channel}. Check your {channel.lower()} for a 6-digit code.",
        )
        return ""

    instagram_client_instance.challenge_code_handler = challenge_code_handler
    logger.debug("instagram_client.challenge_handler_configured")


def _resolve_session_paths(settings_session_file: str) -> tuple[Path, Path | None]:
    configured_path = Path(settings_session_file)
    if settings_session_file not in {
        "secrets/instagram_session.json",
        "/app/secrets/instagram_session.json",
    }:
        return configured_path, None
    return Path("run") / configured_path.name, configured_path


def _load_session(instagram_client_instance: Any, settings_file_path: Path) -> Any:
    try:
        if not settings_file_path.exists():
            logger.info("instagram_client.session_file_not_found", session_file=str(settings_file_path))
            return None

        logger.info("instagram_client.session_load_started", session_file=str(settings_file_path))
        session = instagram_client_instance.load_settings(settings_file_path)
        logger.info("instagram_client.session_load_succeeded", has_session=bool(session))
        return session
    except Exception as exc:  # noqa: BLE001 - instagrapi may raise transport or schema errors
        logger.warning("instagram_client.session_load_failed", error=str(exc), session_file=str(settings_file_path))
        return None


def _persist_session(instagram_client_instance: Any, settings_file_path: Path) -> bool:
    try:
        settings_file_path.parent.mkdir(parents=True, exist_ok=True)
        instagram_client_instance.dump_settings(settings_file_path)
        return True
    except Exception as exc:  # noqa: BLE001 - persistence failures must invalidate authentication
        logger.warning(
            "instagram_client.session_persist_failed",
            error=str(exc),
            session_file=str(settings_file_path),
        )
        return False


def _load_session_with_fallback(
    instagram_client_instance: Any,
    *,
    runtime_session_file: Path,
    legacy_session_file: Path | None,
) -> Any:
    session = _load_session(instagram_client_instance, runtime_session_file)
    if session or legacy_session_file is None:
        return session

    legacy_session = _load_session(instagram_client_instance, legacy_session_file)
    if not legacy_session:
        return None
    if not _persist_session(instagram_client_instance, runtime_session_file):
        return None
    logger.info(
        "instagram_client.legacy_session_migrated",
        legacy_session_file=str(legacy_session_file),
        runtime_session_file=str(runtime_session_file),
    )
    return legacy_session


def _is_terminal_session_error(exc: Exception) -> bool:
    error = str(exc).lower()
    logout_reason = str(getattr(exc, "logout_reason", "")).lower()
    return (
        "password_change" in error
        or ("logout_reason" in error and "32" in error)
        or "password_change" in logout_reason
        or logout_reason.strip() == "32"
    )


def _is_missing_password_headers_error(exc: TypeError) -> bool:
    error = str(exc).lower()
    if any(
        marker in error
        for marker in (
            "password encryption",
            "password header",
            "password-login header",
            "key-id",
            "key id",
            "key_id",
        )
    ):
        return True

    traceback = exc.__traceback__
    while traceback is not None:
        if traceback.tb_frame.f_code.co_name == "password_publickeys":
            return True
        traceback = traceback.tb_next
    return False


def _login_with_password(
    instagram_client_instance: Any,
    *,
    username: str | None,
    password: str | None,
    settings_file_path: Path,
    settings: AppSettings | None = None,
) -> None:
    """Log in with a password, rejecting unsuccessful or unsavable sessions."""
    verification_code = _get_totp_code(settings) if settings else None
    try:
        if verification_code:
            result = instagram_client_instance.login(username, password, verification_code=verification_code)
        else:
            result = instagram_client_instance.login(username, password)
    except Exception as exc:
        if _is_terminal_session_error(exc):
            raise InstagramLoginError(_TERMINAL_SESSION_MESSAGE) from exc
        if isinstance(exc, TypeError) and _is_missing_password_headers_error(exc):
            raise InstagramLoginError(_LOGIN_HEADERS_MESSAGE) from exc
        raise InstagramLoginError("Instagram password authentication failed") from exc

    if not result:
        raise InstagramLoginError("Instagram password authentication was unsuccessful")
    if not _persist_session(instagram_client_instance, settings_file_path):
        raise InstagramLoginError(f"Couldn't persist Instagram session: {settings_file_path}")


def _try_auth_with_session(
    instagram_client_instance: Any,
    *,
    session: Any,
    settings: AppSettings,
    settings_file_path: Path,
    username: str | None,
    password: str | None,
    login_required_exception: type[Exception],
) -> bool:
    """Validate loaded session and optionally re-authenticate if expired."""
    if not session:
        logger.info("instagram_client.session_missing_or_empty", session_file=str(settings_file_path))
        return False

    # In dev mode with certifi, assume session is valid
    if _should_skip_session_timeline_probe(settings):
        logger.info("instagram_client.session_timeline_probe_skipped_for_development")
        return True

    # Validate session by checking timeline feed
    logger.info("instagram_client.session_auth_started")
    try:
        logger.info("instagram_client.session_validation_started")
        instagram_client_instance.get_timeline_feed()
        logger.info("instagram_client.session_validation_succeeded")
        return True
    except login_required_exception as exc:
        # Session expired, need to re-authenticate
        if _is_terminal_session_error(exc):
            raise InstagramLoginError(_TERMINAL_SESSION_MESSAGE) from exc
        logger.info("instagram_client.session_expired_reauth_required", reason=str(exc))
        return _reauth_with_password(
            instagram_client_instance,
            username=username,
            password=password,
            settings_file_path=settings_file_path,
            settings=settings,
        )
    except Exception as exc:
        if _is_terminal_session_error(exc):
            raise InstagramLoginError(_TERMINAL_SESSION_MESSAGE) from exc
        logger.warning("instagram_client.session_auth_failed", error=str(exc))
        return False


def _reauth_with_password(
    instagram_client_instance: Any,
    *,
    username: str | None,
    password: str | None,
    settings_file_path: Path,
    settings: AppSettings | None = None,
) -> bool:
    """Re-authenticate with password after session expires."""
    logger.info("instagram_client.password_reauth_started")
    _login_with_password(
        instagram_client_instance,
        username=username,
        password=password,
        settings_file_path=settings_file_path,
        settings=settings,
    )
    logger.info("instagram_client.password_reauth_succeeded", session_file=str(settings_file_path))
    return True


def _try_auth_with_password(
    instagram_client_instance: Any,
    *,
    username: str | None,
    password: str | None,
    settings_file_path: Path,
    settings: AppSettings | None = None,
) -> bool:
    """Authenticate with password when no valid session exists."""
    try:
        logger.info(
            "instagram_client.password_login_started",
            username=username,
            reason="session_unavailable_or_failed",
        )
        _login_with_password(
            instagram_client_instance,
            username=username,
            password=password,
            settings_file_path=settings_file_path,
            settings=settings,
        )
        logger.info("instagram_client.password_login_succeeded", session_file=str(settings_file_path))
        return True
    except InstagramLoginError as exc:
        logger.warning(
            "instagram_client.password_login_failed",
            error=str(exc),
            error_type=type(exc).__name__,
            session_file=str(settings_file_path),
        )
        raise


def _get_totp_code(settings: AppSettings) -> str | None:
    """Generate TOTP code if seed is configured."""
    totp_seed_secret = getattr(settings, "instagram_client_totp_seed", None)
    if not totp_seed_secret:
        return None

    try:
        if importlib.util.find_spec("pyotp") is None:
            logger.warning("instagram_client.totp_pyotp_missing", message="pyotp not installed, TOTP disabled")
            return None

        pyotp_module = importlib.import_module("pyotp")

        seed = totp_seed_secret.get_secret_value()
        code = pyotp_module.TOTP(seed).now()
        logger.debug("instagram_client.totp_code_generated")
        return code
    except Exception as exc:  # noqa: BLE001 - TOTP provider failures should disable TOTP gracefully
        logger.warning("instagram_client.totp_generation_failed", error=str(exc))
        return None


def _get_client_with_fresh_login() -> Any:
    settings = get_app_settings()
    ssl_mode = _development_ssl_mode(settings)
    _configure_http_noise_reduction_for_development(settings)
    _configure_optional_certifi_for_development(settings)

    username = settings.instagram_client_username
    password_secret = settings.instagram_client_password
    password = password_secret.get_secret_value() if password_secret else None
    settings_session_file = settings.instagram_client_session_file or "run/instagram_session.json"
    settings_file_path, legacy_settings_file_path = _resolve_session_paths(settings_session_file)

    instagrapi_client_lib, _, _, _, _, _, _, _ = _import_instagram_client_types()
    client = instagrapi_client_lib(
        request_timeout=2,
        session_retry_total=1,
        session_retry_backoff_factor=1,
        session_retry_statuses=[429, 502, 503, 504],
    )
    _configure_optional_ssl_bypass_for_development(client, settings)
    _configure_delay_range(client)
    _configure_challenge_handler(client)

    old_session = _load_session_with_fallback(
        client,
        runtime_session_file=settings_file_path,
        legacy_session_file=legacy_settings_file_path,
    )
    old_uuids = old_session.get("uuids") if isinstance(old_session, dict) else None
    if old_uuids:
        logger.debug("instagram_client.preserved_device_uuids", uuid_count=len(old_uuids))

    if old_uuids:
        client.set_settings({})
        client.set_uuids(old_uuids)

    logger.info("instagram_client.fresh_login_started", ssl_mode=ssl_mode, preserved_uuids=bool(old_uuids))

    _login_with_password(
        client,
        username=username,
        password=password,
        settings_file_path=settings_file_path,
        settings=settings,
    )
    logger.info("instagram_client.fresh_login_succeeded")
    return client


def _get_instagram_client() -> Any:
    settings = get_app_settings()
    ssl_mode = _development_ssl_mode(settings)
    _configure_http_noise_reduction_for_development(settings)
    logger.info(
        "instagram_client.connection_bootstrap_started",
        env=settings.env,
        ssl_mode=ssl_mode,
        has_username=bool(settings.instagram_client_username),
        has_password=bool(settings.instagram_client_password),
        session_file=settings.instagram_client_session_file or "run/instagram_session.json",
    )
    _configure_optional_certifi_for_development(settings)

    username = settings.instagram_client_username
    password_secret = settings.instagram_client_password
    password = password_secret.get_secret_value() if password_secret else None
    settings_session_file = settings.instagram_client_session_file or "run/instagram_session.json"
    settings_file_path, legacy_settings_file_path = _resolve_session_paths(settings_session_file)

    instagrapi_client_lib, login_required_exception, _, _, _, _, _, _ = _import_instagram_client_types()

    instagram_client_instance = instagrapi_client_lib(
        request_timeout=2,
        session_retry_total=1,
        session_retry_backoff_factor=1,
        session_retry_statuses=[429, 502, 503, 504],
    )
    _configure_optional_ssl_bypass_for_development(instagram_client_instance, settings)
    _configure_delay_range(instagram_client_instance)
    _configure_challenge_handler(instagram_client_instance)
    logger.info(
        "instagram_client.client_initialized",
        ssl_mode=ssl_mode,
        session_file=str(settings_file_path),
        session_file_exists=settings_file_path.exists(),
    )

    session = _load_session_with_fallback(
        instagram_client_instance,
        runtime_session_file=settings_file_path,
        legacy_session_file=legacy_settings_file_path,
    )
    logger.info(
        "instagram_client.session_load_completed",
        session_exists=bool(session),
        session_file=str(settings_file_path),
    )

    login_via_session = _try_auth_with_session(
        instagram_client_instance,
        session=session,
        settings=settings,
        settings_file_path=settings_file_path,
        username=username,
        password=password,
        login_required_exception=login_required_exception,
    )
    logger.info(
        "instagram_client.session_auth_result",
        success=login_via_session,
        auth_method="session",
    )

    login_via_pw = False
    if not login_via_session:
        login_via_pw = _try_auth_with_password(
            instagram_client_instance,
            username=username,
            password=password,
            settings_file_path=settings_file_path,
            settings=settings,
        )
        logger.info(
            "instagram_client.password_auth_result",
            success=login_via_pw,
            auth_method="password",
        )

    if not login_via_pw and not login_via_session:
        logger.error(
            "instagram_client.connection_bootstrap_failed",
            ssl_mode=ssl_mode,
            session_was_available=bool(session),
            session_auth_tried=True,
            session_auth_succeeded=login_via_session,
            password_auth_tried=True,
            password_auth_succeeded=login_via_pw,
        )
        raise InstagramLoginError(
            "Couldn't login user with either password or session. "
            f"Verify credentials and ensure session file is writable: {settings_file_path}"
        )

    logger.info(
        "instagram_client.connection_bootstrap_succeeded",
        ssl_mode=ssl_mode,
        authenticated_via="session" if login_via_session else "password",
        session_file=str(settings_file_path),
    )

    return instagram_client_instance


class InstagramClient:
    _CLIP_CONFIGURE_MAX_RETRIES: int = 3
    _CLIP_CONFIGURE_RETRY_BASE_SECONDS: int = 45
    _CLIP_CONFIGURE_TIMEOUT_SECONDS: int = 20

    async def check_connection(self) -> bool:
        try:
            await asyncio.to_thread(_get_instagram_client)
            logger.info("instagram_client.connection_verified")
            return True
        except InstagramLoginError:
            raise
        except Exception as exc:
            logger.exception("instagram_client.connection_failed", error=str(exc))
            return False

    async def upload_video(self, video_path: str, caption: str) -> str | None:
        try:
            logger.info("instagram_client.upload_started", video_path=video_path, caption=caption)

            media = await self._upload_with_clip_configure_hardening(video_path, caption)
            return self._extract_media_id(media)
        except InstagramLoginError:
            raise
        except Exception as exc:
            error_type = self._classify_error(exc)
            logger.warning("instagram_client.upload_error_classified", error_type=error_type, error=str(exc))

            if error_type == "login_required":
                return await self._retry_upload_with_fresh_login(video_path, caption)
            if error_type == "throttled":
                return await self._retry_upload_with_backoff(video_path, caption)
            if error_type in ("please_wait", "feedback_required", "challenge_required"):
                logger.exception("instagram_client.upload_blocked_no_retry", error=str(exc))
                return None
            logger.exception("instagram_client.upload_failed", error=str(exc))
            return None

    async def _upload_with_clip_configure_hardening(self, video_path: str, caption: str) -> Any:
        for attempt in range(self._CLIP_CONFIGURE_MAX_RETRIES):
            try:
                return await asyncio.to_thread(self._upload_with_normal_client, video_path, caption)
            except Exception as exc:
                is_transient = self._is_clip_configure_transient_error(exc)
                last_attempt = attempt == self._CLIP_CONFIGURE_MAX_RETRIES - 1
                if not is_transient or last_attempt:
                    raise

                wait_seconds = self._CLIP_CONFIGURE_RETRY_BASE_SECONDS * (attempt + 1)
                logger.warning(
                    "instagram_client.clip_configure_retry_scheduled",
                    attempt=attempt + 1,
                    max_attempts=self._CLIP_CONFIGURE_MAX_RETRIES,
                    wait_seconds=wait_seconds,
                    error=str(exc),
                )
                await asyncio.sleep(wait_seconds)

        # Defensive fallback; loop always returns or raises.
        raise RuntimeError("instagram clip upload exhausted retries")

    @staticmethod
    def _upload_with_normal_client(video_path: str, caption: str) -> Any:
        client = _get_instagram_client()
        return client.clip_upload(
            path=Path(video_path),
            caption=caption,
            configure_timeout=InstagramClient._CLIP_CONFIGURE_TIMEOUT_SECONDS,
        )

    @staticmethod
    def _is_clip_configure_transient_error(exc: Exception) -> bool:
        error_msg = str(exc).lower()
        patterns = (
            "configure_to_clips",
            "too many 500 error responses",
            "transcode not finished yet",
        )
        return any(pattern in error_msg for pattern in patterns)

    def _classify_error(self, exc: Exception) -> str:
        exc_type = type(exc).__name__
        error_msg = str(exc).lower()

        type_mapping = {
            "LoginRequired": "login_required",
            "ClipNotUpload": "login_required",
            "ClientThrottledError": "throttled",
            "PleaseWaitFewMinutes": "please_wait",
            "FeedbackRequired": "feedback_required",
            "ChallengeRequired": "challenge_required",
        }

        if exc_type in type_mapping:
            return type_mapping[exc_type]

        msg_patterns = [
            ("login_required", "login"),
            ("throttled", "429", "throttl"),
            ("please_wait", "please wait", "wait few minutes"),
            ("feedback_required", "feedback"),
            ("challenge_required", "challenge"),
        ]

        for error_class, *patterns in msg_patterns:
            if any(pattern in error_msg for pattern in patterns):
                return error_class

        return "unknown"

    async def _retry_upload_with_fresh_login(self, video_path: str, caption: str) -> str | None:
        logger.warning("instagram_client.upload_session_expired_retrying")
        try:
            media = await asyncio.to_thread(self._upload_with_fresh_login, video_path, caption)
            return self._extract_media_id(media)
        except InstagramLoginError:
            raise
        except TypeError as retry_exc:
            error_type = type(retry_exc).__name__
            if _is_missing_password_headers_error(retry_exc):
                logger.exception(
                    "instagram_client.upload_retry_failed_missing_encryption_header",
                    error_type=error_type,
                    response_hint="Instagram did not return a usable password encryption key header",
                    retry_url="Instagram password-encryption login",
                )
                raise InstagramLoginError(_LOGIN_HEADERS_MESSAGE) from retry_exc
            logger.exception(
                "instagram_client.upload_retry_failed",
                error=str(retry_exc),
                error_type=error_type,
            )
            raise InstagramLoginError("Instagram password authentication failed") from retry_exc
        except Exception as retry_exc:
            logger.exception(
                "instagram_client.upload_retry_failed",
                error=str(retry_exc),
                error_type=type(retry_exc).__name__,
            )
            return None

    async def _retry_upload_with_backoff(self, video_path: str, caption: str) -> str | None:
        backoff_seconds = 30
        logger.warning("instagram_client.upload_throttled_backing_off", seconds=backoff_seconds)
        await asyncio.sleep(backoff_seconds)
        try:
            media = await asyncio.to_thread(self._upload_with_fresh_login, video_path, caption)
            return self._extract_media_id(media)
        except InstagramLoginError:
            raise
        except Exception as retry_exc:
            logger.exception("instagram_client.upload_backoff_retry_failed", error=str(retry_exc))
            return None

    def _upload_with_fresh_login(self, video_path: str, caption: str) -> Any:
        client = _get_client_with_fresh_login()
        return client.clip_upload(path=Path(video_path), caption=caption)

    def _extract_media_id(self, media: Any) -> str | None:
        if media and hasattr(media, "pk"):
            logger.info("instagram_client.upload_succeeded", media_id=str(media.pk))
            return str(media.pk)
        if media and hasattr(media, "id"):
            logger.info("instagram_client.upload_succeeded", media_id=str(media.id))
            return str(media.id)
        logger.error("instagram_client.upload_missing_media_id")
        if media is not None:
            logger.debug("instagram_client.upload_returned_media", media=repr(media))
        else:
            logger.debug("instagram_client.upload_returned_none")
        return None

    async def get_media_info(self, media_pk: str) -> Any | None:
        try:

            def _get_info() -> Any:
                client = _get_instagram_client()
                return client.media_info(media_pk)

            return await asyncio.to_thread(_get_info)
        except Exception as exc:
            logger.exception("instagram_client.media_info_failed", error=str(exc))
            return None
