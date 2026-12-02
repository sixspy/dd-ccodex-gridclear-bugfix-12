"""行级争用锁与变更留痕（出清台编辑互斥 + 超时世代互斥）。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from auth import AuthHeader, require_dispatcher_session, require_user
from db import connect
from lock_core import (
    MUTEX_LOCK_KEY,
    acquire_lock,
    describe_lock,
    release_lock,
    renew_lock,
)

router = APIRouter(tags=["locks"])


class LockIn(BaseModel):
    lock_key: str
    ttl_seconds: int = 300
    period_id: int | None = None


class RenewIn(BaseModel):
    lock_key: str
    ttl_seconds: int = 300


@router.get("/api/locks")
def list_locks(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT * FROM row_locks
               ORDER BY COALESCE(scope_period_id, 0), acquired_at DESC"""
        ).fetchall()
    return {"items": [describe_lock(r) for r in rows]}


@router.post("/api/locks/acquire")
def acquire(body: LockIn, authorization: AuthHeader):
    user, session_id = require_dispatcher_session(authorization)
    with connect() as conn:
        return acquire_lock(
            conn,
            user,
            session_id,
            body.lock_key,
            body.ttl_seconds,
            body.period_id,
        )


@router.post("/api/locks/renew")
def renew(body: RenewIn, authorization: AuthHeader):
    user, session_id = require_dispatcher_session(authorization)
    with connect() as conn:
        return renew_lock(conn, user, session_id, body.lock_key, body.ttl_seconds)


@router.post("/api/locks/release")
def release(body: LockIn, authorization: AuthHeader):
    user, session_id = require_dispatcher_session(authorization)
    with connect() as conn:
        return release_lock(conn, user, session_id, body.lock_key)


@router.get("/api/locks/mutex")
def mutex_status(authorization: AuthHeader, period_id: int | None = None):
    """阻塞锁页读取口：按交割时段展示超时世代互斥的真实有效性。"""
    require_user(authorization)
    with connect() as conn:
        if period_id is None:
            rows = conn.execute(
                "SELECT * FROM row_locks WHERE lock_key=? ORDER BY scope_period_id",
                (MUTEX_LOCK_KEY,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM row_locks WHERE lock_key=? AND scope_period_id=?",
                (MUTEX_LOCK_KEY, period_id),
            ).fetchall()
    return {"items": [describe_lock(r) for r in rows]}
