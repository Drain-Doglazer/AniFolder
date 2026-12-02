# Backend API: образ сервиса (без тестов и dev-зависимостей).
# Слои выстроены под кэширование: зависимости меняются реже кода.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /service

# Зависимости отдельным слоем: bcrypt/asyncpg/uvloop ставятся из wheels,
# системные пакеты не нужны
COPY requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements-prod.txt

# Код, миграции и конфигурация alembic (upgrade head выполняется отдельно,
# приложение при старте миграции не гоняет)
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

RUN useradd --create-home app
USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

# Настройки — через переменные окружения (DATABASE_URL, JWT_SECRET, REDIS_URL, CORS_ORIGINS)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
