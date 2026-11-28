"""BUGFIX-10 争用红测：两路并发抢「发布抢败记账互斥」，只许一人成功、不得双写。

失败测关注：锁服务的 acquire 非原子（读后写），两路并发都能抢到并双写正式区，
败方也无账可记。

修链要求：
- 锁服务 acquire 须为单语句原子抢占（同一 lock_key 只放一方过）；
- 发布服务抢败必写败方账、返回 409、正式区零增；
- 对打命令行 duel_lose_ledger_pack 会逐份打红。

为稳定放大争用窗口，测试只加宽胜方临界区的停留时长（不改锁语义）：
在胜方写变更历史处 sleep 一小段，败方请求必然落在临界区内。
埋雷态下两路都回成功句；修复态下恰好一人成功、一人记账。
"""
from __future__ import annotations

import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
import publish_svc  # noqa: E402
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
    con = sqlite3.connect(str(_fresh_db), timeout=10)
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


def _ledger(raw):
    try:
        return [dict(r) for r in raw.execute("SELECT * FROM publish_lose_ledger ORDER BY id")]
    except sqlite3.OperationalError:
        return []


def _official(raw, screen_id):
    return [
        dict(r)
        for r in raw.execute(
            "SELECT * FROM publications WHERE screen_id=? AND official=1 ORDER BY id",
            (screen_id,),
        )
    ]


def test_concurrent_publish_only_one_wins(client, raw, monkeypatch):
    admin = _login(client, "admin", "admin123")
    writer = _login(client, "writer", "writer123")
    screens, playlists, windows = _refs(client, admin)
    screen = screens["scr_lift_b3"]
    pl = playlists["pl_lift_loop"]
    win = windows["win_workday"]

    before = _official(raw, screen["id"])
    assert len(before) == 1, f"夹具应恰有一条正式发布：{before}"
    before_version = before[0]["version"]
    before_id = before[0]["id"]

    # 只加宽胜方临界区停留，不改锁语义与数据库语义
    real_write_history = publish_svc.write_history

    def slow_write_history(*a, **kw):
        time.sleep(0.3)
        return real_write_history(*a, **kw)

    monkeypatch.setattr(publish_svc, "write_history", slow_write_history)

    barrier = threading.Barrier(2)

    def attempt(user):
        barrier.wait(timeout=10)
        r = client.post(
            "/api/publish/official",
            headers=admin if user == "admin" else writer,
            json={
                "screen_id": screen["id"],
                "playlist_id": pl["id"],
                "window_id": win["id"],
                "summary": f"争用发布-{user}",
            },
        )
        return user, r

    with ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(attempt, ["admin", "writer"]))

    codes = sorted(r.status_code for _, r in results)
    wins = [(u, r) for u, r in results if r.status_code == 200]
    loses = [(u, r) for u, r in results if r.status_code == 409]

    # 1) 只许一人成功，败方一律 409 且不冒充成功
    assert len(wins) == 1, f"两路并发抢锁应只许一人成功，实得：{codes}"
    assert len(loses) == 1, f"另一路须走抢败分支 409，实得：{codes}"
    assert all(r.json().get("ok") is not True for _, r in loses)
    assert all(r.json().get("lost") is True for _, r in loses)

    # 2) 正式区只写一次：不双写、不重复升版本
    after = _official(raw, screen["id"])
    assert len(after) == 1, f"并发抢锁后正式区仍应唯一：{after}"
    assert after[0]["version"] == before_version + 1, (
        f"正式版本须只升一档，禁止双写：{before_version} -> {after[0]['version']}"
    )
    assert after[0]["id"] != before_id

    # 3) 败方账恰一条，且与败方返回句同票
    led = _ledger(raw)
    assert len(led) == 1, f"并发抢败须恰记一条败方账，实得：{led}"
    lose_user, lose_resp = loses[0]
    assert led[0]["contender"] == lose_user, f"败方账竞争方记错：{led[0]}"
    assert led[0]["winner"] == wins[0][0], f"败方账胜者记错：{led[0]}"
    assert led[0]["ticket"] == lose_resp.json()["ticket"]
    # 版本快照须账实相符：只能引用该屏真实存在的正式版本（胜前或胜后），
    # 且 (版本, 发布id) 成对一致，不得凭空杜撰。
    truthful_pairs = {
        (before_version, before_id),
        (after[0]["version"], after[0]["id"]),
    }
    got_pair = (led[0]["official_version"], led[0]["official_publication_id"])
    assert got_pair in truthful_pairs, (
        f"败方账版本快照不实：{got_pair} 不属于真实正式版本 {truthful_pairs}"
    )
