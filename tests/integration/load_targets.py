"""Нагрузочный дым против цели README «50 RPS без деградации, запас до 150 RPS».

    python3 tests/integration/load_targets.py --base-url http://localhost:8080 --rate 50 --duration 60

Открытая модель нагрузки: запросы стартуют с фиксированной частотой (--rate),
не дожидаясь ответов предыдущих, — так RPS не проседает вместе с сервисом.
Смесь сценариев близка к читающему профилю сайта; авторизованные сценарии
ходят под пулом свежезарегистрированных пользователей.

«Без деградации» трактуем как: достигнутый RPS не ниже заданного, ноль
ошибок и p95 каждого сценария в цели из таблицы эндпоинтов README.
Код выхода 1 при любом нарушении.
"""
import argparse
import asyncio
import itertools
import math
import random
import sys
import time

import httpx

# (название, вес, метод, путь/фабрика, тело, цель p95 мс)
SCENARIOS = [
    ("GET /anime (каталог)", 25, "GET", "/api/v1/anime?page=1&limit=20", None, 300),
    ("GET /anime?search (поиск)", 15, "GET", "SEARCH", None, 300),
    ("GET /anime/{id} (карточка)", 20, "GET", "ANIME_DETAIL", None, 150),
    ("GET /genres", 10, "GET", "/api/v1/genres", None, 100),
    ("GET /topics", 10, "GET", "/api/v1/topics", None, 200),
    ("GET /me/recommendations", 10, "GET", "/api/v1/me/recommendations", None, 300),
    ("GET /users/{u}/activity", 5, "GET", "ACTIVITY", None, 200),
    ("PUT /me/list/{id} (запись)", 5, "PUT", "LIST_WRITE", {"status": "planned"}, 300),
]
SEARCH_TERMS = ["naruto", "one piece", "bebop", "monster", "tennis", "initial"]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--rate", type=float, default=50, help="запросов в секунду")
    parser.add_argument("--duration", type=float, default=60, help="длительность, секунд")
    parser.add_argument("--users", type=int, default=3, help="размер пула пользователей")
    args = parser.parse_args()

    limits = httpx.Limits(max_connections=256, max_keepalive_connections=64)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=15.0, limits=limits) as client:
        stamp = int(time.time())
        tokens = []
        for i in range(args.users):
            username = f"load_{stamp}_{i}"
            # register ограничен rate limit'ом (3/мин на IP) — при 429 ждём Retry-After
            for _ in range(4):
                response = await client.post("/api/v1/auth/register", json={
                    "username": username, "email": f"{username}@load.dev", "password": "load-check-12345",
                })
                if response.status_code != 429:
                    break
                await asyncio.sleep(float(response.headers.get("retry-after", 60)) + 1)
            response.raise_for_status()
            tokens.append((username, response.json()["access_token"]))

        cards = (await client.get("/api/v1/anime", params={"limit": 50})).json()["items"]
        if not cards:
            print("Каталог пуст — сначала импортируйте тайтлы", file=sys.stderr)
            return 2
        anime_ids = [card["id"] for card in cards]

        weights = [s[1] for s in SCENARIOS]
        # Колода с точными пропорциями весов: каждый сценарий гарантированно
        # получает свою долю запросов, порядок случайный.
        deck = [s for s, w in zip(SCENARIOS, weights) for _ in range(w)]
        random.shuffle(deck)
        deck_cycle = itertools.cycle(deck)
        counters = itertools.count()
        results: dict[str, list] = {s[0]: [] for s in SCENARIOS}
        errors: list[str] = []

        def resolve(path: str, username: str) -> str:
            if path == "SEARCH":
                return f"/api/v1/anime?search={random.choice(SEARCH_TERMS)}&limit=20"
            if path == "ANIME_DETAIL":
                return f"/api/v1/anime/{random.choice(anime_ids)}"
            if path == "ACTIVITY":
                return f"/api/v1/users/{username}/activity"
            if path == "LIST_WRITE":
                return f"/api/v1/me/list/{anime_ids[next(counters) % len(anime_ids)]}"
            return path

        async def one(scenario) -> None:
            name, _, method, path, body, _ = scenario
            username, token = random.choice(tokens)
            started = time.perf_counter()
            try:
                response = await client.request(
                    method, resolve(path, username), json=body,
                    headers={"Authorization": f"Bearer {token}"},
                )
                elapsed = (time.perf_counter() - started) * 1000
                if response.status_code >= 400:
                    errors.append(f"{name}: HTTP {response.status_code}")
                else:
                    results[name].append(elapsed)
            except httpx.HTTPError as exc:
                errors.append(f"{name}: {type(exc).__name__}")

        total = int(args.rate * args.duration)
        started = time.perf_counter()
        tasks = []
        for i in range(total):
            delay = started + i / args.rate - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            tasks.append(asyncio.create_task(one(next(deck_cycle))))
        await asyncio.gather(*tasks)
        wall = time.perf_counter() - started

    achieved = total / wall
    print(f"Стенд: {args.base_url}, цель {args.rate:g} RPS × {args.duration:g} с, "
          f"выпущено {total} запросов за {wall:.1f} с (фактически {achieved:.1f} RPS)\n")
    print(f"{'сценарий':<34} {'n':>6} {'p50, мс':>8} {'p95, мс':>8} {'p99, мс':>8} {'цель':>6}  вердикт")
    failures = []
    for name, _, _, _, _, target in SCENARIOS:
        samples = results[name]
        if not samples:
            failures.append(f"{name}: нет успешных запросов")
            continue
        p50, p95, p99 = (percentile(samples, q) for q in (0.5, 0.95, 0.99))
        ok = p95 <= target
        if not ok:
            failures.append(f"{name}: p95 {p95:.0f} мс > {target} мс")
        print(f"{name:<34} {len(samples):>6} {p50:>8.1f} {p95:>8.1f} {p99:>8.1f} {target:>5}мс  {'OK' if ok else 'МИМО'}")

    print(f"\nОшибки: {len(errors)} из {total}")
    for line in errors[:5]:
        print(f"  {line}")
    if achieved < args.rate * 0.98:
        failures.append(f"достигнуто {achieved:.1f} RPS из {args.rate:g} — генератор не успевает")
    if errors:
        failures.append(f"{len(errors)} ошибок")
    if failures:
        print("\nДеградация: " + "; ".join(failures), file=sys.stderr)
        return 1
    print("Деградации нет: RPS выдержан, ошибок нет, все p95 в целях README.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
