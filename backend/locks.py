"""写入短锁，防并发双写。"""
from __future__ import annotations

import time
from fastapi import APIRouter, Header, HTTPException

from auth import current_user, require_writer
from db import connect

router = APIRouter(prefix="/api/locks", tags=["locks"])


class LockHeld(HTTPException):
    """抢锁失败：携带当前持有者，供败方账记账使用。"""

    def __init__(self, lock_key: str, holder: str) -> None:
        super().__init__(409, f"资源锁定中：{holder}")
        self.lock_key = lock_key
        self.holder = holder


def acquire(lock_key: str, holder: str, ttl_sec: int = 20) -> None:
    """原子抢占：单语句 UPSERT，同一 lock_key 只放一方过。

    旧实现「先读后写」在两路并发时会双双读到空锁，导致双写；
    这里用带 WHERE 的 UPSERT 由 SQLite 在同一条语句内判定归属，
    抢不到（rowcount=0）即 409。同持有者可续期，过期锁可被接管。
    """
    now = time.time()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO write_locks(lock_key,holder,expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at "
            "WHERE write_locks.expires_at <= ? OR write_locks.holder = excluded.holder",
            (lock_key, holder, now + ttl_sec, now),
        )
        conn.commit()
        if cur.rowcount == 0:
            row = conn.execute(
                "SELECT holder FROM write_locks WHERE lock_key=?",
                (lock_key,),
            ).fetchone()
            raise LockHeld(lock_key, row["holder"] if row else "未知持有者")


def release(lock_key: str, holder: str) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM write_locks WHERE lock_key=? AND holder=?",
            (lock_key, holder),
        )
        conn.commit()


@router.post("/acquire")
def api_acquire(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    if not key:
        raise HTTPException(400, "缺少 lock_key")
    acquire(key, user["username"], int(body.get("ttl_sec") or 20))
    return {"ok": True, "lock_key": key, "holder": user["username"]}


@router.post("/release")
def api_release(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    release(key, user["username"])
    return {"ok": True}
