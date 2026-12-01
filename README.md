# top-video-generator

Generate automatically a video resume with the most view growing in a weekly/daily basis.

## Architecture Overview

This application fetches daily/weekly top YouTube music videos for a configured region (currently Bollywood/India), stores timeseries data and metadata, generates videos (horizontal and vertical formats), and publishes to YouTube, Instagram, and TikTok.

The diagram below is intentionally high-level. Detailed layer boundaries, migration status, and architecture rules are maintained in `ARCHITECTURE.md`.

### System Components

```mermaid
flowchart LR
    classDef edge        fill:#334155,stroke:#7DD3FC,stroke-width:2px,color:#F8FAFC
    classDef application fill:#1D4ED8,stroke:#93C5FD,stroke-width:2px,color:#EFF6FF
    classDef domain      fill:#065F46,stroke:#34D399,stroke-width:3px,color:#ECFDF5
    classDef infra       fill:#C2410C,stroke:#FDBA74,stroke-width:2px,color:#FFF7ED
    classDef platform    fill:#BE185D,stroke:#F9A8D4,stroke-width:2px,color:#FFF1F2
    classDef store       fill:#047857,stroke:#6EE7B7,stroke-width:2px,color:#ECFDF5

    subgraph Ingestion ["📥 Ingestion"]
        FETCH(["Fetch Trending\nYouTube API ingestion"]):::infra
        SCORE{{"Rank & Select\nApplication orchestration"}}:::application
    end

    subgraph Media ["🎬 Media Pipeline"]
        RENDER(["Render Videos\nmoviepy / ffmpeg" ]):::infra
        ASSETS["Templates & Assets\nfonts, images, overlays"]:::edge
    end

    subgraph Delivery ["🚀 Delivery"]
        PUBLISH(["Publish Jobs\nvertical + weekly" ]):::infra
        WEB["Web Interface\nFastAPI + Jinja2 SSR"]:::edge
    end

    subgraph Persistence ["💾 Persistence"]
        TS[("TinyFlux<br/>Timeseries")]:::store
        DB[("TinyDB<br/>Metadata")]:::store
        VID[("Video Assets<br/>videos/")]:::store
    end

    subgraph Platforms ["🌍 External Platforms"]
        YT["YouTube"]:::platform
        IG["Instagram"]:::platform
        TT["TikTok"]:::platform
    end

    CORE(("Canonical Models\nDomain + Ports")):::domain

    FETCH --> SCORE
    SCORE --> CORE
    RENDER --> CORE
    PUBLISH --> CORE
    WEB -.-> DB
    WEB -.-> TS
    FETCH ==> TS
    FETCH ==> DB
    SCORE --> RENDER
    RENDER -.-> ASSETS
    RENDER ==> VID
    PUBLISH -.-> VID
    PUBLISH ==> YT
    PUBLISH ==> IG
    PUBLISH ==> TT

    style Ingestion fill:#E0F2FE,stroke:#0EA5E9,stroke-width:2px,color:#0C4A6E
    style Media fill:#FEF3C7,stroke:#F59E0B,stroke-width:2px,color:#451A03
    style Delivery fill:#D1FAE5,stroke:#10B981,stroke-width:2px,color:#064E3B
    style Persistence fill:#DCFCE7,stroke:#22C55E,stroke-width:2px,color:#14532D
    style Platforms fill:#FCE7F3,stroke:#EC4899,stroke-width:2px,color:#831843
```

Scoring note: ranking logic is canonically implemented in `src/domain/services/scoring_service.py` and orchestrated by application/use-case flows. Fetch-data orchestration lives in `src/application/fetch_data_use_case.py`, and weekly horizontal publish orchestration lives in `src/application/publish_video_use_case.py`; remaining delivery-layer cleanup is concentrated in shared entrypoint wiring and web contract hardening.

### Key Components

#### 1. Data Ingestion (`src/entrypoints/fetch_data.py`)
- Scheduled daily fetch from YouTube API
- Stores video metadata and view counts
- Calculates view growth and rankings
- Writes to TinyFlux (timeseries) and TinyDB (metadata)

