# Полный compose-стенд и замеры p95 — 2026-12-02

Пункт 5 чек-листа из [заданий 2026-11-29](tasks-timmeitam-2026-11-29.md):
полный стенд (postgres + redis + backend + ml + nginx) и проверка
нефункциональных требований README на нём.

## Состав стенда

Запуск из корня репозитория:

```bash
docker compose -f docker-compose.dev.yml -f docker-compose.ml.yml \
    -f docker-compose.stand.yml up -d --build
```

| Сервис | Образ/сборка | Назначение |
|---|---|---|
| postgres | postgres:16-alpine (dev-файл) | БД; на хосте порт **5433** (5432 занят системным PG) |
| redis | redis:7-alpine (dev-файл) | кэш каталога/рекомендаций |
| migrate | `./backend` (one-shot) | `alembic upgrade head` до старта backend |
| backend | `./backend` | API, наружу не публикуется |
| ml | `./ml` target serving (ml-файл) | внутренний API рекомендаций |
| web | `./nginx` (multi-stage: node build → nginx) | SPA + прокси `/api`, вход на **:8080** |

Точка входа одна — http://localhost:8080 (SPA, `/api/v1/*`, `/docs`).
Фронт и API на одном origin, CORS не участвует. `ml-training` — по профилю
`training`, как и было.

Данные: импорт реального каталога AniList внутри контейнера
(`docker exec anifolder-backend-1 python -m app.workers.catalog_sync --full
--max-pages 80`) — 4000 тайтлов, ~3 мин с учётом лимита AniList 30 зап/мин.

## Проверка стенда

- все контейнеры `healthy`; backend готов за ~2 с после старта;
- через nginx: `/` → SPA (200), `/anime/1` → SPA-fallback (200),
  `/api/v1/genres` (200), `/docs` (200); каталог отдаёт 4000 тайтлов;
- миграции применяются one-shot сервисом `migrate` до старта backend
  (backend-контейнер миграции не гоняет — как задумано в Dockerfile);
- в логах backend/ml — ноль ошибок.

## Замеры p95 (цели README)

Скрипт `tests/integration/perf_targets.py`, прогон против nginx стенда,
60 запросов на сценарий, один клиент с keep-alive. Это дымовой замер
(ловит регрессии порядка величины), не нагрузочный тест на 50 RPS.

| Сценарий | p50, мс | p95, мс | p99, мс | Цель p95 | Вердикт |
|---|---|---|---|---|---|
| GET /anime (каталог) | 6.0 | 9.8 | 12.5 | 300 мс | OK |
| GET /anime?search (поиск) | 4.4 | 6.1 | 8.9 | 300 мс | OK |
| GET /anime/{id} (карточка) | 8.5 | 11.6 | 17.8 | 150 мс | OK |
| GET /genres | 5.2 | 8.4 | 9.9 | 100 мс | OK |
| GET /topics | 8.5 | 15.4 | 19.7 | 200 мс | OK |
| GET /me/recommendations | 8.4 | 14.3 | 22.0 | 300 мс | OK |
| GET /users/{u}/activity | 7.1 | 9.5 | 19.4 | 200 мс | OK |
| PUT /me/list/{id} (запись) | 16.1 | 23.2 | 31.3 | 300 мс | OK |

Все сценарии в целях с запасом 10–40×. Худший p95 (запись, 23 мс) —
в 13 раз ниже цели; p99 везде ≤ 32 мс при норме 500 мс.

## Интеграционный прогон recommendations_flow.py

Режим self-contained (скрипт сам поднимает backend и ml на loopback).
Так как ml требует Python ≥ 3.12 со стеком training, а на dev-машине 3.10,
прогон выполнен в образе `anifolder-integration-runner` (ml-training +
requirements backend поверх) против PostgreSQL стенда, БД
`anifolder_ml_integration` (пустая, пересоздаётся на каждый прогон):

```
services: local; flow: register -> train -> PostgreSQL ->
authenticated recommendations -> current-list filtering
site_users: 1002, written_rows: 50100
routes: als=1001, all_time=1
atomic_rollback / concurrent_training_lock / serving_pool_reconnect: true
```

Все проверки скрипта зелёные, включая совпадение внутренней выдачи ml
и публичной `/me/recommendations`.

## Найденные нюансы (не блокеры)

- В пакете Ubuntu `docker.io` нет compose-плагина — ставится пользовательским
  плагином в `~/.docker/cli-plugins/` без sudo.
- Порт 5432 на dev-машинах часто занят системным PostgreSQL — стенд публикует
  свой PG на 5433 (`!override` в stand-файле; dev-файл не менялся).
- Backend-планировщик на совсем пустой БД (до миграций) пишет ошибки
  `refresh_anime_stats()/ensure_partitions() does not exist` — в стенде
  не проявляется (migrate идёт до backend), заметно только при ручном
  запуске backend против пустой БД.

## Что осталось за кадром

- Нагрузочный тест 50 RPS (README «пиковая нагрузка») — отдельная задача,
  этот замер однопоточный.
- CI для стенда (подъём compose на PR) — кандидат в развитие CI из PR #25.
- JWT_SECRET стенда — в compose-файле dev-значение, на общем стенде задать свой.
