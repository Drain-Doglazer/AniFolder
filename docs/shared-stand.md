# Общий стенд AniFolder

Публичный адрес стенда (поднят с dev-машины через туннель):

**https://7e9bedd7353bbe.app.lhr.life** — SPA, API (`/api/v1/*`), Swagger (`/docs`).
Демо-аккаунт: `demo_user` / `demo12345`. Каталог — 4000 реальных тайтлов AniList.

## Как это устроено

- Стенд — полный compose-стек из `docs/compose-stand-2026-12-02.md`
  (postgres + redis + migrate + backend + ml + nginx), вход nginx на :8080.
- Наружу опубликован через SSH-туннель localhost.run (Cloudflare quick tunnel
  не подошёл: соединение с edge нестабильно из нашей сети — QUIC и http2
  рвутся; localhost.run работает, но free-tier добавляет задержку ~1 с
  на запрос).
- `JWT_SECRET` — настоящий, лежит в корневом `.env` (в git не попадает,
  права 600). Сгенерирован `openssl rand -hex 32`.
- Контейнеры с `restart: unless-stopped` — переживают перезагрузку docker;
  туннель — нет (см. ниже).

## Перезапуск туннеля (после перезагрузки машины)

```bash
# 1. стенд (тома с данными переживают перезагрузку)
docker compose -f docker-compose.dev.yml -f docker-compose.ml.yml \
    -f docker-compose.stand.yml up -d
# 2. туннель — URL будет НОВЫЙ, смотреть в выводе
ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 \
    -R 80:localhost:8080 nokey@localhost.run
```

## Ограничения текущей схемы

- URL эфемерный: меняется при каждом перезапуске туннеля — рассылать
  команде заново.
- Машина должна быть включена; free-tier localhost.run режет скорость.
- Регистрация открыта: любой, у кого есть URL, может завести аккаунт.
  Для демо-стенда приемлемо, данных кроме публичного каталога нет.

## Варианты постоянного стенда (на выбор тимлиду)

1. **VPS** (~150–500 ₽/мес): тот же compose-стек, постоянный IP/домен,
   настоящий TLS через Caddy/certbot. Самый надёжный вариант.
2. **Cloudflare named tunnel** (бесплатно): постоянный hostname на своём
   домене, стабильнее quick tunnel; нужен аккаунт Cloudflare и домен.
3. **localhost.run с custom domain** (платно): постоянный домен поверх
   текущей схемы.
