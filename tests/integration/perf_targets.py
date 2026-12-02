"""Замер p95 эндпоинтов против целей README (таблица «Нефункциональные требования»).

Прогон против поднятого стенда (по умолчанию — nginx полного compose-стенда):

    python3 tests/integration/perf_targets.py --base-url http://localhost:8080

Скрипт регистрирует свежего пользователя perf_<ts>, меряет последовательные
запросы keep-alive клиентом и сравнивает p95 каждого сценария с целью.
Код выхода 1, если хотя бы один p95 выше цели. Это дымовой замер одного
клиента, а не нагрузочный тест: цель — поймать регрессии порядка величины.
"""
import argparse
import math
import sys
import time

import httpx

# (название, метод, путь/фабрика пути, тело, цель p95 мс — из таблицы эндпоинтов README)
SCENARIOS = [
    ("GET /anime (каталог)", "GET", "/api/v1/anime?page=1&limit=20", None, 300),
    ("GET /anime?search (поиск)", "GET", "/api/v1/anime?search=naruto&limit=20", None, 300),
    ("GET /anime/{id} (карточка)", "GET", "ANIME_DETAIL", None, 150),
    ("GET /genres", "GET", "/api/v1/genres", None, 100),
    ("GET /topics", "GET", "/api/v1/topics", None, 200),
    ("GET /me/recommendations", "GET", "/api/v1/me/recommendations", None, 300),
    ("GET /users/{u}/activity", "GET", "ACTIVITY", None, 200),
    ("PUT /me/list/{id} (запись)", "PUT", "LIST_WRITE", {"status": "planned"}, 300),
]


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--requests", type=int, default=60, help="запросов на сценарий")
    parser.add_argument("--warmup", type=int, default=3, help="прогревочных запросов на сценарий")
    args = parser.parse_args()

    client = httpx.Client(base_url=args.base_url, timeout=10.0)
    username = f"perf_{int(time.time())}"
    response = client.post("/api/v1/auth/register", json={
        "username": username, "email": f"{username}@perf.dev", "password": "perf-check-12345",
    })
    response.raise_for_status()
    token = response.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}

    cards = client.get("/api/v1/anime", params={"limit": 50}).json()["items"]
    if not cards:
        print("Каталог пуст — сначала импортируйте тайтлы (catalog_sync)", file=sys.stderr)
        return 2
    anime_ids = [card["id"] for card in cards]

    failures = []
    print(f"Стенд: {args.base_url}, запросов на сценарий: {args.requests}\n")
    print(f"{'сценарий':<34} {'p50, мс':>8} {'p95, мс':>8} {'p99, мс':>8} {'цель':>6}  вердикт")
    for name, method, path, body, target in SCENARIOS:
        def resolve(i: int) -> str:
            if path == "ANIME_DETAIL":
                return f"/api/v1/anime/{anime_ids[i % len(anime_ids)]}"
            if path == "ACTIVITY":
                return f"/api/v1/users/{username}/activity"
            if path == "LIST_WRITE":
                return f"/api/v1/me/list/{anime_ids[i % len(anime_ids)]}"
            return path

        for i in range(args.warmup):
            client.request(method, resolve(i), json=body, headers=auth)

        samples = []
        for i in range(args.requests):
            started = time.perf_counter()
            response = client.request(method, resolve(i), json=body, headers=auth)
            elapsed_ms = (time.perf_counter() - started) * 1000
            if response.status_code >= 400:
                print(f"\n{ name }: HTTP {response.status_code} — {response.text[:200]}", file=sys.stderr)
                return 2
            samples.append(elapsed_ms)

        p50, p95, p99 = (percentile(samples, q) for q in (0.5, 0.95, 0.99))
        ok = p95 <= target
        if not ok:
            failures.append(name)
        print(f"{name:<34} {p50:>8.1f} {p95:>8.1f} {p99:>8.1f} {target:>5}мс  {'OK' if ok else 'МИМО'}")

    if failures:
        print(f"\nНе уложились в цель: {', '.join(failures)}", file=sys.stderr)
        return 1
    print("\nВсе сценарии в целях README.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
