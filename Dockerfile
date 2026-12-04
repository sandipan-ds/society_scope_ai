# Society Scope AI — all-in-one image (no GPU, no PyTorch).
#
# Runtime data (workbook, app_state JSON, chroma store, ONNX models) is
# mounted from ./data at run time, so the image stays code-only and data
# persists across containers.

FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/

WORKDIR /app/backend
EXPOSE 8000

# Data is mounted at /app/data (see docker-compose.yml / DEPLOY.md).
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
