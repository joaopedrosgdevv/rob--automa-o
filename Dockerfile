# Imagem oficial do Playwright ja contem Python + todos os browsers e
# dependencias de sistema necessarias (evita ter que instalar libs do
# Chromium manualmente na imagem base).
FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BROWSER_HEADLESS=true

COPY pyproject.toml ./
COPY app ./app

RUN pip install --no-cache-dir -e . \
    && playwright install --with-deps chromium

COPY scripts ./scripts
COPY .env.example ./.env.example

RUN mkdir -p evidence logs

EXPOSE 8000

CMD ["uvicorn", "app.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
