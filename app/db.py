from __future__ import annotations

import os
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AppDB:
    """Minimal SQLite store for consented funnel aggregates, B2B click-acceptance, and paid workspaces.

    Zero-Retention Guarantee: Anonymous scan texts and fetched URL contents are NEVER stored here.
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = self._resolve_writable_path(db_path)
        self._init_schema()

    @staticmethod
    def _resolve_writable_path(requested: str) -> str:
        target = Path(requested)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target.parent / ".write_probe", "w") as f:
                f.write("ok")
            (target.parent / ".write_probe").unlink(missing_ok=True)
            return str(target)
        except OSError:
            fallback = Path(tempfile.gettempdir()) / "claimcheck.db"
            return str(fallback)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS funnel_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day_utc TEXT NOT NULL,
                    event_name TEXT NOT NULL,
                    page_path TEXT NOT NULL,
                    lang TEXT NOT NULL DEFAULT 'de',
                    plan TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS checkout_acceptances (
                    id TEXT PRIMARY KEY,
                    plan TEXT NOT NULL,
                    terms_version TEXT NOT NULL,
                    dpa_version TEXT NOT NULL,
                    b2b_confirmed INTEGER NOT NULL DEFAULT 1,
                    stripe_session_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    stripe_customer_id TEXT NOT NULL DEFAULT '',
                    stripe_session_id TEXT UNIQUE NOT NULL,
                    plan TEXT NOT NULL,
                    monthly_quota INTEGER NOT NULL,
                    used_this_month INTEGER NOT NULL DEFAULT 0,
                    quota_month TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS client_folders (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    domain_hint TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS review_logs (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    client_folder_id TEXT NOT NULL DEFAULT '',
                    item_label TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    high_risk_count INTEGER NOT NULL DEFAULT 0,
                    evidence_count INTEGER NOT NULL DEFAULT 0,
                    low_risk_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'open',
                    reviewer_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
                );
                """
            )

    def record_funnel_event(
        self,
        event_name: str,
        page_path: str,
        lang: str = "de",
        plan: str = "",
    ) -> None:
        now = _utc_now()
        day = now[:10]
        clean_path = (page_path or "/")[:120]
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO funnel_events (day_utc, event_name, page_path, lang, plan, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (day, event_name[:48], clean_path, lang[:8], plan[:32], now),
            )

    def funnel_summary(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT day_utc, event_name, COUNT(*) AS cnt
                FROM funnel_events
                GROUP BY day_utc, event_name
                ORDER BY day_utc DESC, event_name ASC
                LIMIT 100
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def record_checkout_acceptance(
        self,
        plan: str,
        terms_version: str,
        dpa_version: str,
        stripe_session_id: str = "",
    ) -> str:
        acc_id = f"acc_{uuid.uuid4().hex[:16]}"
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO checkout_acceptances
                (id, plan, terms_version, dpa_version, b2b_confirmed, stripe_session_id, created_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (acc_id, plan, terms_version, dpa_version, stripe_session_id, _utc_now()),
            )
        return acc_id

    def update_acceptance_session(self, acc_id: str, stripe_session_id: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE checkout_acceptances SET stripe_session_id = ? WHERE id = ?",
                (stripe_session_id, acc_id),
            )

    def upsert_workspace(
        self,
        stripe_session_id: str,
        plan: str,
        stripe_customer_id: str = "",
    ) -> dict[str, Any]:
        month_key = _utc_now()[:7]
        quota = 2500 if plan == "agency" else 500
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT * FROM workspaces WHERE stripe_session_id = ?",
                (stripe_session_id,),
            ).fetchone()
            if existing:
                return dict(existing)
            ws_id = f"ws_{uuid.uuid4().hex[:16]}"
            now = _utc_now()
            conn.execute(
                """
                INSERT INTO workspaces
                (id, stripe_customer_id, stripe_session_id, plan, monthly_quota, used_this_month, quota_month, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (ws_id, stripe_customer_id, stripe_session_id, plan, quota, month_key, now),
            )
            # Create one default client folder so workspace is immediately usable
            conn.execute(
                "INSERT INTO client_folders (id, workspace_id, client_name, domain_hint, created_at) VALUES (?, ?, ?, ?, ?)",
                (f"cl_{uuid.uuid4().hex[:12]}", ws_id, "Standard-Shop", "", now),
            )
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
            return dict(row)

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
            if not row:
                return None
            ws = dict(row)
            cur_month = _utc_now()[:7]
            if ws["quota_month"] != cur_month:
                conn.execute(
                    "UPDATE workspaces SET used_this_month = 0, quota_month = ? WHERE id = ?",
                    (cur_month, workspace_id),
                )
                ws["used_this_month"] = 0
                ws["quota_month"] = cur_month
            return ws

    def increment_workspace_usage(self, workspace_id: str, units: int = 1) -> bool:
        ws = self.get_workspace(workspace_id)
        if not ws:
            return False
        if ws["used_this_month"] + units > ws["monthly_quota"]:
            return False
        with self._conn() as conn:
            conn.execute(
                "UPDATE workspaces SET used_this_month = used_this_month + ? WHERE id = ?",
                (units, workspace_id),
            )
        return True

    def list_client_folders(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM client_folders WHERE workspace_id = ? ORDER BY created_at ASC",
                (workspace_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def create_client_folder(self, workspace_id: str, client_name: str, domain_hint: str = "") -> dict[str, Any]:
        cid = f"cl_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO client_folders (id, workspace_id, client_name, domain_hint, created_at) VALUES (?, ?, ?, ?, ?)",
                (cid, workspace_id, client_name[:80], domain_hint[:120], now),
            )
            row = conn.execute("SELECT * FROM client_folders WHERE id = ?", (cid,)).fetchone()
            return dict(row)

    def add_review_log(
        self,
        workspace_id: str,
        client_folder_id: str,
        item_label: str,
        source_kind: str,
        high_risk: int,
        evidence: int,
        low_risk: int,
        reviewer_note: str = "",
    ) -> dict[str, Any]:
        rid = f"rev_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO review_logs
                (id, workspace_id, client_folder_id, item_label, source_kind, high_risk_count, evidence_count, low_risk_count, status, reviewer_note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
                """,
                (rid, workspace_id, client_folder_id, item_label[:120], source_kind[:16], high_risk, evidence, low_risk, reviewer_note[:240], now, now),
            )
            row = conn.execute("SELECT * FROM review_logs WHERE id = ?", (rid,)).fetchone()
            return dict(row)

    def update_review_status(self, workspace_id: str, review_id: str, status: str, reviewer_note: str = "") -> bool:
        if status not in {"open", "legal_review", "approved", "revised"}:
            return False
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE review_logs SET status = ?, reviewer_note = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                (status, reviewer_note[:240], _utc_now(), review_id, workspace_id),
            )
            return cur.rowcount > 0

    def list_review_logs(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM review_logs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT 100",
                (workspace_id,),
            ).fetchall()
            return [dict(r) for r in rows]
