# syntax=docker/dockerfile:1

# ---- 1. build the panel -------------------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. backend + built panel in one image -------------------------------------------------
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH="/srv/backend/.venv/bin:$PATH" \
    AUR_DATA_DIR=/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libmediainfo0v5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv

WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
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
