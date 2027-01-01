# Multi-stage production image for SYNQORA (React SPA + Flask API / background worker).
# The same image runs either:
#   - API + built React UI: gunicorn -c deploy/gunicorn.conf.py "backend.app:create_app()"
#   - Background worker:    python -m backend.worker

FROM node:22-alpine AS frontend-build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=5000 \
    SERVE_FRONTEND=true \
    TRUST_PROXY=true

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip && pip install -r backend/requirements.txt

COPY backend/ ./backend/
COPY deploy/gunicorn.conf.py ./deploy/gunicorn.conf.py
COPY deploy/start_combined.sh ./deploy/start_combined.sh
COPY --from=frontend-build /src/frontend/dist ./frontend/dist

RUN chmod +x /app/deploy/start_combined.sh \
    && addgroup --system synqora \
    && adduser --system --ingroup synqora --home /home/synqora synqora \
    && chown -R synqora:synqora /app

USER synqora

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.environ.get('PORT', '5000'); urllib.request.urlopen(f'http://127.0.0.1:{p}/api/health', timeout=4).read()"

CMD ["gunicorn", "-c", "deploy/gunicorn.conf.py", "backend.app:create_app()"]
