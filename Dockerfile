# One container: builds the React app, then serves it together with the API.

# ---- web ----
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- app ----
FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY backend/app ./app
COPY backend/data ./data
COPY --from=web /web/dist ./web
RUN useradd --create-home --uid 10001 app
USER app
ENV PYTHONUNBUFFERED=1 \
    STATIC_DIR=/app/web \
    TRUST_PROXY=1 \
    OMP_THREAD_LIMIT=1 \
    PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
