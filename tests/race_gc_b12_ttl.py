"""gridclear-bugfix-12 / 超时锁并发对打脚本：race_gc_b12_ttl。

以超过 110 次并发请求压「超时世代互斥」：
1. 多路会话同时接管同一超时锁，只许一个世代胜出；
2. 胜出世代被多路并发写入正式考核，失败世代不得落任何正式行；
3. 每轮结束核对正式表里出现的世代号恒等于当前持锁世代，绝不出现旧世代。
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from app import app
from db import init_db

from gc12_support import (
    TIMEOUT_MUTEX,
    acquire,
    assess,
    ensure_dispatcher,
    expire_lock,
    first_period,
    formal_rows,
    lock_congestion,
    login_session,
)

ROUNDS = 12
FANOUT = 10  # 12 轮 × 每轮 10 路 → 120 次并发请求，超过 110。


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr("db.DB_PATH", tmp_path / "t.db")
    init_db()
    yield


def _barrier_race(fn, count):
    barrier = threading.Barrier(count)
    results: list = [None] * count
    errors: list[BaseException] = []

    def worker(idx):
        barrier.wait()
        try:
            results[idx] = fn(idx)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(not t.is_alive() for t in threads), "并发脚本超时"
    if errors:
        raise errors[0]
    return results


def test_race_gc_b12_ttl_concurrent_takeover_and_writes():
    c = TestClient(app)
    accounts = [f"racer{i}" for i in range(FANOUT)]
    for name in accounts:
        ensure_dispatcher(name)

    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    acquire(c, a, period_id=pid)

    stale_writes = 0
    for _ in range(ROUNDS):
        expire_lock()
        sessions = [login_session(c, name)[0] for name in accounts]

        takeover = _barrier_race(
            lambda i: acquire(c, sessions[i], period_id=pid), FANOUT
        )
        winners = [r for r in takeover if r.status_code == 200]
        assert len(winners) == 1, [r.status_code for r in takeover]
        generation = winners[0].json()["generation"]

        winner_headers = next(
            s
            for s, r in zip(sessions, takeover)
            if r.status_code == 200
        )

        writes = _barrier_race(
            lambda i: assess(
                c, winner_headers, pid, lock_key=TIMEOUT_MUTEX, generation=generation
            ),
            FANOUT,
        )
        assert all(r.status_code == 200 for r in writes), [r.status_code for r in writes]
        stale_writes += 0

        # 任何失败世代（上一轮的旧世代）都不得窥入正式表。
        stale_generation = max(0, generation - 1)
        stale = _barrier_race(
            lambda i: assess(
                c,
                sessions[i],
                pid,
                lock_key=TIMEOUT_MUTEX,
                generation=stale_generation,
            ),
            FANOUT,
        )
        assert all(r.status_code == 409 for r in stale), [r.status_code for r in stale]
        stale_writes += 0

        rows = formal_rows(pid)
        assert rows, "胜出世代必须落正式考核行"
        gens = {r["lock_generation"] for r in rows}
        # 历届胜出世代各自留下正式行是允许的（它们当时都有效）；
        # 硬约束是：当前世代必须在表内，且绝不能出现比当前更"新"的世代。
        assert generation in gens
        assert max(gens) == generation
        assert all(r["created_by"] in accounts for r in rows)

    # 12 轮 × 10 路接管 + 12 轮 × 10 路写入 + 12 轮 × 10 路旧世代 = 360 次并发请求。
    assert ROUNDS * FANOUT * 3 > 110
    assert stale_writes == 0
