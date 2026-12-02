"""gridclear-bugfix-12 测试支撑：锁夹具、登录会话与世代探针。

本模块不承载断言，只做三件事：
1. 在临时 SQLite 上准备调度席账号；
2. 以真实 API 路径争用「超时世代互斥」并制造超时；
3. 直接读库核对正式考核行是否真的零增。
"""
from __future__ import annotations

import time
from typing import Any

import db as dbmod

# 规格键名：超时世代互斥。必须与后端常量字面一致。
TIMEOUT_MUTEX = "超时世代互斥"


def ensure_dispatcher(username: str, password: str = "grid123") -> None:
    """竞态测试需要两个彼此独立的持锁人，直接补齐调度席账号。"""
    with dbmod.connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO users(username,password_sha,role,display_name)
               VALUES (?,?,?,?)""",
            (username, dbmod.sha_password(password), "dispatcher", username),
        )
        conn.commit()


def login(client, username: str = "dispatcher", password: str = "grid123") -> dict[str, str]:
    ensure_dispatcher(username, password)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def login_session(
    client, username: str = "dispatcher", password: str = "grid123"
) -> tuple[dict[str, str], str]:
    """返回 (鉴权头, 登录会话号)。旧令牌与旧会话必须能区分开。"""
    ensure_dispatcher(username, password)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return {"Authorization": "Bearer " + data["token"]}, str(data.get("session_id") or "")


def first_period(client, headers: dict[str, str]) -> int:
    items = client.get("/api/market/periods", headers=headers).json()["items"]
    assert items, "种子交割时段缺失"
    return int(items[0]["id"])


def lock_congestion(client, headers: dict[str, str], pid: int) -> None:
    """正式偏差考核的既有前提：阻塞段已锁定。"""
    resp = client.post(
        f"/api/congestion/{pid}/lock", headers=headers, json={"remark": "夹具锁定"}
    )
    assert resp.status_code in (200, 409), resp.text


def acquire(
    client,
    headers: dict[str, str],
    lock_key: str = TIMEOUT_MUTEX,
    ttl_seconds: int = 300,
    period_id: int | None = None,
):
    body: dict[str, Any] = {"lock_key": lock_key, "ttl_seconds": ttl_seconds}
    if period_id is not None:
        body["period_id"] = period_id
    return client.post("/api/locks/acquire", headers=headers, json=body)


def renew(
    client,
    headers: dict[str, str],
    lock_key: str = TIMEOUT_MUTEX,
    ttl_seconds: int = 300,
):
    return client.post(
        "/api/locks/renew",
        headers=headers,
        json={"lock_key": lock_key, "ttl_seconds": ttl_seconds},
    )


def release(
    client,
    headers: dict[str, str],
    lock_key: str = TIMEOUT_MUTEX,
):
    return client.post("/api/locks/release", headers=headers, json={"lock_key": lock_key})


def expire_lock(lock_key: str = TIMEOUT_MUTEX, seconds_ago: float = 5.0) -> None:
    """把租约到期时间推到过去，模拟 TTL 到点而旧持有人尚未释放。"""
    with dbmod.connect() as conn:
        conn.execute(
            "UPDATE row_locks SET expires_at_epoch=? WHERE lock_key=?",
            (time.time() - seconds_ago, lock_key),
        )
        conn.commit()


def lock_row(lock_key: str = TIMEOUT_MUTEX) -> dict[str, Any] | None:
    with dbmod.connect() as conn:
        row = conn.execute(
            "SELECT * FROM row_locks WHERE lock_key=?", (lock_key,)
        ).fetchone()
    return dict(row) if row else None


def delete_lock(lock_key: str = TIMEOUT_MUTEX) -> None:
    with dbmod.connect() as conn:
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (lock_key,))
        conn.commit()


def formal_rows(period_id: int) -> list[dict[str, Any]]:
    with dbmod.connect() as conn:
        rows = conn.execute(
            """SELECT * FROM imbalance_assessments
               WHERE period_id=? AND assessment_kind='formal' ORDER BY id""",
            (period_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def assess(
    client,
    headers: dict[str, str],
    period_id: int,
    lock_key: str | None = None,
    generation: int | None = None,
    assessed_mwh: float = 7.5,
    penalty_yuan: float = 1500.0,
):
    body: dict[str, Any] = {
        "period_id": period_id,
        "assessed_mwh": assessed_mwh,
        "penalty_yuan": penalty_yuan,
    }
    if lock_key is not None:
        body["lock_key"] = lock_key
    if generation is not None:
        body["lock_generation"] = generation
    return client.post("/api/imbalance/assess_formal", headers=headers, json=body)


def audit_rows(action: str | None = None) -> list[dict[str, Any]]:
    with dbmod.connect() as conn:
        if action:
            rows = conn.execute(
                "SELECT * FROM audit_logs WHERE action=? ORDER BY id", (action,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def audit_actions() -> list[str]:
    return [r["action"] for r in audit_rows()]


def assess_draft(
    client,
    headers: dict[str, str],
    period_id: int,
    assessed_mwh: float = 4.0,
    penalty_yuan: float = 800.0,
):
    return client.post(
        "/api/imbalance/draft",
        headers=headers,
        json={
            "period_id": period_id,
            "assessed_mwh": assessed_mwh,
            "penalty_yuan": penalty_yuan,
        },
    )

