"""总览。"""
from __future__ import annotations

from fastapi import APIRouter, Header

from auth import current_user
from db import PRODUCT_META, connect

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        screens = conn.execute("SELECT COUNT(*) c FROM screens").fetchone()["c"]
        online = conn.execute("SELECT COUNT(*) c FROM screens WHERE status='online'").fetchone()["c"]
        assets = conn.execute("SELECT COUNT(*) c FROM assets WHERE status='ready'").fetchone()["c"]
        pubs = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE official=1 AND status='published'"
        ).fetchone()["c"]
        shadows = conn.execute(
            "SELECT COUNT(*) c FROM publish_shadows WHERE status='open'"
        ).fetchone()["c"]
        panics = conn.execute("SELECT COUNT(*) c FROM panic_events").fetchone()["c"]
        # 抢败账面以实账行为准：空账/半票一律不算「已复核」，禁止假绿。
        lose_rows = conn.execute(
            """
            SELECT COUNT(*) c,
                   COALESCE(SUM(
                     CASE WHEN ticket IS NOT NULL AND ticket <> ''
                               AND winner <> '' AND contender <> ''
                               AND official_version IS NOT NULL
                          THEN 1 ELSE 0 END
                   ), 0) c_full
            FROM publish_lose_ledger
            """
        ).fetchone()
        lose_count = lose_rows["c"]
        lose_full = lose_rows["c_full"]
        overrides = conn.execute(
            "SELECT COUNT(*) c FROM overrides WHERE official=1 AND active=1"
        ).fetchone()["c"]
    return {
        "product": PRODUCT_META["name"],
        "domain": PRODUCT_META["domain"],
        "sub": PRODUCT_META["sub"],
        "skeleton": PRODUCT_META["skeleton"],
        "screens": screens,
        "online_screens": online,
        "ready_assets": assets,
        "official_publications": pubs,
        "open_shadows": shadows,
        "panic_events": panics,
        "active_overrides": overrides,
        "lose_ledger_count": lose_count,
        "lose_ledger_full": lose_full,
        "lose_ledger_reviewed": lose_count > 0 and lose_full == lose_count,
    }
