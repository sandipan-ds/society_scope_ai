# Society Scope AI — all-in-one image (no GPU, no PyTorch).
#
# Runtime data (workbook, app_state JSON, chroma store, ONNX models) is
# mounted from ./data at run time, so the image stays code-only and data
# persists across containers.

FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser backend/ backend/
RUN mkdir -p /app/data && chown -R appuser:appuser /app

USER appuser
WORKDIR /app/backend
EXPOSE 8000

# Data is mounted at /app/data (see docker-compose.yml / DEPLOY.md).
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