#### 2. Video Processing Pipeline
- **Downloader** (`src/infrastructure/video/downloader.py`): Uses yt-dlp to fetch source videos
- **Processing** (`src/infrastructure/video/compositor.py`, `src/infrastructure/video/renderer.py`): Composites templates, overlays, and transitions
- **Workers** (`src/entrypoints/workers/post_processor.py`): ZeroMQ-based parallel processing

#### 3. Publishing Scripts
- **Daily Vertical** (`src/entrypoints/publish_vertical.py`): Top 5 videos, vertical format for Reels/Shorts
- **Weekly Horizontal** (`src/entrypoints/publish_video.py`): Top videos, horizontal format for YouTube

#### 4. Platform Clients
- **YouTube** (`src/infrastructure/youtube/yt_client.py`): OAuth2, video upload, playlist management
- **TikTok** (`src/infrastructure/social/tiktok_client.py`): OAuth2, video upload with chunked transfer
- **Instagram** (`src/infrastructure/social/instagram_client.py`): Session-based auth via instagrapi

#### 5. Web Interface (`src/web/main.py`)
- FastAPI + Jinja2 SSR
- Protected admin setup and OAuth callback handlers
- Video ranking viewer with date navigation
- Session-bound CSRF protection for admin mutations
- Background task triggers with preflight validation

### Technology Stack

- **Backend**: Python 3.13, FastAPI, Pydantic
- **Video**: moviepy, yt-dlp, ffmpeg, PIL
- **Storage**: TinyFlux (timeseries CSV), TinyDB (JSON)
- **Web**: Jinja2 templates, HTMX 4.0.2
- **Architecture**: runtime health, task logs, and publisher status/toggles are delegated through application use cases and adapters
- **Deployment**: Docker, Docker Compose
- **Package Management**: uv (ultrafast Python package manager)

### Configuration

All configuration is via environment variables with `TOP_MUSIC_` prefix:

```bash
# Copy .env.example to .env for local runs and Docker Compose.
# Use .env.local only if you want an optional untracked override on the same machine.
# Paths in .env and .env.local are resolved from the repository root.
# Run uv, make, and docker compose commands from the repository root.

# Core settings
TOP_MUSIC_ENV=production|development
TOP_MUSIC_DAYS_BETWEEN_TOP=7

# YouTube API
TOP_MUSIC_YT_CLIENT_SECRET_FILE=secrets/yt_client_secret.json
TOP_MUSIC_YT_SEARCH_REGION_CODE=IN
TOP_MUSIC_YT_SEARCH_LANGUAGE_CODE=hi

# Platform credentials (see .env.example)
```

### Current Architecture Issues

1. **Entrypoint Boundary Debt**: fetch-data and weekly horizontal publish orchestration are now use-case owned, but selected entrypoints still contain dependency-wiring detail that should continue moving toward reusable factories and thinner delivery shells.

2. **Web Delivery Layer Stabilization**: route modules are split under `src/web/routes/`, but SSR/HTMX fragment contracts, auth/error feedback, and template boundary tests still need hardening.

3. **Monolithic Deployment**: A single container still handles fetch, processing, publishing, and web delivery via the `STEP` environment variable.

4. **Local Storage Limits**: TinyDB and TinyFlux remain a good fit for single-instance deployments, but they still lack native concurrency controls and stronger operational tooling.

5. **Operational Observability**: `/health` and `/admin/metrics/status` expose operational state, but task history, scheduler heartbeat/error reporting, storage integrity, and cross-process observability still need hardening.

6. **Scoring Consistency**: domain scoring service is canonical, but consistency hardening and regression coverage should continue for ranking semantics.

### Improvements Implemented

