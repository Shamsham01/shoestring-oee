# syntax=docker/dockerfile:1
FROM python:3.13.18-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .

# collectstatic only reads settings; these placeholder values exist for this one
# command and are not baked into the image environment.
RUN DJANGO_SECRET_KEY=build-only POSTGRES_PASSWORD=build-only \
    python manage.py collectstatic --noinput \
    && chmod +x docker-entrypoint.sh

# The media volume is mounted on a read-only root filesystem. Create and chown
# it before dropping privileges, or Docker initialises the mount as root and
# location-chat photo saves fail with PermissionError.
RUN mkdir -p /app/media && chown app:app /app/media

USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import sys,urllib.request as u; r=u.Request('http://127.0.0.1:8000/api/v1/health/', headers={'Host': 'localhost'}); sys.exit(0 if u.urlopen(r, timeout=4).status == 200 else 1)"

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["gunicorn"]
