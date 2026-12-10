FROM python:3.12-slim AS builder

RUN pip install --no-cache-dir uv==0.12.17

WORKDIR /app
COPY agent/pyproject.toml agent/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim

RUN useradd --create-home --uid 10001 app

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

COPY agent/main.py agent/graph.py agent/schemas.py agent/prompts.py agent/tools.py agent/entrypoint.sh ./
COPY agent/rag/ ./rag/
COPY policies/client.py ./policies/client.py

RUN chmod +x entrypoint.sh && chown -R app:app /app

USER app

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

EXPOSE 8001

CMD ["./entrypoint.sh"]