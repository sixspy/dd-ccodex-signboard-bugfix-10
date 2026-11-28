"""BUGFIX-10 甲路径红测：抢败必有败方账，禁止成功句，正式区零增。

失败测关注：抢锁失败仍返回 ok=True 成功句，且 publish_lose_ledger 空白。
本条须在修复前为红、修复后为绿；由 scripts/duel_lose_ledger_pack.py 逐份打红。

甲口径（唯一采用）：抢败在同一请求事务内写「败方账 + 变更历史 + 审计」，
正式发布区零增，返回句禁止成功。乙口径不采用，两边不得混用。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    monkeypatch.setattr(dbmod, "DATA", tmp_path)
    if path.exists():
        path.unlink()
    dbmod.init_db()
    yield path


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def raw(_fresh_db):
    con = sqlite3.connect(str(_fresh_db))
    con.row_factory = sqlite3.Row
    yield con
    con.close()


def _login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _refs(client, h):
    screens = {s["code"]: s for s in client.get("/api/screens", headers=h).json()["items"]}
    playlists = {p["code"]: p for p in client.get("/api/playlists", headers=h).json()["items"]}
    windows = {w["code"]: w for w in client.get("/api/windows", headers=h).json()["items"]}
    return screens, playlists, windows


def _official_rows(raw, screen_id):
    return [
        dict(r)
        for r in raw.execute(
            "SELECT * FROM publications WHERE screen_id=? AND official=1 ORDER BY id",
            (screen_id,),
        ).fetchall()
    ]


def _ledger(raw, screen_id=None):
    """读败方账；表不存在时返回空，便于在埋雷态给出清晰红因。"""
    try:
        if screen_id is None:
            rows = raw.execute("SELECT * FROM publish_lose_ledger ORDER BY id").fetchall()
        else:
            rows = raw.execute(
                "SELECT * FROM publish_lose_ledger WHERE screen_id=? ORDER BY id",
                (screen_id,),
            ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        return []


def _hold_lock(client, h, screen_id, ttl=120):
    r = client.post(
        "/api/locks/acquire",
        headers=h,
        json={"lock_key": f"publish:{screen_id}", "ttl_sec": ttl},
    )
    assert r.status_code == 200, r.text


def _publish(client, h, screen_id, playlist_id, window_id, summary):
    return client.post(
        "/api/publish/official",
        headers=h,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": summary,
        },
    )


def test_losing_publish_writes_ledger_and_refuses_success(client, raw):
    """抢败：非成功句 + 恰好一条败方账 + 正式区零增 + 同票跨表。"""
    admin = _login(client, "admin", "admin123")
    writer = _login(client, "writer", "writer123")
    screens, playlists, windows = _refs(client, admin)
    screen = screens["scr_lift_b3"]
    pl = playlists["pl_lift_loop"]
    win = windows["win_workday"]

    before = _official_rows(raw, screen["id"])
    assert before, "夹具应已有正式发布，才能验证零增"
    before_version = before[0]["version"]

    # 编排员先持锁，管理员这单必为败方
    _hold_lock(client, writer, screen["id"])
    r = _publish(client, admin, screen["id"], pl["id"], win["id"], "甲路径抢败复现")
    body = r.json()

    # 1) 禁止成功句
    assert r.status_code == 409, f"抢败仍回成功句：{r.status_code} {body}"
    assert body.get("ok") is False, f"抢败返回 ok=True：{body}"
    assert body.get("lost") is True, f"抢败须标注 lost=True：{body}"
    assert body.get("id") in (None, 0, ""), f"抢败不得携带正式发布 id：{body}"
    assert body.get("ticket"), f"抢败响应缺同票 ticket：{body}"
    assert body.get("ledger_id"), f"抢败响应缺败方账 id：{body}"

    # 2) 败方账恰一条，与返回句同票
    ledger = _ledger(raw, screen["id"])
    assert len(ledger) == 1, f"抢败须有败方账且仅一条，实得：{ledger}"
    led = ledger[0]
    assert led["ticket"] == body["ticket"], f"败方账与返回句不同票：{led} vs {body}"
    assert led["id"] == body["ledger_id"]
    assert led["winner"] == "writer", f"败方账胜者记错：{led}"
    assert led["contender"] == "admin", f"败方账竞争方记错：{led}"
    assert led["official_version"] == before_version, f"败方账版本快照不实：{led}"

    # 3) 正式区零增
    after = _official_rows(raw, screen["id"])
    assert len(after) == len(before), f"抢败不得增删正式发布：{before} -> {after}"
    assert after[0]["version"] == before_version, f"抢败不得升版本：{after}"
    assert after[0]["id"] == before[0]["id"], f"抢败不得替换正式发布：{after}"

    # 4) 同票跨表账实：变更历史 + 审计与败方账同票
    hist = [
        dict(x)
        for x in raw.execute(
            "SELECT * FROM change_history WHERE entity_kind='publish_lose' AND entity_id=?",
            (led["id"],),
        ).fetchall()
    ]
    assert len(hist) == 1, f"败方账须同时落变更历史：{hist}"
    assert body["ticket"] in hist[0]["detail"]
    audits = [
        dict(x)
        for x in raw.execute("SELECT * FROM audit_log WHERE action='publish.lose'").fetchall()
    ]
    assert len(audits) == 1, f"败方账须同时落审计：{audits}"
    payload = json.loads(audits[0]["payload"])
    assert payload.get("ticket") == body["ticket"]
    assert payload.get("ledger_id") == led["id"]


def test_losing_ticket_is_one_transaction_across_tables(client, raw, _fresh_db):
    """同事务：审计落账被阻断时，败方账与历史必须整单回滚，不得半票落库。"""
    admin = _login(client, "admin", "admin123")
    writer = _login(client, "writer", "writer123")
    screens, playlists, windows = _refs(client, admin)
    screen = screens["scr_lift_b3"]
    pl = playlists["pl_lift_loop"]
    win = windows["win_workday"]

    before = _official_rows(raw, screen["id"])
    before_version = before[0]["version"]
    _hold_lock(client, writer, screen["id"])

    raw.execute(
        """
        CREATE TRIGGER boom_lose_audit BEFORE INSERT ON audit_log
        WHEN NEW.action='publish.lose'
        BEGIN
          SELECT RAISE(ABORT, 'boom-lose-ticket');
        END;
        """
    )
    raw.commit()

    with TestClient(app, raise_server_exceptions=False) as c:
        r = _publish(c, admin, screen["id"], pl["id"], win["id"], "同事务回滚复现")

    assert r.status_code >= 500, (
        f"审计被阻断时应整单回滚（500），实得：{r.status_code} {r.text}"
    )
    assert _ledger(raw, screen["id"]) == [], "审计失败后败方账不得残留半票"
    n_hist = raw.execute(
        "SELECT COUNT(*) c FROM change_history WHERE entity_kind='publish_lose'"
    ).fetchone()["c"]
    assert n_hist == 0, "审计失败后变更历史不得残留半票"
    after = _official_rows(raw, screen["id"])
    assert len(after) == len(before) and after[0]["version"] == before_version
