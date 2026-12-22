# Stage 1: Build frontend
# node:20-alpine, pinned by digest alone. The digest is what is resolved, so
# carrying the tag as well only invites the two to disagree. To bump: re-resolve
# with `curl -s https://hub.docker.com/v2/repositories/library/node/tags/20-alpine | jq -r .digest`.
FROM node@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
# --ignore-scripts: nothing in the tree needs a lifecycle script. Only
# fsevents (macOS-only) and msw declare one, and msw is used through
# msw/node, which needs no generated service worker.
RUN npm ci --production=false --ignore-scripts
COPY frontend/ ./
RUN npm run build

# Stage 2: Python backend + serve frontend
# python:3.12-slim, pinned by digest alone, matching the frontend stage above:
# the digest is what resolves, so carrying the tag as well only invites the two
# to disagree. Bump: re-resolve the library/python 3.12-slim digest.
# Root is the default user on purpose: the entrypoint uses it only to fix
# /app/data ownership, then drops to PUID:PGID before the app starts (see the
# RUN step below the entrypoint copy, and the image smoke test that checks it).
FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

LABEL maintainer="pineops"
LABEL org.opencontainers.image.title="Drone Unit Manager"
LABEL org.opencontainers.image.description="Self-hosted drone fleet management platform"
LABEL org.opencontainers.image.source="https://github.com/pineops/Drone-Unit-Manager"

WORKDIR /app

# age encrypts backups to the backup public key and decrypts a restore with
# the secret key given for it (app/services/age_crypto.py).
# curl is for the HEALTHCHECK below. Reports are drawn with ReportLab and
# matplotlib's Agg backend, which need no system graphics libraries.
# zlib1g is named so the security update is pulled in while the base image
# still ships an older build (CVE-2026-76844, fixed in Debian's deb13u1).
# The krb5 libraries (fixed in 1.21.3-5+deb13u2) and libzstd1 (fixed in
# 1.5.7+dfsg-1+deb13u1) are named for the same reason, as are glibc
# (CVE-2026-136270, fixed in 2.41-12+deb13u6), OpenSSL (CVE-2026-107494,
# fixed in 3.5.10-1~deb13u1) and shadow (CVE-2026-150246, fixed in
# 1:4.17.5-0+deb13u1).
RUN apt-get update && apt-get install -y --no-install-recommends \
    age \
    curl \
    libc-bin \
    libc6 \
    libgssapi-krb5-2 \
    libk5crypto3 \
    libkrb5-3 \
    libkrb5support0 \
    libssl3t64 \
    libzstd1 \
    login.defs \
    openssl \
    openssl-provider-legacy \
    passwd \
    zlib1g \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY backend/requirements.txt backend/requirements.lock.txt ./
# --require-hashes refuses any package whose contents do not match the
# lock, and --only-binary refuses source distributions, so nothing runs a
# setup.py at build time. Every requirement resolves to a wheel.
RUN pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements.lock.txt

# Copy backend code
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./alembic.ini

# Copy built frontend
COPY --from=frontend-build /app/frontend/dist ./static

# Copy entrypoint
COPY entrypoint.sh ./
# Everything the app writes lives under /app/data, so root buys nothing at
# runtime and costs a container escape being an escape as root.
#
# The container starts as root only so the entrypoint can give /app/data (a
# bind mount, which keeps the host's ownership) to the app's user, PUID:PGID
# (default 99:100, Unraid's nobody:users), and then drops to that user with
# setpriv before the app starts. A recreated or root-copied appdata folder
# therefore needs no manual chown. Started with --user, the entrypoint skips
# that and runs as given. setpriv comes with util-linux, in every Debian image;
# the check fails the build if that ever changes.
RUN chmod +x entrypoint.sh \
    && mkdir -p /app/data/uploads/documents /app/data/media_cache \
    && command -v setpriv

ENV DATA_DIR=/app/data
ENV DATABASE_URL=sqlite:////app/data/drone_unit_manager.db
# Unbuffered stdout/stderr so startup logs (including the fresh-install backup
# token) reach `docker logs` immediately instead of sitting in a block buffer.
ENV PYTHONUNBUFFERED=1
# The app runs as PUID:PGID with HOME still /root, which it cannot write, so
# matplotlib keeps its config and font cache in /tmp (writable by any user)
# instead of making a throwaway directory on every start.
ENV MPLCONFIGDIR=/tmp/matplotlib

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
