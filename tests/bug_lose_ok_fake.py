"""BUGFIX-10 乙测红：台账/审计/历史不得把空败方账当成「已复核」假绿。

失败测关注：总览台账用空败方账冒充已复核假绿；审计与历史读不到败方账同票。
本条覆盖异服务（总览服务 / 审计服务 / 历史服务），不得用发布服务单点补丁救齐。

正确口径：败方账唯一事实源是 publish_lose_ledger 的实账行；
空账、半票（缺 ticket/胜者/竞争方/版本快照）一律视为「未复核」。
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


def _ensure_ledger_table(raw):
    try:
        raw.execute("SELECT 1 FROM publish_lose_ledger LIMIT 1")
    except sqlite3.OperationalError:
        pytest.fail("败方账表 publish_lose_ledger 缺失：空败方账账面不实")


def test_dashboard_empty_ledger_is_not_fake_green(client):
    """空败方账：总览必须报 0 条且未复核，不得冒充已复核假绿。"""
    admin = _login(client, "admin", "admin123")
    d = client.get("/api/dashboard", headers=admin).json()
    assert "lose_ledger_count" in d, f"总览缺败方账计数：{sorted(d)}"
    assert "lose_ledger_reviewed" in d, f"总览缺败方账复核态：{sorted(d)}"
    assert d["lose_ledger_count"] == 0, f"无抢败却报败方账：{d['lose_ledger_count']}"
    assert d["lose_ledger_reviewed"] is False, f"空败方账被当成已复核假绿：{d}"


def test_dashboard_half_ticket_is_not_reviewed(client, raw):
    """半票（空账行）不得被当成已复核；只有账实相符的整票才算复核。"""
    admin = _login(client, "admin", "admin123")
    _ensure_ledger_table(raw)
    # 直接塞一条半票：缺 ticket/胜者/版本快照，等同「空败方账」冒充账
    raw.execute(
        """
        INSERT INTO publish_lose_ledger
          (screen_id, ticket, winner, contender, official_version, detail, created_at, created_by)
        VALUES (1, NULL, '', '', NULL, '', 0.0, 'ghost')
        """
    )
    raw.commit()
    d = client.get("/api/dashboard", headers=admin).json()
    assert d["lose_ledger_count"] == 1, f"半票应计入账面行数：{d}"
    assert d["lose_ledger_reviewed"] is False, f"半票被当成已复核假绿：{d}"


def test_real_lose_is_seen_by_dashboard_audit_history(client, raw):
    """真抢败后：总览计数/复核、审计与历史三处都读到同一票。"""
    admin = _login(client, "admin", "admin123")
    writer = _login(client, "writer", "writer123")
    screens, playlists, windows = _refs(client, admin)
    screen = screens["scr_lift_b3"]
    pl = playlists["pl_lift_loop"]
    win = windows["win_workday"]

    r = client.post(
        "/api/locks/acquire",
        headers=writer,
        json={"lock_key": f"publish:{screen['id']}", "ttl_sec": 120},
    )
    assert r.status_code == 200, r.text
    lose = client.post(
        "/api/publish/official",
        headers=admin,
        json={
            "screen_id": screen["id"],
            "playlist_id": pl["id"],
            "window_id": win["id"],
            "summary": "乙测抢败复现",
        },
    )
    assert lose.status_code == 409, f"抢败应拒成功句：{lose.status_code} {lose.text}"
    ticket = lose.json()["ticket"]

    d = client.get("/api/dashboard", headers=admin).json()
    assert d["lose_ledger_count"] == 1, f"总览败方账计数不实：{d}"
    assert d["lose_ledger_reviewed"] is True, f"整票应判已复核：{d}"

    audits = client.get("/api/audit/recent", headers=admin).json()["items"]
    lose_audits = [a for a in audits if a["action"] == "publish.lose"]
    assert len(lose_audits) == 1, f"审计未读到抢败同票：{lose_audits}"
    payload = json.loads(lose_audits[0]["payload"])
    assert payload.get("ticket") == ticket, f"审计与返回句不同票：{payload}"

    hist = client.get("/api/history", headers=admin).json()["items"]
    lose_hist = [x for x in hist if x["entity_kind"] == "publish_lose"]
    assert len(lose_hist) == 1, f"历史未读到抢败同票：{lose_hist}"
    assert ticket in lose_hist[0]["detail"], f"历史与返回句不同票：{lose_hist[0]}"
