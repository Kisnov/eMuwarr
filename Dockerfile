# syntax=docker/dockerfile:1
# ── Stage 1: Build frontend ──────────────────────────────────────────────────
FROM --platform=$BUILDPLATFORM node:26-alpine AS frontend-builder

WORKDIR /build/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ── Stage 2: Python runtime ───────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

LABEL org.opencontainers.image.title="eMuwarr"
LABEL org.opencontainers.image.description="Upload manager for eMuwarez with Radarr/Sonarr integration"
LABEL org.opencontainers.image.source="https://github.com/Kisnov/eMuwarr"

# System dependencies. mediainfo/ffmpeg/mktorrent are needed by the bundled
# Uploadrr (mediainfo also by our own nomenclature); mkvtoolnix (mkvmerge)
# is what our own nomenclature uses to reorder/rename tracks. These same three (mediainfo,
# ffmpeg's ffprobe, mkvtoolnix's mkvmerge) are also the whole toolset behind
# services/source_engine (see docs/source_engine.md) — no extra package
# needed for it.
# mesa-vulkan-drivers: Vulkan por CPU para el libplacebo de ffmpeg, con el que Uploadrr saca las capturas de
# un Dolby Vision perfil 5.
# libbluray-bin: bd_list_titles, which reads the languages of a Blu-ray ISO for the app (MediaInfo cannot see them).
# upgrade: los arreglos de seguridad de Debian que la imagen base de Python aún no trae.
# APT_UPGRADE_DATE cambia cada día: sin él, la caché de buildx reutiliza esta capa y el upgrade no vuelve a correr.
ARG APT_UPGRADE_DATE=unknown
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    mediainfo ffmpeg mktorrent mkvtoolnix mesa-vulkan-drivers libbluray-bin \
    && rm -rf /var/lib/apt/lists/*

# mkbrr: Uploadrr crea el .torrent con él si está en el PATH (si no, con torf).
# Versión y checksums fijados: al subir MKBRR_VERSION hay que cambiar los dos sha256
# (mkbrr_<versión>_checksums.txt de la release).
ARG TARGETARCH
ARG MKBRR_VERSION=1.27.0
RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) arch=x86_64; sum=962323dd30083154fd6f5e1a46a5951a49db726ad93510c3e3c5f74a33d6912f ;; \
      arm64) arch=arm64; sum=63529e28c05e2d29c9d1327bbc43ef84f9e2ab4c25f2dd853ecf0f0a35c5a675 ;; \
      *) echo "mkbrr no tiene binario para ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    python3 -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/mkbrr.tar.gz')" \
      "https://github.com/autobrr/mkbrr/releases/download/v${MKBRR_VERSION}/mkbrr_${MKBRR_VERSION}_linux_${arch}.tar.gz"; \
    echo "${sum}  /tmp/mkbrr.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/mkbrr.tar.gz -C /usr/local/bin mkbrr; \
    rm /tmp/mkbrr.tar.gz; \
    mkbrr version

# oxipng: Uploadrr optimizes the screenshots with it when it is in PATH (SCREENS.use_oxipng).
# Like mkbrr: bumping OXIPNG_VERSION means updating both sha256 (each release asset's digest).
ARG OXIPNG_VERSION=10.2.1
RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) arch=x86_64; sum=46e3c4beb9aae57290ad809dd3374b07153579d3322a3778c53900633618b7c6 ;; \
      arm64) arch=aarch64; sum=f51bb7c9836202da52a8181549641940662aa87ec2e3ae68115d822d893015b3 ;; \
      *) echo "oxipng no tiene binario para ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    dir="oxipng-${OXIPNG_VERSION}-${arch}-unknown-linux-gnu"; \
    python3 -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/oxipng.tar.gz')" \
      "https://github.com/oxipng/oxipng/releases/download/v${OXIPNG_VERSION}/${dir}.tar.gz"; \
    echo "${sum}  /tmp/oxipng.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/oxipng.tar.gz -C /usr/local/bin --strip-components=1 "${dir}/oxipng"; \
    rm /tmp/oxipng.tar.gz; \
    oxipng --version

# go-bdinfo: the BDInfo report of a full Blu-ray (BDMV folder or ISO) that Uploadrr sends to the tracker.
# Pinned like mkbrr: bumping GO_BDINFO_VERSION means updating both sha256 (checksums.txt of the release).
ARG GO_BDINFO_VERSION=0.4.2
RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) sum=8794988af6e154bc34ceccd8c327e4eb2b6386e10f248a20e21e190d472fe9b1 ;; \
      arm64) sum=f9f791534b48ad6c507bef3284be8a8395edc2f7193ac18f7bcde2a5e22467dd ;; \
      *) echo "go-bdinfo has no binary for ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    python3 -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/bdinfo.tar.gz')" \
      "https://github.com/autobrr/go-bdinfo/releases/download/v${GO_BDINFO_VERSION}/bdinfo_${GO_BDINFO_VERSION}_linux_${TARGETARCH:-amd64}.tar.gz"; \
    echo "${sum}  /tmp/bdinfo.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/bdinfo.tar.gz -C /usr/local/bin bdinfo; \
    rm /tmp/bdinfo.tar.gz; \
    bdinfo version

WORKDIR /app

# Dependencias web antes que el código: un cambio en emuwarez_uploadrr/ no las reinstala.
# Salen del extra `web` de pyproject.toml, con las versiones fijadas en constraints.txt.
COPY pyproject.toml constraints.txt ./
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['project']['optional-dependencies']['web'], sep='\n')" > /tmp/web.txt \
    && pip install --no-cache-dir -c constraints.txt -r /tmp/web.txt \
    && rm /tmp/web.txt

# Bundle Uploadrr as an internal dependency — like mediainfo/ffmpeg, the
# user configures nothing, and it is NEVER an external bind mount. Installed
# under /opt (NOT /app, or setuptools' flat-layout discovery would clash with
# our own package). uploadrr.path defaults to /opt/Uploadrr
# (services/uploadrr_contract.py). What Uploadrr writes and must survive a
# rebuild/recreate (config.yaml, cookies/ and tmp/) is symlinked into
# /config/Uploadrr below, so the user mounts nothing beyond the /config volume
# they already have. The rest of data/ (services.json, tags.json, templates...)
# stays real in the image: a new image updates it.
#
# Uploadrr vive en este mismo repo (uploadrr/): la imagen lleva el código del mismo commit que la app.
# Uploadrr no versiona data/config.yaml: el entrypoint lo crea en /config desde su ejemplo la primera vez.
# Sus dependencias antes que su código: un cambio en uploadrr/ no las reinstala.
COPY uploadrr/requirements.txt /tmp/uploadrr-requirements.txt
RUN pip install --no-cache-dir -r /tmp/uploadrr-requirements.txt && rm /tmp/uploadrr-requirements.txt
COPY uploadrr/ /opt/Uploadrr/
RUN rm -rf /opt/Uploadrr/data/cookies /opt/Uploadrr/tmp \
    && ln -sf /config/Uploadrr/data/config.yaml /opt/Uploadrr/data/config.yaml \
    && ln -s /config/Uploadrr/data/cookies /opt/Uploadrr/data/cookies \
    && ln -s /config/Uploadrr/tmp /opt/Uploadrr/tmp \
    && chmod -R a+rX /opt/Uploadrr \
    && chmod 1777 /opt/Uploadrr/data
# Solo data/ admite escritura (el índice de torrents que deja Uploadrr): el UID
# del contenedor (PUID/PGID, `user:` del compose) no se conoce al construir, y con
# el bit sticky no puede borrar ni sustituir lo que trae la imagen. El código es de
# solo lectura. Los destinos de los enlaces los crea docker-entrypoint.sh.

# El código de la app, después de lo que casi no cambia.
COPY emuwarez_uploader.py ./
COPY emuwarez_uploadrr/ ./emuwarez_uploadrr/

RUN pip install --no-cache-dir --no-deps -e .

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Copy built frontend — app.py resolves frontend/dist relative to its own
# location: Path(__file__).parent.parent.parent / "frontend" / "dist"
# With WORKDIR=/app and app.py at /app/emuwarez_uploadrr/web/app.py,
# _REPO_ROOT = /app, so frontend/dist must be at /app/frontend/dist.
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

# Runtime environment
# Sello de versión: lo lee services/version_info.py para la tarjeta de
# Diagnóstico y para saber si hay una imagen más nueva publicada. Se pasan con
# --build-arg al construir; sin ellos vale "unknown" y la comprobación se
# desactiva sola, diciéndolo, en vez de inventarse un estado.
ARG APP_COMMIT=unknown
ARG APP_BUILD_DATE=unknown
ENV APP_COMMIT=${APP_COMMIT}
ENV APP_BUILD_DATE=${APP_BUILD_DATE}
LABEL org.opencontainers.image.revision=${APP_COMMIT}
LABEL org.opencontainers.image.created=${APP_BUILD_DATE}

ENV CONFIG_DIR=/config
ENV TZ=Europe/Madrid
ENV PYTHONUNBUFFERED=1

# Config directory — mount a persistent volume here
VOLUME ["/config"]

EXPOSE 9494

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9494/api/health', timeout=5).read()" || exit 1

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python3", "emuwarez_uploader.py", "web", "serve", "--host", "0.0.0.0", "--port", "9494"]
