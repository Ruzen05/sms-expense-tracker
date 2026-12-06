FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/app/data/expenses.db \
    CHARTS_DIR=/app/data/charts \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=8080

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY samples ./samples

RUN uv pip install --system --no-cache . && mkdir -p /app/data/charts

EXPOSE 8080

CMD ["expense-tracker", "serve", "--host", "0.0.0.0", "--port", "8080"]