✅ **Hexagonal Split** (`src/domain`, `src/application`, `src/adapters`, `src/infrastructure`): Core migration out of legacy god files is completed
✅ **Fetch Orchestration Extraction** (`src/application/fetch_data_use_case.py`): daily fetch orchestration moved out of the fetch entrypoint into the application layer
✅ **Weekly Horizontal Publish Extraction** (`src/application/publish_video_use_case.py`): weekly orchestration, idempotency checks, and release persistence now run in the application layer
✅ **Vertical Publish Fault Isolation** (`src/application/publish_vertical_use_case.py`): multi-platform publish fan-out now isolates per-publisher exceptions so one failure does not cancel the full batch
✅ **Integration Check Contract Hardening** (`src/application/check_platform_connection_use_case.py`): unexpected checker failures now return consistent `IntegrationCheckResult` payloads instead of leaking exceptions upward
✅ **Async Isolation** (`src/infrastructure/`): Blocking integrations are isolated with `asyncio.to_thread()`
✅ **Retry Utilities** (`src/utils/retry.py`): Exponential backoff with jitter for resilient uploads
✅ **Runtime Health** (`/health` endpoint): Application use cases and infrastructure/adapters now provide health checks for ffmpeg, templates, and database
✅ **Admin Metrics** (`/admin/metrics/status`): Persists fetch/upload/processing counters and errors through TinyFlux
✅ **Task and Publisher Read Models**: Task logs and publisher status/toggles are delegated to application use cases backed by task-log and publisher adapters
✅ **Admin Security**: Production session-secret validation, hardened cookies, session revocation, CSRF validation, OAuth state validation, and protected setup mutations
✅ **Task Dispatch Preflight**: Validates task, publisher, force, and runner conditions before persisting queued state
✅ **HTMX 4 Fragment Contracts**: Uses stable fragment IDs, `outerHTML` task-log swaps, and accessible 4xx mutation feedback
✅ **Lock-Safe Task Tracking**: Busy execution locks are reported as skipped/failed instead of successful
✅ **CI/CD** (`.github/workflows/ci.yml`, `.github/workflows/docker-publish.yml`): Automated testing, linting, type checking, image publishing, and pinned Ubuntu 24.04 runners

### Planned Improvements

- [ ] Separate container services for ingest/process/publish
- [ ] Implement dead-letter queue for failed uploads
- [ ] Add integration tests with mocked external APIs
- [ ] Continue standardizing SSR/HTMX auth and error fragment contracts beyond task, connection, and publisher mutations
- [ ] Add authenticated admin browser coverage; current verified browser coverage is limited to public Playwright checks
- [ ] Add stronger scheduler heartbeat and storage-integrity reporting
- [ ] Consolidate remaining entrypoint dependency wiring
- [ ] Establish measured storage migration gates for TinyDB/TinyFlux

### Explicit Non-Goals

- Prometheus metrics export is out of scope for this project. Operational counters are persisted in TinyFlux and exposed through the authenticated `/admin/metrics/status` fragment; `/metrics` is not registered.
- A message broker is out of scope for this project. Jobs are not distributed across multiple machines, so adding Redis or RabbitMQ would add operational complexity without solving a real problem.
- Migrating metadata storage away from TinyDB is not a current project goal. For the current single-server workload, TinyDB and TinyFlux remain an acceptable fit.

### Near-Term Next Steps

- Continue consolidating shared publish dependency wiring into reusable factories so entrypoints remain thin delivery shells.
- Tighten web route and template contract tests under `src/web/routes/` to make SSR/HTMX fragments safer to change.
- Keep improving scheduler resilience with stronger per-job isolation, retries, and explicit partial-failure reporting.
- Complete storage integrity and migration-readiness metrics before reconsidering TinyDB/TinyFlux alternatives.

## Quick Start

### Prerequisites

- Python 3.13
- ffmpeg installed
- ImageMagick installed
- Docker (optional)

### Local Development

Important: the file paths configured in `.env` and `.env.local` are relative to the repository root. Run the commands below from the repository root so paths like `secrets/...`, `db/...`, `logs/...`, and `src/resources/...` resolve correctly.

