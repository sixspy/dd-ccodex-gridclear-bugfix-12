"""偏差考核：正式入账须先有阻塞锁，且持锁世代号必须与写口对齐。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from auth import AuthHeader, require_dispatcher, require_dispatcher_session
from db import congestion_is_locked, connect, now_iso, write_audit
from lock_core import (
    MUTEX_LOCK_KEY,
    GenerationDenied,
    begin_immediate,
    record_denial,
    validate_generation,
)

router = APIRouter(tags=["imbalance"])


class AssessFormalIn(BaseModel):
    period_id: int
    assessed_mwh: float
    penalty_yuan: float
    lock_key: str = MUTEX_LOCK_KEY
    lock_generation: int | None = None
    generation: int | None = None

    @property
    def submitted_generation(self) -> int | None:
        return self.lock_generation if self.lock_generation is not None else self.generation


class AssessDraftIn(BaseModel):
    period_id: int
    assessed_mwh: float
    penalty_yuan: float


@router.get("/api/imbalance/list")
def list_assessments(authorization: AuthHeader):
    from auth import require_user

    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT ia.*, dp.period_code, md.trade_date
               FROM imbalance_assessments ia
               JOIN delivery_periods dp ON dp.id=ia.period_id
               JOIN market_days md ON md.id=dp.market_day_id
               ORDER BY ia.id DESC"""
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/api/imbalance/draft")
def assess_draft(body: AssessDraftIn, authorization: AuthHeader):
    user = require_dispatcher(authorization)
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO imbalance_assessments(period_id,assessed_mwh,penalty_yuan,
               assessment_kind,created_at,created_by,lock_generation)
               VALUES (?,?,?,?,?,?,?)""",
            (
                body.period_id,
                body.assessed_mwh,
                body.penalty_yuan,
                "draft",
                now_iso(),
                user,
                None,
            ),
        )
        write_audit(conn, user, "考核草案", f"period:{body.period_id}", {})
        conn.commit()
    return {"id": cur.lastrowid, "assessment_kind": "draft"}


@router.post("/api/imbalance/assess_formal")
def assess_formal(body: AssessFormalIn, authorization: AuthHeader):
    user, session_id = require_dispatcher_session(authorization)
    with connect() as conn:
        # 阻塞锁前提与世代闸都必须落在同一 BEGIN IMMEDIATE 事务内，
        # 否则检查与写入之间存在被复用/抢占的窗口。
        begin_immediate(conn)
        try:
            if not congestion_is_locked(conn, body.period_id):
                raise GenerationDenied(
                    "阻塞锁缺失", "阻塞段未锁定，禁止正式偏差考核入账"
                )
            held = validate_generation(
                conn,
                user,
                session_id,
                body.lock_key,
                body.submitted_generation,
                body.period_id,
            )
            generation = int(held["generation"]) if held is not None else None
            cur = conn.execute(
                """INSERT INTO imbalance_assessments(period_id,assessed_mwh,penalty_yuan,
                   assessment_kind,created_at,created_by,lock_generation)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    body.period_id,
                    body.assessed_mwh,
                    body.penalty_yuan,
                    "formal",
                    now_iso(),
                    user,
                    generation,
                ),
            )
            write_audit(
                conn,
                user,
                "正式偏差考核",
                f"period:{body.period_id}",
                {"lock_generation": generation},
            )
            conn.commit()
        except GenerationDenied as denial:
            conn.rollback()
            record_denial(
                conn,
                user,
                denial,
                body.period_id,
                body.lock_key,
                body.submitted_generation,
            )
            raise HTTPException(denial.status_code, denial.detail) from denial
        finally:
            # 正常路径已提交；异常路径已在上面回滚。此处兜底保证连接回到
            # 自动提交态，避免异常分支残留事务影响连接复用。
            if conn.in_transaction:
                conn.rollback()
    return {
        "id": cur.lastrowid,
        "assessment_kind": "formal",
        "lock_generation": generation,
    }
