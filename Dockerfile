FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check \
    && groupadd --gid 10001 yourworld \
    && useradd --uid 10001 --gid 10001 --no-create-home yourworld

COPY alembic.ini ./alembic.ini
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY migrations/ ./migrations/
COPY scripts/docker_entrypoint.sh scripts/playtest_healthcheck.py ./scripts/
RUN sed -i 's/\r$//' scripts/docker_entrypoint.sh \
    && chmod 755 scripts/docker_entrypoint.sh \
    && mkdir -p .cache \
    && chown -R 10001:10001 /app/.cache

USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/app/scripts/docker_entrypoint.sh"]
