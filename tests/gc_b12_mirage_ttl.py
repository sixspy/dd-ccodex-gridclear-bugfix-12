"""gridclear-bugfix-12 / 乙：影子争用匣与阻塞锁页 —— 旧持有人不得假通。

择定落库甲写法（同事务世代闸），因此本文件守住乙写法最容易被误实现的两处假象：
1. 超时后阻塞锁页仍把旧持有人展示为「有效」——必须显示已超时/已失权；
2. 失败写入口不得以草案、影子行或空 id 伪装成功，正式考核表必须零增。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from db import connect, init_db

from gc12_support import (
    TIMEOUT_MUTEX,
    acquire,
    assess,
    assess_draft,
    audit_rows,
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


def _mutex_row(client, headers, pid):
    resp = client.get("/api/locks", headers=headers)
    assert resp.status_code == 200, resp.text
    for item in resp.json()["items"]:
        if item["lock_key"] == TIMEOUT_MUTEX and item.get("scope_period_id") == pid:
            return item
    return None


def test_blocking_lock_page_never_shows_expired_holder_effective():
    c = TestClient(app)
    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    acquired = acquire(c, a, period_id=pid)
    assert acquired.status_code == 200, acquired.text

    shown = _mutex_row(c, a, pid)
    assert shown is not None
    assert shown["effective"] is True
    assert shown["generation"] == 1

    expire_lock()

    expired = _mutex_row(c, a, pid)
    assert expired is not None
    assert expired["holder"] == "dispatcher"  # 旧主人仍在行上
    assert expired["effective"] is False, "超时后阻塞锁页不得再显示旧持有人有效"
    assert expired["state"] == "expired"

    b, _ = login_session(c, "dispatcher2")
    taken = acquire(c, b, period_id=pid)
    assert taken.status_code == 200

    replaced = _mutex_row(c, b, pid)
    assert replaced is not None
    assert replaced["holder"] == "dispatcher2"
    assert replaced["effective"] is True
    assert replaced["state"] == "held"
    assert replaced["generation"] == 2

    status = c.get("/api/congestion/status", headers=b).json()["items"]
    row = next(r for r in status if r["period_id"] == pid)
    assert row["mutex_effective"] is True
    assert row["mutex_holder"] == "dispatcher2"
    assert row["mutex_generation"] == 2


def test_congestion_page_reports_expired_mutex_before_takeover():
    c = TestClient(app)
    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    acquire(c, a, period_id=pid)
    expire_lock()

    status = c.get("/api/congestion/status", headers=a).json()["items"]
    row = next(r for r in status if r["period_id"] == pid)
    assert row["mutex_effective"] is False
    assert row["mutex_state"] == "expired"
    assert row["mutex_holder"] == "dispatcher"


def test_stale_attempt_does_not_masquerade_as_shadow_success():
    """失败写口不得返回形似成功的 id，也不得在正式考核表留下影子行。"""
    c = TestClient(app)
    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    first = acquire(c, a, period_id=pid)
    generation = first.json()["generation"]
    expire_lock()
    b, _ = login_session(c, "dispatcher2")
    acquire(c, b, period_id=pid)

    denied = assess(c, a, pid, lock_key=TIMEOUT_MUTEX, generation=generation)
    assert denied.status_code == 409, denied.text
    body = denied.json()
    assert "id" not in body, "失败写口不得返回任何形似正式行的 id"
    assert formal_rows(pid) == []

    # 草案属于影子路径，允许存在，但绝不能落成正式行或伪装成升正结果。
    draft = assess_draft(c, a, pid)
    assert draft.status_code in (200, 409)
    kinds = {
        r["assessment_kind"]
        for r in c.get("/api/imbalance/list", headers=a).json()["items"]
        if r["period_id"] == pid
    }
    assert "formal" not in kinds
    assert not [r for r in formal_rows(pid)]


def test_mirage_promote_has_no_formal_imbalance_route():
    """乙写法的「升正」入口不得成为绕过世代闸的第二写口。"""
    c = TestClient(app)
    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    acquire(c, a, period_id=pid)
    expire_lock()

    # 结算升正只处理 settlement_entries，不得把偏差影子草案抬成正式行。
    resp = c.post("/api/settlements/promote", headers=a, json={"period_id": pid})
    assert resp.status_code in (404, 409)
    assert formal_rows(pid) == []


def test_rejected_generation_leaves_audited_contention_without_formal_row():
    c = TestClient(app)
    a, _ = login_session(c, "dispatcher")
    pid = first_period(c, a)
    lock_congestion(c, a, pid)
    first = acquire(c, a, period_id=pid)
    generation = first.json()["generation"]
    expire_lock()
    b, _ = login_session(c, "dispatcher2")
    acquire(c, b, period_id=pid)

    assess(c, a, pid, lock_key=TIMEOUT_MUTEX, generation=generation)

    rejected = [r for r in audit_rows() if "拒绝" in r["action"] or "作废" in r["action"]]
    assert rejected, "争用拒绝必须留痕，不能静默丢弃"
    assert all(r["target"] == f"period:{pid}" for r in rejected)
    assert formal_rows(pid) == []
    with connect() as conn:
        shadow = conn.execute(
            "SELECT COUNT(*) c FROM imbalance_assessments WHERE assessment_kind IN ('shadow','promoted')"
        ).fetchone()["c"]
    assert shadow == 0
