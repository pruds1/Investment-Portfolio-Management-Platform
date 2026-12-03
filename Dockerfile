FROM node:22-bookworm-slim AS ui
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./frontend/
WORKDIR /src/frontend
RUN npm ci
COPY frontend /src/frontend
COPY app /src/app
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-install-project
COPY app ./app
COPY --from=ui /src/app/static/ui ./app/static/ui
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app \
    DATABASE_URL=sqlite:////data/portfolio.db \
    SEED_ON_STARTUP=1
RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
