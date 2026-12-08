# Python is interpreted, so a slim runtime image is sufficient.
FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8080

# Install pinned dependencies first (cached layer), then copy only runtime source.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY cmd/ ./cmd/
COPY internal/ ./internal/

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"

CMD ["python", "-m", "cmd.app.main"]
