# The online version of the app, as Cloud Run runs it.
# GitHub builds and deploys this automatically: see .github/workflows/deploy.yml.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Amsterdam \
    PADEL_PORT=8080

WORKDIR /app
COPY . .
# Editable install, same as on your PC, so the app finds its files the same way.
RUN pip install -e . \
    && useradd --create-home --uid 10001 app \
    && mkdir -p data \
    && chown -R app:app /app
USER app

EXPOSE 8080
CMD ["python", "-m", "padel.serve"]
