# syntax=docker/dockerfile:1.7
# ==============================================================================
# SpecialTech AI ERP — Backend (Python 3.11 + FastAPI + SQLAlchemy + Alembic)
# Build context: repository root (.)
#   docker build -f backend/Dockerfile .
# Optional build args:
#   INSTALL_DEV=true            — установить pytest / инструменты разработки
#   INSTALL_OCR_TESSERACT=true  — установить оффлайн OCR (tesseract-ocr + rus + pillow + pytesseract)
# ==============================================================================

FROM python:3.11-slim AS runtime

ARG INSTALL_DEV=false
ARG INSTALL_OCR_TESSERACT=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    UPLOAD_DIR=/app/backend/uploads \
    OCR_WEIGHTS_DIR=/app/backend/ocr_weights \
    FRONTEND_DIST_DIR=/app/dist

WORKDIR /app/backend

# Optional offline Tesseract OCR engine (Russian + English)
RUN if [ "$INSTALL_OCR_TESSERACT" = "true" ]; then \
        apt-get update && apt-get install -y --no-install-recommends \
            tesseract-ocr \
            tesseract-ocr-rus \
            tesseract-ocr-eng \
            libglib2.0-0 \
        && rm -rf /var/lib/apt/lists/*; \
    fi

# Install Python dependencies first for better Docker layer caching
COPY backend/requirements.txt backend/requirements-dev.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install -r requirements-dev.txt; fi \
    && if [ "$INSTALL_OCR_TESSERACT" = "true" ]; then pip install "pillow>=10.4.0,<12.0.0" "pytesseract>=0.3.13,<1.0.0"; fi

# Preserve repo relative layout (/app/backend + /app/db) so init_db.py resolves ../db/*.sql
COPY db /app/db
COPY backend /app/backend
COPY docker/entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Normalize line endings (Windows clone safety) and prepare non-root user
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh \
    && chmod +x /usr/local/bin/docker-entrypoint.sh \
    && groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --home-dir /app --shell /usr/sbin/nologin --no-create-home appuser \
    && mkdir -p /app/backend/uploads /app/backend/ocr_weights /app/dist \
    && chown -R appuser:appuser /app/backend/uploads /app/backend/ocr_weights /app/dist

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "-c", "import urllib.request, sys; r = urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=3); sys.exit(0 if r.status == 200 else 1)"]

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["serve"]
