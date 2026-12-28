FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --system flowforge && useradd --system --gid flowforge --home-dir /app flowforge
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir .
COPY --chown=flowforge:flowforge app ./app
COPY --chown=flowforge:flowforge alembic.ini .
COPY --chown=flowforge:flowforge alembic ./alembic
RUN python -c "import os; from pathlib import Path; [os.chmod(path, 0o644) for root in ('/app/app', '/app/alembic') for path in Path(root).rglob('*.py')]"
USER flowforge
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=172.30.0.250"]
