FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers PATH="/srv/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
# Playwright's own Node.js needs libatomic1, which the slim image lacks.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && uv sync --locked --no-dev --no-cache \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*

COPY app app
COPY prompts prompts

# Empty: use the browser installed above, not Google Chrome.
ENV APP_HOST=0.0.0.0 PDF_BROWSER_CHANNEL="" DATA_DIR=/data
CMD ["python", "-m", "app.main"]
