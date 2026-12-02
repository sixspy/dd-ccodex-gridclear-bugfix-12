"""gridclear-bugfix-12 / 争用：并发双请求抢「超时世代互斥」。

规格要求：
1. 超时锁并发对打，两份独立会话同时 acquire，只许一份成功；
2. 抢到新世代的双请求各自写正式考核，若世代号相同则必须双成（世代复用双成断言）；
3. 旧世代写手与新时代写手对打，旧手不得落正式行。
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
    expire_lock,
    first_period,
    formal_rows,
    lock_congestion,
    login_session,
)


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr("db.DB_PATH", tmp_path / "t.db")
    init_db()
    yield


def _prepare(client):
    a, _ = login_session(client, "dispatcher")
    b, _ = login_session(client, "dispatcher2")
    pid = first_period(client, a)
    lock_congestion(client, a, pid)
    return a, b, pid


def _race(fn, count=2):
    barrier = threading.Barrier(count)
    results: list = [None] * count

    def worker(idx):
        barrier.wait()
        try:
            results[idx] = fn(idx)
        except Exception as exc:  # noqa: BLE001 - 并发失败要原样回报
            results[idx] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(not t.is_alive() for t in threads), "并发争用脚本超时"
    for r in results:
        if isinstance(r, Exception):
            raise r
    return results


def _whoami(client, headers):
    return client.get("/api/me", headers=headers).json()["username"]


def test_concurrent_acquire_after_timeout_single_winner():
    c = TestClient(app)
    a, b, pid = _prepare(c)
    acquire(c, a, period_id=pid)
    expire_lock()

    def contender(idx):
        headers = a if idx == 0 else b
        return acquire(c, headers, period_id=pid), headers

    results = _race(contender)
    codes = sorted(resp.status_code for resp, _ in results)
    assert codes == [200, 409], [r.status_code for r, _ in results]

    ok_pairs = [(resp, h) for resp, h in results if resp.status_code == 200]
    assert len(ok_pairs) == 1
    resp, winner_headers = ok_pairs[0]
    generation = resp.json()["generation"]
    assert generation == 2
    winner_user = _whoami(c, winner_headers)

    def writer(idx):
        return assess(c, winner_headers, pid, lock_key=TIMEOUT_MUTEX, generation=generation)

    writes = _race(writer)
    assert [r.status_code for r in writes] == [200, 200], "同世代双请求应双成"
    rows = formal_rows(pid)
    assert len(rows) == 2
    assert {r["lock_generation"] for r in rows} == {generation}
    assert {r["created_by"] for r in rows} == {winner_user}


def test_stale_generation_racing_new_generation_only_new_lands():
    c = TestClient(app)
    a, b, pid = _prepare(c)
    first = acquire(c, a, period_id=pid)
    old_generation = first.json()["generation"]
    expire_lock()
    taken = acquire(c, b, period_id=pid)
    new_generation = taken.json()["generation"]
    assert new_generation > old_generation

    def writer(idx):
        if idx == 0:
            return assess(c, a, pid, lock_key=TIMEOUT_MUTEX, generation=old_generation)
        return assess(c, b, pid, lock_key=TIMEOUT_MUTEX, generation=new_generation)

    results = _race(writer)
    assert results[0].status_code == 409
    assert results[1].status_code == 200
    rows = formal_rows(pid)
    assert len(rows) == 1
    assert rows[0]["created_by"] == "dispatcher2"
    assert rows[0]["lock_generation"] == new_generation


def test_generation_never_regresses_under_concurrent_acquire():
    c = TestClient(app)
    a, b, pid = _prepare(c)
    acquire(c, a, period_id=pid)
    expire_lock()

    generations: list[int] = []

    def contender(idx):
        headers = a if idx == 0 else b
        resp = acquire(c, headers, period_id=pid)
        if resp.status_code == 200:
            generations.append(resp.json()["generation"])
        return resp

    _race(contender)
    assert generations == [2]
    expire_lock()
    third_headers, _ = login_session(c, "dispatcher3")
    third = acquire(c, third_headers, period_id=pid)
    assert third.status_code == 200
    assert third.json()["generation"] == 3


def test_same_session_reacquire_is_renew_not_generation_bump():
    """同会话重复取锁 = 续持：世代号不得因重复请求被刷新或递增。"""
    c = TestClient(app)
    a, _, pid = _prepare(c)
    first = acquire(c, a, period_id=pid)
    second = acquire(c, a, period_id=pid)
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["generation"] == first.json()["generation"] == 1
    assert second.json()["holder_session"] == first.json()["holder_session"]
