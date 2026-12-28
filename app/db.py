from __future__ import annotations

import hashlib
import secrets
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_in(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


class AppDB:
    """Unified Postgres (production sandy-prod) / SQLite (local tests) store.

    Zero-Retention Guarantee: Anonymous scan texts and fetched URL contents are NEVER stored here.
    """

    def __init__(self, db_path: str, database_url: str = "") -> None:
        self.database_url = database_url.strip()
        self.is_pg = self.database_url.startswith(("postgres://", "postgresql://"))
        self.db_path = "" if self.is_pg else self._resolve_writable_path(db_path)
        self._init_schema()

    @staticmethod
    def _resolve_writable_path(requested: str) -> str:
        target = Path(requested)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            probe = target.parent / ".write_probe"
            probe.write_text("ok")
            probe.unlink(missing_ok=True)
            return str(target)
        except OSError:
            return str(Path(tempfile.gettempdir()) / "claimcheck.db")

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_pg else sql

    @contextmanager
    def _conn(self) -> Iterator[Any]:
        if self.is_pg:
            import psycopg
            from psycopg.rows import dict_row

            conn = psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=10)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            conn = sqlite3.connect(self.db_path, timeout=10)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _exec(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> Any:
        return conn.execute(self._q(sql), params)

    def _init_schema(self) -> None:
        id_col = "BIGSERIAL PRIMARY KEY" if self.is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        stmts = [
            f"""
            CREATE TABLE IF NOT EXISTS funnel_events (
                id {id_col},
                day_utc TEXT NOT NULL,
                event_name TEXT NOT NULL,
                page_path TEXT NOT NULL,
                lang TEXT NOT NULL DEFAULT 'de',
                plan TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS checkout_acceptances (
                id TEXT PRIMARY KEY,
                plan TEXT NOT NULL,
                terms_version TEXT NOT NULL,
                dpa_version TEXT NOT NULL,
                b2b_confirmed INTEGER NOT NULL DEFAULT 1,
                stripe_session_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY,
                stripe_customer_id TEXT NOT NULL DEFAULT '',
                stripe_subscription_id TEXT NOT NULL DEFAULT '',
                stripe_session_id TEXT UNIQUE NOT NULL,
                customer_email TEXT NOT NULL DEFAULT '',
                plan TEXT NOT NULL,
                subscription_status TEXT NOT NULL DEFAULT 'active',
                status_checked_at TEXT NOT NULL DEFAULT '',
                monthly_quota INTEGER NOT NULL,
                used_this_month INTEGER NOT NULL DEFAULT 0,
                quota_month TEXT NOT NULL,
                activated_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS magic_links (
                token_hash TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS client_folders (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                client_name TEXT NOT NULL,
                domain_hint TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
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
                updated_at TEXT NOT NULL
            )
            """,
        ]
        with self._conn() as conn:
            for s in stmts:
                conn.execute(s)

    def record_funnel_event(self, event_name: str, page_path: str, lang: str = "de", plan: str = "") -> None:
        now = _utc_now()
        with self._conn() as conn:
            self._exec(
                conn,
                "INSERT INTO funnel_events (day_utc, event_name, page_path, lang, plan, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (now[:10], event_name[:48], (page_path or "/")[:120], lang[:8], plan[:32], now),
            )

    def record_checkout_acceptance(self, plan: str, terms_version: str, dpa_version: str, stripe_session_id: str = "") -> str:
        acc_id = f"acc_{uuid.uuid4().hex[:16]}"
        with self._conn() as conn:
            self._exec(
                conn,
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
            self._exec(
                conn,
                "UPDATE checkout_acceptances SET stripe_session_id = ? WHERE id = ?",
                (stripe_session_id, acc_id),
            )

    def activate_workspace_once(
        self,
        *,
        stripe_session_id: str,
        plan: str,
        stripe_customer_id: str = "",
        stripe_subscription_id: str = "",
        customer_email: str = "",
        subscription_status: str = "active",
    ) -> tuple[dict[str, Any], bool]:
        """Create and activate a workspace from a Stripe Checkout session exactly once.

        Returns (workspace_dict, newly_activated). If already activated earlier, newly_activated is False
        so the success URL cannot be reused as a permanent bearer link.
        """
        now = _utc_now()
        month_key = now[:7]
        quota = 2500 if plan == "agency" else 500
        with self._conn() as conn:
            existing = self._exec(
                conn,
                "SELECT * FROM workspaces WHERE stripe_session_id = ?",
                (stripe_session_id,),
            ).fetchone()
            if existing:
                return dict(existing), False

            ws_id = f"ws_{uuid.uuid4().hex[:16]}"
            self._exec(
                conn,
                """
                INSERT INTO workspaces
                (id, stripe_customer_id, stripe_subscription_id, stripe_session_id, customer_email,
                 plan, subscription_status, status_checked_at, monthly_quota, used_this_month,
                 quota_month, activated_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    ws_id,
                    stripe_customer_id,
                    stripe_subscription_id,
                    stripe_session_id,
                    customer_email.strip().lower(),
                    plan,
                    subscription_status,
                    now,
                    quota,
                    month_key,
                    now,
                    now,
                ),
            )
            self._exec(
                conn,
                "INSERT INTO client_folders (id, workspace_id, client_name, domain_hint, created_at) VALUES (?, ?, ?, ?, ?)",
                (f"cl_{uuid.uuid4().hex[:12]}", ws_id, "Standard-Shop", "", now),
            )
            row = self._exec(conn, "SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
            return dict(row), True

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = self._exec(conn, "SELECT * FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
            if not row:
                return None
            ws = dict(row)
            cur_month = _utc_now()[:7]
            if ws["quota_month"] != cur_month:
                self._exec(
                    conn,
                    "UPDATE workspaces SET used_this_month = 0, quota_month = ? WHERE id = ?",
                    (cur_month, workspace_id),
                )
                ws["used_this_month"] = 0
                ws["quota_month"] = cur_month
            return ws

    def find_workspace_by_email(self, email: str) -> dict[str, Any] | None:
        norm = email.strip().lower()
        if not norm:
            return None
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT * FROM workspaces WHERE customer_email = ? ORDER BY created_at DESC LIMIT 1",
                (norm,),
            ).fetchone()
            return dict(row) if row else None

    def update_workspace_subscription(
        self,
        workspace_id: str,
        *,
        status: str,
        plan: str | None = None,
    ) -> None:
        now = _utc_now()
        with self._conn() as conn:
            if plan in {"shop", "agency"}:
                quota = 2500 if plan == "agency" else 500
                self._exec(
                    conn,
                    "UPDATE workspaces SET subscription_status = ?, plan = ?, monthly_quota = ?, status_checked_at = ? WHERE id = ?",
                    (status, plan, quota, now, workspace_id),
                )
            else:
                self._exec(
                    conn,
                    "UPDATE workspaces SET subscription_status = ?, status_checked_at = ? WHERE id = ?",
                    (status, now, workspace_id),
                )

    def create_magic_link(self, workspace_id: str, ttl_seconds: int = 900) -> str:
        raw_token = secrets.token_urlsafe(32)
        with self._conn() as conn:
            self._exec(
                conn,
                "INSERT INTO magic_links (token_hash, workspace_id, expires_at, used_at, created_at) VALUES (?, ?, ?, '', ?)",
                (_sha256(raw_token), workspace_id, _utc_in(ttl_seconds), _utc_now()),
            )
        return raw_token

    def consume_magic_link(self, raw_token: str) -> str | None:
        if not raw_token:
            return None
        th = _sha256(raw_token)
        now = _utc_now()
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT workspace_id, expires_at, used_at FROM magic_links WHERE token_hash = ?",
                (th,),
            ).fetchone()
            if not row:
                return None
            if row["used_at"] or row["expires_at"] < now:
                return None
            self._exec(conn, "UPDATE magic_links SET used_at = ? WHERE token_hash = ?", (now, th))
            return str(row["workspace_id"])

    def increment_workspace_usage(self, workspace_id: str, units: int = 1) -> bool:
        ws = self.get_workspace(workspace_id)
        if not ws:
            return False
        if ws["used_this_month"] + units > ws["monthly_quota"]:
            return False
        with self._conn() as conn:
            self._exec(
                conn,
                "UPDATE workspaces SET used_this_month = used_this_month + ? WHERE id = ?",
                (units, workspace_id),
            )
        return True

    def list_client_folders(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = self._exec(
                conn,
                "SELECT * FROM client_folders WHERE workspace_id = ? ORDER BY created_at ASC",
                (workspace_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def create_client_folder(self, workspace_id: str, client_name: str, domain_hint: str = "") -> dict[str, Any]:
        cid = f"cl_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._conn() as conn:
            self._exec(
                conn,
                "INSERT INTO client_folders (id, workspace_id, client_name, domain_hint, created_at) VALUES (?, ?, ?, ?, ?)",
                (cid, workspace_id, client_name[:80], domain_hint[:120], now),
            )
            row = self._exec(conn, "SELECT * FROM client_folders WHERE id = ?", (cid,)).fetchone()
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
            self._exec(
                conn,
                """
                INSERT INTO review_logs
                (id, workspace_id, client_folder_id, item_label, source_kind, high_risk_count,
                 evidence_count, low_risk_count, status, reviewer_note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
                """,
                (
                    rid,
                    workspace_id,
                    client_folder_id,
                    item_label[:120],
                    source_kind[:16],
                    high_risk,
                    evidence,
                    low_risk,
                    reviewer_note[:240],
                    now,
                    now,
                ),
            )
            row = self._exec(conn, "SELECT * FROM review_logs WHERE id = ?", (rid,)).fetchone()
            return dict(row)

    def update_review_status(self, workspace_id: str, review_id: str, status: str, reviewer_note: str = "") -> bool:
        if status not in {"open", "legal_review", "approved", "revised"}:
            return False
        with self._conn() as conn:
            cur = self._exec(
                conn,
                "UPDATE review_logs SET status = ?, reviewer_note = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
                (status, reviewer_note[:240], _utc_now(), review_id, workspace_id),
            )
            return cur.rowcount > 0

    def list_review_logs(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = self._exec(
                conn,
                "SELECT * FROM review_logs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT 100",
                (workspace_id,),
            ).fetchall()
            return [dict(r) for r in rows]
