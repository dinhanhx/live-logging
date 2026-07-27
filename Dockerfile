FROM python:3.12-slim

WORKDIR /app
COPY src ./src
COPY static ./static

RUN pip install --no-cache-dir "fastapi[standard]" redis structlog

ENV PYTHONPATH=/app/src

EXPOSE 8000
CMD ["uvicorn", "live_logging.main:app", "--host", "0.0.0.0", "--port", "8000"]
