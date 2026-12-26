FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# Only what the worker runs. The manual test scripts stay in the repo (scripts/),
# except show.py, a read-only helper: kubectl exec deploy/warden-executor -- python scripts/show.py <job-id>
COPY worker.py rollback_manager.py actions.py policy.py verifier.py snapshot.py \
     repository.py db.py models.py schemas.py k8s_client.py ./
COPY scripts/show.py ./scripts/show.py

ENV PATH="/app/.venv/bin:$PATH"

RUN useradd --uid 10001 --no-create-home executor
USER 10001

CMD ["python", "worker.py"]