FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN addgroup --system app && adduser --system --ingroup app app
COPY pyproject.toml ./
COPY app ./app
RUN pip install .
COPY data/zuucrew_ops.sql ./data/zuucrew_ops.sql
COPY runbooks ./runbooks
COPY scripts ./scripts
RUN mkdir -p /app/runtime/memory && chown -R app:app /app
USER app

ENV DATABASE_PATH=/app/runtime/zuucrew.db MEMORY_PATH=/app/runtime/memory
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]

