"""审计与辅助查询。"""
from __future__ import annotations

import json
import time
from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])


def write_audit(actor: str, action: str, payload: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(actor,action,payload,created_at) VALUES(?,?,?,?)",
            (actor, action, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        conn.commit()


def write_history(entity_kind: str, entity_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) VALUES(?,?,?,?,?,?)",
            (entity_kind, entity_id, action, detail, actor, time.time()),
        )
        conn.commit()


def record_publish_lose(
    *,
    screen_id: int,
    lock_key: str,
    ticket: str,
    winner: str,
    contender: str,
    detail: str,
) -> dict:
    """抢败记账（甲）：败方账 + 变更历史 + 审计，同票同事务跨表落库。

    正式发布区零改：本函数只读 publications 做版本快照，不写正式区。
    三张表在同一连接同一事务内提交；任一写失败整单回滚，
    避免出现「有账无审」或「半票」的账实不符。
    """
    now = time.time()
    with connect() as conn:
        pub = conn.execute(
            "SELECT id, version FROM publications WHERE screen_id=? AND official=1",
            (screen_id,),
        ).fetchone()
        official_version = pub["version"] if pub else None
        official_publication_id = pub["id"] if pub else None
        cur = conn.execute(
            "INSERT INTO publish_lose_ledger("
            "screen_id,lock_key,ticket,winner,contender,official_version,"
            "official_publication_id,detail,created_at,created_by"
            ") VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                screen_id,
                lock_key,
                ticket,
                winner,
                contender,
                official_version,
                official_publication_id,
                detail,
                now,
                contender,
            ),
        )
        ledger_id = cur.lastrowid
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) "
            "VALUES('publish_lose',?, 'lose', ?, ?, ?)",
            (ledger_id, f"抢败记账 ticket={ticket} {detail}", contender, now),
        )
        conn.execute(
            "INSERT INTO audit_log(actor,action,payload,created_at) VALUES(?,?,?,?)",
            (
                contender,
                "publish.lose",
                json.dumps(
                    {
                        "ticket": ticket,
                        "ledger_id": ledger_id,
                        "screen_id": screen_id,
                        "lock_key": lock_key,
                        "winner": winner,
                        "contender": contender,
                        "official_version": official_version,
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        conn.commit()
    return {
        "ticket": ticket,
        "ledger_id": ledger_id,
        "official_version": official_version,
        "official_publication_id": official_publication_id,
    }



@router.get("/recent")
def recent(limit: int = 50, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        ).fetchall()
    return {"items": rows_to_list(rows)}
