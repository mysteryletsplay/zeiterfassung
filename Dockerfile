FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt \
 && useradd --system --uid 10001 --home /srv --shell /usr/sbin/nologin zeit

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod 0555 /entrypoint.sh && chown -R root:root /srv && chmod -R a-w /srv

USER zeit
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
ENTRYPOINT ["/entrypoint.sh"]
