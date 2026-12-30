# syntax=docker/dockerfile:1

# ---- 1. build the panel -------------------------------------------------------------------
# The panel is static files: build it once, on the machine that builds, whatever the image is for.
FROM --platform=$BUILDPLATFORM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. Python dependencies ---------------------------------------------------------------
FROM python:3.12-slim-bookworm AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/srv/backend/.venv/bin:$PATH" \
    AUR_DATA_DIR=/data

# amd64 and arm64 have ready-made wheels for every dependency. The other architectures compile some of them (cryptography and bcrypt
# are Rust), so only their builder gets the compilers. Nothing of it reaches the final image.
FROM base AS builder-amd64
FROM base AS builder-arm64

FROM base AS compiler
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential autoconf automake libtool pkg-config libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rust:1-slim-bookworm /usr/local/rustup /usr/local/rustup
COPY --from=rust:1-slim-bookworm /usr/local/cargo /usr/local/cargo
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH="/usr/local/cargo/bin:$PATH"

FROM compiler AS builder-arm
FROM compiler AS builder-386
FROM compiler AS builder-ppc64le

FROM builder-${TARGETARCH} AS deps
RUN pip install --no-cache-dir "uv>=0.5,<0.6"
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- 3. backend + built panel in one image -------------------------------------------------
FROM base

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libmediainfo0v5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/backend
COPY --from=deps /srv/backend /srv/backend
COPY backend/app ./app
COPY LICENSE NOTICE /srv/
COPY --from=web /web/dist /srv/frontend/dist

# Which build this is (set by the release workflow; a plain `docker build` says "dev"). Late on purpose: it changes with every
# build and must not invalidate the dependency layers above.
ARG VERSION=dev
ARG COMMIT=
ARG BUILT=
ENV AUR_VERSION=$VERSION AUR_COMMIT=$COMMIT AUR_BUILT=$BUILT
LABEL org.opencontainers.image.title="AutoUploadrr" \
      org.opencontainers.image.description="Web panel that prepares releases and publishes them to UNIT3D trackers" \
      org.opencontainers.image.version=$VERSION \
      org.opencontainers.image.revision=$COMMIT \
      org.opencontainers.image.created=$BUILT

# Unprivileged user; /data holds the database, secret key, uploaded files and work files.
RUN useradd --system --uid 10001 --home-dir /srv aur \
    && mkdir -p /data && chown -R aur:aur /data
USER aur
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