```bash
# Install dependencies and git hooks
make dev-install
make install-hooks

# Run web server
uv run api-server

# Run data fetch
uv run fetch-data

# Run daily publish
uv run publish-vertical

# Run weekly publish
uv run publish-video

# Dry-run legacy db migration (no writes)
uv run migrate-legacy-data

# Apply legacy db migration (creates source backup)
uv run migrate-legacy-data --apply

# Run quality checks
make quality

# Run the full pre-push gate manually
make pre-push-check
```

### Optional TikTok Support

TikTok publishing now depends on the optional `tiktok` extra.

Use the default install if you do not need TikTok publishing:

```bash
uv sync --all-groups
```

Install the TikTok extra only when you want TikTok integration enabled:

```bash
uv sync --all-groups --extra tiktok
```

TikTok uploader runtime also requires Playwright browser binaries:

```bash
uv run playwright install
```

### Git Hooks

This repository uses pre-commit as the single hook runner for both commit and push checks.

Run this once per clone:

```bash
make install-hooks
```

What happens after that:

- `git commit` runs the `pre-commit` stage with fast checks for merge conflicts, private keys, whitespace cleanup, `ruff check --fix`, and `ruff format`.
- `git push` runs the `pre-push` stage with the full repository gate: `make quality` plus `pytest tests/ -x -q --ignore=tests/integration/video`.

Important: a commit can pass and a push can still fail. This is expected because `pre-push` runs stricter checks (including `ty check` through `make quality`) that are not part of the fast `pre-commit` stage.

Useful manual commands:

```bash
# Run all pre-commit hooks across the repository
make pre-commit-run

# Run the same checks used by the pre-push hook
make pre-push-check
```

If this clone used the older tracked `.githooks/` setup before, rerun `make install-hooks` to migrate to the native `.git/hooks` installation managed by pre-commit.

### Docker

The commands below also assume you are in the repository root.

```bash
# 1) Prepare local config and secrets
cp .env.example .env
mkdir -p db logs videos secrets
sudo chown -R 1000:1000 db logs videos
chmod 0755 db logs videos
chmod 0700 secrets

# 2) Fill .env and place secrets under ./secrets
#    - ./secrets/yt_client_secret.json
#
# Optional: create .env.local if you want an extra untracked override layer.

# 3) Pull and start the long-running services
docker compose pull
docker compose up -d web scheduler

# Run a specific step manually
docker compose run --rm -e "STEP=fetch_data" top-video-generator
```

For a production host that keeps configuration outside the checkout, set absolute
host paths and pass the real environment file explicitly:

```bash
docker compose \
  --env-file /home/apus/external/top-video-generator/.env \
  -f /top-video-generator/docker-compose.yml \
  pull

docker compose \
  --env-file /home/apus/external/top-video-generator/.env \
  -f /top-video-generator/docker-compose.yml \
  up -d web scheduler
```

The external environment file must define
`TOP_VIDEO_GENERATOR_DB_HOST_PATH`, `TOP_VIDEO_GENERATOR_VIDEOS_HOST_PATH`,
`TOP_VIDEO_GENERATOR_LOGS_HOST_PATH`, `TOP_VIDEO_GENERATOR_SECRETS_HOST_PATH`,
and `TOP_VIDEO_GENERATOR_ENV_FILE` when the Compose file's own `.env` would not
point to the external file. Host bind directories must exist before Compose
starts and must be owned by UID/GID `1000:1000` for the container's `app`
user. Compose refuses to create missing bind sources automatically.

The default production topology now runs two services from the same image:

- `web`: FastAPI application on port `8080`
- `scheduler`: internal 24/7 scheduler that runs `fetch_data`, `vertical_publish`, and `weekly_publish`

The `secrets` bind mount is read-only. The live Instagram session is written to
`/app/run/instagram_session.json`, backed by the `runtime-state` named volume.
A legacy `secrets/instagram_session.json` is used only as a seed when no runtime
session is available and is automatically migrated to the named volume.

The tracked `.env.example` file is now the single template for both local runs and Docker Compose. Put real secrets in `.env`, and use `.env.local` only as an optional untracked override.

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
