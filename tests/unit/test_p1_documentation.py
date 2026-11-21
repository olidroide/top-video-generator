from pathlib import Path


def test_compose_shares_runtime_state_volume() -> None:
    compose_text = Path("docker-compose.yml").read_text(encoding="utf-8")

    assert "source: runtime-state" in compose_text
    assert "target: /app/run" in compose_text
    assert "runtime-state:" in compose_text


def test_compose_uses_configurable_external_bind_paths() -> None:
    compose_text = Path("docker-compose.yml").read_text(encoding="utf-8")

    assert "${TOP_VIDEO_GENERATOR_DB_HOST_PATH:-./db}" in compose_text
    assert "${TOP_VIDEO_GENERATOR_VIDEOS_HOST_PATH:-./videos}" in compose_text
    assert "${TOP_VIDEO_GENERATOR_LOGS_HOST_PATH:-./logs}" in compose_text
    assert "${TOP_VIDEO_GENERATOR_SECRETS_HOST_PATH:-./secrets}" in compose_text
