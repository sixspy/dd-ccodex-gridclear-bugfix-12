"""gridclear-bugfix-12 / 甲：超时世代互斥 —— 旧持有人不得写正式考核。

夹具「锁超时后旧持有人仍写考核」：
1. 调度甲持锁，租约到点；
2. 调度乙接管同一把锁，拿到新世代；
3. 甲拿旧世代写正式考核必须被拒，正式考核表零增；
4. 乙拿新世代写正式考核成功，且落库世代与持锁世代逐字对齐。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from db import init_db

from gc12_support import (
    TIMEOUT_MUTEX,
    acquire,
    assess,
    audit_actions,
    expire_lock,
    first_period,
    formal_rows,
    lock_congestion,
    lock_row,
    login_session,
    release,
    renew,
)


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr("db.DB_PATH", tmp_path / "t.db")
    init_db()
    yield


def _hold(client, user="dispatcher"):
    headers, session_id = login_session(client, user)
    pid = first_period(client, headers)
    lock_congestion(client, headers, pid)
    return headers, session_id, pid


def test_old_holder_formal_assessment_rejected_after_ttl():
    c = TestClient(app)
    a, _, pid = _hold(c, "dispatcher")

    first = acquire(c, a, period_id=pid)
    assert first.status_code == 200, first.text
    old_generation = first.json()["generation"]
    assert old_generation >= 1

    expire_lock()

    b, _, _ = _hold(c, "dispatcher2")
    taken = acquire(c, b, period_id=pid)
    assert taken.status_code == 200, taken.text
    new_generation = taken.json()["generation"]
    assert new_generation > old_generation

    stale = assess(c, a, pid, lock_key=TIMEOUT_MUTEX, generation=old_generation)
    assert stale.status_code == 409, stale.text
    assert formal_rows(pid) == [], "旧持有人不得在正式考核表留下任何新行"
    assert any("世代" in a or "超时" in a for a in audit_actions()), audit_actions()

    fresh = assess(c, b, pid, lock_key=TIMEOUT_MUTEX, generation=new_generation)
    assert fresh.status_code == 200, fresh.text
    rows = formal_rows(pid)
    assert len(rows) == 1
    assert rows[0]["created_by"] == "dispatcher2"
    assert rows[0]["lock_generation"] == new_generation
    assert rows[0]["lock_generation"] == lock_row()["generation"]


def test_expired_holder_cannot_write_before_any_takeover():
    c = TestClient(app)
    a, _, pid = _hold(c, "dispatcher")
    held = acquire(c, a, period_id=pid)
    generation = held.json()["generation"]

    expire_lock()

    # 无接管也不能复用超时窗口：租约一过写权当场作废。
    stale = assess(c, a, pid, lock_key=TIMEOUT_MUTEX, generation=generation)
    assert stale.status_code == 409, stale.text
    assert formal_rows(pid) == []
    assert any("超时" in action for action in audit_actions()), audit_actions()


def test_missing_generation_is_rejected_while_lock_row_exists():
    c = TestClient(app)
    a, _, pid = _hold(c, "dispatcher")
    acquire(c, a, period_id=pid)
    expire_lock()
    acquire(c, login_session(c, "dispatcher2")[0], period_id=pid)

    # 旧持有人连世代号都不带，也不得走回正式考核写口。
    blind = assess(c, a, pid, lock_key=TIMEOUT_MUTEX)
    assert blind.status_code == 409, blind.text
    assert formal_rows(pid) == []

    # 旁证：没有争用锁的历史路径仍遵守阻塞锁前提（旧行为不回退）。
    b2, _ = login_session(c, "dispatcher3")
    pid2 = first_period(c, b2)
    lock_congestion(c, b2, pid2)
    untouched = assess(c, b2, pid2, lock_key="未启用的互斥键")
    assert untouched.status_code == 200, untouched.text
    assert len(formal_rows(pid2)) == 1


def test_ttl_takeover_voids_old_renew_release_rights():
    c = TestClient(app)
    a, _, pid = _hold(c, "dispatcher")
    acquire(c, a, period_id=pid)
    expire_lock()
    b, _, _ = _hold(c, "dispatcher2")
    taken = acquire(c, b, period_id=pid)
    assert taken.status_code == 200

    assert renew(c, a).status_code == 409
    assert release(c, a).status_code == 403
    row = lock_row()
    assert row is not None and row["holder"] == "dispatcher2"


def test_old_login_session_cannot_reuse_generation_after_relogin():
    c = TestClient(app)
    a_old, old_sid, pid = _hold(c, "dispatcher")
    first = acquire(c, a_old, period_id=pid)
    old_generation = first.json()["generation"]
    expire_lock()

    a_new, new_sid = login_session(c, "dispatcher")
    assert new_sid != old_sid, "重新登录必须换会话号"
    taken = acquire(c, a_new, period_id=pid)
    assert taken.status_code == 200
    new_generation = taken.json()["generation"]
    assert new_generation > old_generation

    # 旧会话即使拿到新世代号也因会话与持锁会话不符而不得写入。
    assert (
        assess(c, a_old, pid, lock_key=TIMEOUT_MUTEX, generation=new_generation).status_code
        == 409
    )
    assert formal_rows(pid) == []
    assert any(action == "世代失配拒绝" for action in audit_actions()), audit_actions()

    ok = assess(c, a_new, pid, lock_key=TIMEOUT_MUTEX, generation=new_generation)
    assert ok.status_code == 200, ok.text
    assert len(formal_rows(pid)) == 1
