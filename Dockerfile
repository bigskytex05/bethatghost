FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 --shell /bin/bash appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY orchestrator/ orchestrator/
COPY kernel/       kernel/
COPY services/     services/
COPY vault/        vault/
COPY shared/       shared/
COPY tools/        tools/
COPY scheduler.json manifest.json.example ./

RUN mkdir -p /app/data && chown -R appuser:appuser /app

USER appuser

ENV BETHATGHOST_DB_URL=sqlite+pysqlite:////app/data/orchestrator.db
ENV BETHATGHOST_SCHEDULER_JSON=/app/scheduler.json

VOLUME ["/app/data"]

CMD ["python", "-m", "orchestrator.main"]
