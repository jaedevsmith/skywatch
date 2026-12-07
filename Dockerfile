# SkyWatch in a container. Debian 13, the same Python 3.13 / pygame 2.6 as Raspberry Pi OS, from the
# same packages install.sh uses, so it builds on x86 servers and on a Pi alike.
#
#   docker compose up -d --build        then open http://<host>:8095/
#
FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SDL_AUDIODRIVER=dummy \
    HOME=/data \
    TZ=America/Chicago \
    SKYWATCH_WEB_PORT=8080

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        python3 python3-pygame python3-requests python3-evdev python3-sgp4 \
        fonts-dejavu-core tzdata ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

# Non-root. (The Pi framebuffer profile in docker-compose.yml adds the host's video/input groups.)
RUN useradd --create-home --home-dir /data --uid 1000 skywatch

WORKDIR /app
COPY skywatch.py ./
COPY skywatch_app ./skywatch_app
RUN python3 -m compileall -q skywatch.py skywatch_app

# Settings, logbook and the map/tile cache all live under $HOME (/data): keep it in a volume.
VOLUME ["/data"]
USER skywatch
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${SKYWATCH_WEB_PORT:-8080}/healthz" || exit 1

ENTRYPOINT ["python3", "/app/skywatch.py"]
CMD []
