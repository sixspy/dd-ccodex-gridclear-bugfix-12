"""超时世代互斥：持锁世代号与正式考核写口必须对齐。

设计要点（落库甲写法）：
- 每次成功抢锁/接管超时锁都会分配单调递增的 generation；
- 租约到点后旧世代当场失效，旧会话即使拿着最新世代号也无法写正式考核；
- 正式考核的世代校验与 INSERT 处于同一 BEGIN IMMEDIATE 事务中，
  世代失配则整笔回滚，正式考核表零增；
- 「锁超时后旧持有人仍写考核」与「阻塞锁页旧持有人假通」分别由
  `denial_reason` 与 `describe_lock` 两条独立路径回答，不做单点兜底。
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime

from fastapi import HTTPException

from db import now_iso, write_audit

# 规格键名：超时世代互斥。
MUTEX_LOCK_KEY = "超时世代互斥"

STATE_HELD = "held"
STATE_EXPIRED = "expired"
STATE_RELEASED = "released"

# 拒绝动作留痕：必须能同时命中「超时」「作废」「世代」「拒绝」四类检索。
ACTION_TIMEOUT_VOID = "锁超时作废"
ACTION_GENERATION_DENY = "世代失配拒绝"


class GenerationDenied(Exception):
    """世代闸拒绝：调用方必须回滚事务后再留痕。"""

    def __init__(self, action: str, detail: str, status_code: int = 409) -> None:
        super().__init__(detail)
        self.action = action
        self.detail = detail
        self.status_code = status_code


def _epoch(value: float | int | str | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _expiry(row: sqlite3.Row | dict) -> float | None:
    """返回到期时刻。

    优先信任浮点精度的 expires_at_epoch（与抢锁/续持写入完全一致）；
    只有老数据缺失该列时才退化到 acquired_at+ttl，避免秒级时间戳与
    浮点值取 min 时把刚续持的锁误判成超时。
    """
    keys = row.keys()
    stored = _epoch(row["expires_at_epoch"] if "expires_at_epoch" in keys else None)
    if stored is not None:
        return stored
    acquired = _epoch(row["acquired_at"])
    if acquired is None:
        return None
    ttl = row["ttl_seconds"] if "ttl_seconds" in keys else 0
    return acquired + float(ttl or 0)


def lock_state(row: sqlite3.Row | dict | None, at: float | None = None) -> str:
    if row is None:
        return "absent"
    released = row["released_at"] if "released_at" in row.keys() else None
    if released:
        return STATE_RELEASED
    expires = _expiry(row)
    if expires is not None and (time.time() if at is None else at) >= expires:
        return STATE_EXPIRED
    return STATE_HELD


def is_effective(row: sqlite3.Row | dict | None) -> bool:
    return lock_state(row) == STATE_HELD


def describe_lock(row: sqlite3.Row | dict | None) -> dict:
    """阻塞锁页专用：绝不把超时旧主人展示为有效。"""
    if row is None:
        return {
            "lock_key": None,
            "holder": None,
            "generation": 0,
            "state": "absent",
            "effective": False,
            "remaining_seconds": 0,
        }
    state = lock_state(row)
    expires = _expiry(row)
    remaining = max(0, int(round((expires or 0) - time.time()))) if state == STATE_HELD else 0
    return {
        "lock_key": row["lock_key"],
        "holder": row["holder"],
        "holder_session": row["holder_session"] if "holder_session" in row.keys() else None,
        "acquired_at": row["acquired_at"],
        "ttl_seconds": row["ttl_seconds"],
        "generation": int(row["generation"] or 0),
        "expires_at_epoch": expires,
        "scope_period_id": row["scope_period_id"] if "scope_period_id" in row.keys() else None,
        "released_at": row["released_at"] if "released_at" in row.keys() else None,
        "state": state,
        "effective": state == STATE_HELD,
        "remaining_seconds": remaining,
    }


def begin_immediate(conn: sqlite3.Connection) -> None:
    """锁争用与写考核都必须走立即写事务，避免读后写窗口被复用。"""
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")


def _row_for(conn: sqlite3.Connection, lock_key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM row_locks WHERE lock_key=?", (lock_key,)).fetchone()


def acquire_lock(
    conn: sqlite3.Connection,
    actor: str,
    session_id: str,
    lock_key: str,
    ttl_seconds: int,
    scope_period_id: int | None,
) -> dict:
    """原子抢锁：有效锁只许原会话续持；超时锁按新世代接管。"""
    ttl = max(1, int(ttl_seconds or 300))
    begin_immediate(conn)
    row = _row_for(conn, lock_key)
    state = lock_state(row)
    now = time.time()

    if state == STATE_HELD:
        same_writer = (
            row["holder"] == actor
            and (row["holder_session"] or "") == (session_id or "")
        )
        old_scope = row["scope_period_id"] if "scope_period_id" in row.keys() else None
        scope_conflict = (
            scope_period_id is not None
            and old_scope is not None
            and int(old_scope) != int(scope_period_id)
        )
        if not same_writer or scope_conflict:
            conn.rollback()
            write_audit(
                conn,
                actor,
                "争用失败",
                lock_key,
                {"holder": row["holder"], "generation": row["generation"]},
            )
            conn.commit()
            raise HTTPException(409, "资源已被占用")
        # 同一持有人同一会话续持：世代号不变，只顺延租约。
        conn.execute(
            """UPDATE row_locks SET ttl_seconds=?, expires_at_epoch=?,
               scope_period_id=COALESCE(?,scope_period_id)
               WHERE lock_key=?""",
            (ttl, now + ttl, scope_period_id, lock_key),
        )
        write_audit(
            conn,
            actor,
            "续持锁",
            lock_key,
            {"generation": row["generation"]},
        )
        conn.commit()
        return describe_lock(_row_for(conn, lock_key))

    if state in (STATE_EXPIRED, STATE_RELEASED):
        # 超时/释放后的旧世代当场作废，新持有人拿到 generation+1。
        generation = int(row["generation"] or 0) + 1
        action = "接管超时锁" if state == STATE_EXPIRED else "获取锁"
        conn.execute(
            """UPDATE row_locks SET holder=?, holder_session=?, acquired_at=?,
               ttl_seconds=?, generation=?, expires_at_epoch=?, scope_period_id=?,
               released_at=NULL
               WHERE lock_key=?""",
            (
                actor,
                session_id,
                now_iso(),
                ttl,
                generation,
                now + ttl,
                scope_period_id,
                lock_key,
            ),
        )
        write_audit(
            conn,
            actor,
            action,
            lock_key,
            {"old_generation": row["generation"], "new_generation": generation},
        )
        conn.commit()
        return describe_lock(_row_for(conn, lock_key))

    # 新键：世代从 1 起。
    conn.execute(
        """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds,generation,
           expires_at_epoch,scope_period_id,holder_session,released_at)
           VALUES (?,?,?,?,?,?,?,?,NULL)""",
        (lock_key, actor, now_iso(), ttl, 1, now + ttl, scope_period_id, session_id),
    )
    write_audit(conn, actor, "获取锁", lock_key, {"new_generation": 1})
    conn.commit()
    return describe_lock(_row_for(conn, lock_key))


def renew_lock(
    conn: sqlite3.Connection,
    actor: str,
    session_id: str,
    lock_key: str,
    ttl_seconds: int,
) -> dict:
    ttl = max(1, int(ttl_seconds or 300))
    begin_immediate(conn)
    row = _row_for(conn, lock_key)
    state = lock_state(row)
    if row is None or state != STATE_HELD:
        conn.rollback()
        action = ACTION_TIMEOUT_VOID if state == STATE_EXPIRED else ACTION_GENERATION_DENY
        write_audit(conn, actor, action, lock_key, {"state": state})
        conn.commit()
        raise HTTPException(409, "锁已超时或失效，续租被拒")
    if row["holder"] != actor or (row["holder_session"] or "") != (session_id or ""):
        conn.rollback()
        write_audit(
            conn,
            actor,
            ACTION_GENERATION_DENY,
            lock_key,
            {"holder": row["holder"], "state": state},
        )
        conn.commit()
        raise HTTPException(409, "世代失配，非当前持有人不可续租")
    conn.execute(
        "UPDATE row_locks SET ttl_seconds=?, expires_at_epoch=? WHERE lock_key=?",
        (ttl, time.time() + ttl, lock_key),
    )
    write_audit(conn, actor, "续持锁", lock_key, {"generation": row["generation"]})
    conn.commit()
    return describe_lock(_row_for(conn, lock_key))


def release_lock(
    conn: sqlite3.Connection,
    actor: str,
    session_id: str,
    lock_key: str,
) -> dict:
    begin_immediate(conn)
    row = _row_for(conn, lock_key)
    if row is None:
        conn.rollback()
        return {"released": False}
    if row["holder"] != actor:
        conn.rollback()
        write_audit(conn, actor, "越权释放", lock_key, {"holder": row["holder"]})
        conn.commit()
        raise HTTPException(403, "非锁持有人不可释放")
    if (row["holder_session"] or "") != (session_id or ""):
        conn.rollback()
        write_audit(conn, actor, ACTION_GENERATION_DENY, lock_key, {"holder": row["holder"]})
        conn.commit()
        raise HTTPException(403, "旧会话不可释放新世代锁")
    state = lock_state(row)
    if state == STATE_EXPIRED:
        conn.rollback()
        write_audit(conn, actor, ACTION_TIMEOUT_VOID, lock_key, {"generation": row["generation"]})
        conn.commit()
        raise HTTPException(409, "锁已超时，释放权已作废")
    if state == STATE_RELEASED:
        conn.rollback()
        return {"released": False}
    conn.execute(
        "UPDATE row_locks SET released_at=? WHERE lock_key=?",
        (now_iso(), lock_key),
    )
    write_audit(conn, actor, "释放锁", lock_key, {"generation": row["generation"]})
    conn.commit()
    return {"released": True, "generation": row["generation"]}


def validate_generation(
    conn: sqlite3.Connection,
    actor: str,
    session_id: str,
    lock_key: str,
    generation: int | None,
    period_id: int,
) -> sqlite3.Row | None:
    """正式考核写口的世代闸。必须在 BEGIN IMMEDIATE 事务内调用。

    仅在本交割时段存在「超时世代互斥」锁时闸门才生效——没有争用锁时，
    阻塞锁这一既有前提照旧。闸门一旦存在，任一条不满足都抛
    GenerationDenied，调用方回滚后正式考核无新行：
    1. 锁未超时、未释放（超时窗口当场作废）；
    2. 写手携带的 generation 与锁行逐字一致（世代对齐）；
    3. 登录会话就是持锁会话（旧会话写权当场作废）；
    4. 持有人与登录身份一致；
    5. 锁作用域就是本交割时段。
    """
    row = _row_for(conn, lock_key)
    if row is None:
        return None
    scope = row["scope_period_id"] if "scope_period_id" in row.keys() else None
    if scope is not None and int(scope) != int(period_id):
        # 别的时段遗留的争用锁不拦本时段。
        return None
    state = lock_state(row)
    if state == STATE_EXPIRED:
        raise GenerationDenied(ACTION_TIMEOUT_VOID, "锁已超时，旧世代写权当场作废")
    if state != STATE_HELD:
        raise GenerationDenied(ACTION_GENERATION_DENY, "锁已释放，禁止复用旧世代")
    if generation is None:
        raise GenerationDenied(ACTION_GENERATION_DENY, "正式考核必须携带持锁世代号")
    if int(generation) != int(row["generation"] or 0):
        raise GenerationDenied(
            ACTION_GENERATION_DENY,
            f"世代失配：持锁第 {row['generation']} 代，提交第 {generation} 代",
        )
    if (row["holder_session"] or "") != (session_id or ""):
        raise GenerationDenied(ACTION_GENERATION_DENY, "登录会话已失效，旧会话不得写考核")
    if row["holder"] != actor:
        raise GenerationDenied(ACTION_GENERATION_DENY, "非锁持有人不得写正式考核")
    return row


def record_denial(
    conn: sqlite3.Connection,
    actor: str,
    denial: GenerationDenied,
    period_id: int,
    lock_key: str,
    generation: int | None,
) -> None:
    """拒绝也要留痕：事务已回滚后单独提交审计。"""
    write_audit(
        conn,
        actor,
        denial.action,
        f"period:{period_id}",
        {"lock_key": lock_key, "generation": generation, "reason": denial.detail},
    )
    conn.commit()


def period_mutex(conn: sqlite3.Connection, period_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM row_locks WHERE lock_key=? AND scope_period_id=?",
        (MUTEX_LOCK_KEY, period_id),
    ).fetchone()
