# Base image: Python 3.11, slim variant (Debian without extras)
FROM python:3.11-slim

# No .pyc files, logs straight to the terminal, no pip version check.
# pip runs as root on purpose (packages owned by root), so silence its warning.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app

# Unprivileged user to run the app. Created early: this layer almost never changes.
RUN useradd --create-home --uid 10001 appuser

# Dependencies first: if only main.py changes, Docker reuses this layer
# and pip install shows up as CACHED.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Then the code. It stays owned by root, so the app cannot modify it.
COPY main.py .

USER appuser

EXPOSE 8000

# Docker marks the container healthy only when /health answers.
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

# 0.0.0.0 so the app is reachable from outside the container
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
