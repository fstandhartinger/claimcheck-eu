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
                cookie_issued INTEGER NOT NULL DEFAULT 0,
                ended_at TEXT NOT NULL DEFAULT '',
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
                coverage_checked INTEGER NOT NULL DEFAULT 0,
                coverage_total INTEGER NOT NULL DEFAULT 0,
                coverage_complete INTEGER NOT NULL DEFAULT 1,
                source_truncated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ]
        with self._conn() as conn:
            for s in stmts:
                conn.execute(s)
            # Safe additive migrations for existing prod Postgres/SQLite tables
            migrations = [
                ("workspaces", "cookie_issued INTEGER NOT NULL DEFAULT 0"),
                ("workspaces", "ended_at TEXT NOT NULL DEFAULT ''"),
                ("review_logs", "coverage_checked INTEGER NOT NULL DEFAULT 0"),
                ("review_logs", "coverage_total INTEGER NOT NULL DEFAULT 0"),
                ("review_logs", "coverage_complete INTEGER NOT NULL DEFAULT 1"),
                ("review_logs", "source_truncated INTEGER NOT NULL DEFAULT 0"),
            ]
            for tbl, col_def in migrations:
                col_name = col_def.split()[0]
                try:
                    if self.is_pg:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col_def}")
                    else:
                        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                        if col_name not in cols:
                            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_def}")
                except Exception:
                    pass
        self.purge_expired_records()

    def purge_expired_records(self) -> int:
        """Purge expired magic links & workspaces ended >30 days ago (AVV retention enforcement, fixes m-4)."""
        cutoff_30d = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        purged = 0
        with self._conn() as conn:
            self._exec(conn, "DELETE FROM magic_links WHERE expires_at < ?", (_utc_now(),))
            stale = self._exec(
                conn,
                "SELECT id FROM workspaces WHERE ended_at != '' AND ended_at < ? AND subscription_status NOT IN ('active', 'trialing', 'past_due')",
                (cutoff_30d,),
            ).fetchall()
            for r in stale:
                wid = r["id"]
                self._exec(conn, "DELETE FROM review_logs WHERE workspace_id = ?", (wid,))
                self._exec(conn, "DELETE FROM client_folders WHERE workspace_id = ?", (wid,))
                self._exec(conn, "DELETE FROM workspaces WHERE id = ?", (wid,))
                purged += 1
        return purged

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

    def verify_checkout_acceptance(self, acc_id: str, stripe_session_id: str) -> bool:
        if not acc_id or not stripe_session_id:
            return False
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT id FROM checkout_acceptances WHERE id = ? AND stripe_session_id = ?",
                (acc_id, stripe_session_id),
            ).fetchone()
            return row is not None

    def upsert_workspace_from_subscription(
        self,
        *,
        stripe_session_id: str,
        plan: str,
        stripe_customer_id: str,
        stripe_subscription_id: str,
        customer_email: str,
        subscription_status: str = "active",
        issue_cookie: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """Ensure workspace exists for a verified ClaimCheck EU subscription.

        Tracks cookie_issued separately from existence (fixes MA-3 + CR-1!).
        Returns (workspace_dict, cookie_granted_now).
        """
        now = _utc_now()
        month_key = now[:7]
        quota = 2500 if plan == "agency" else 500
        with self._conn() as conn:
            existing = self._exec(
                conn,
                "SELECT * FROM workspaces WHERE stripe_subscription_id = ? OR stripe_session_id = ? LIMIT 1",
                (stripe_subscription_id, stripe_session_id),
            ).fetchone()
            if existing:
                ws = dict(existing)
                clear_ended = subscription_status in {"active", "trialing", "past_due"}
                self._exec(
                    conn,
                    """
                    UPDATE workspaces
                    SET subscription_status = ?, plan = ?, monthly_quota = ?, status_checked_at = ?,
                        customer_email = CASE WHEN ? != '' THEN ? ELSE customer_email END,
                        ended_at = CASE WHEN ? = 1 THEN '' ELSE ended_at END
                    WHERE id = ?
                    """,
                    (
                        subscription_status,
                        plan,
                        quota,
                        now,
                        customer_email.strip().lower(),
                        customer_email.strip().lower(),
                        1 if clear_ended else 0,
                        ws["id"],
                    ),
                )
                if issue_cookie and not ws.get("cookie_issued"):
                    cur = self._exec(
                        conn,
                        "UPDATE workspaces SET cookie_issued = 1, activated_at = ? WHERE id = ? AND cookie_issued = 0",
                        (now, ws["id"]),
                    )
                    granted = cur.rowcount == 1
                    row = self._exec(conn, "SELECT * FROM workspaces WHERE id = ?", (ws["id"],)).fetchone()
                    return dict(row), granted
                row = self._exec(conn, "SELECT * FROM workspaces WHERE id = ?", (ws["id"],)).fetchone()
                return dict(row), False

            ws_id = f"ws_{uuid.uuid4().hex[:16]}"
            self._exec(
                conn,
                """
                INSERT INTO workspaces
                (id, stripe_customer_id, stripe_subscription_id, stripe_session_id, customer_email,
                 plan, subscription_status, status_checked_at, monthly_quota, used_this_month,
                 quota_month, activated_at, cookie_issued, ended_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, '', ?)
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
                    now if issue_cookie else "",
                    1 if issue_cookie else 0,
                    now,
                ),
            )
            self._exec(
                conn,
                "INSERT INTO client_folders (id, workspace_id, client_name, domain_hint, created_at) VALUES (?, ?, ?, ?, ?)",
                (f"cl_{uuid.uuid4().hex[:12]}", ws_id, "Standard-Shop", "", now),
            )
            row = self._exec(conn, "SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
            return dict(row), issue_cookie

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
                """
                SELECT * FROM workspaces
                WHERE customer_email = ?
                ORDER BY
                    CASE
                        WHEN subscription_status IN ('active', 'trialing') THEN 0
                        WHEN subscription_status = 'past_due' THEN 1
                        ELSE 2
                    END ASC,
                    created_at DESC
                LIMIT 1
                """,
                (norm,),
            ).fetchone()
            return dict(row) if row else None

    def find_workspace_by_subscription(self, stripe_subscription_id: str) -> dict[str, Any] | None:
        if not stripe_subscription_id:
            return None
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT * FROM workspaces WHERE stripe_subscription_id = ? LIMIT 1",
                (stripe_subscription_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_live_workspaces(self) -> list[dict[str, Any]]:
        """List workspaces whose subscription is not yet marked ended, for background Stripe reconciliation (m-4)."""
        with self._conn() as conn:
            rows = self._exec(
                conn,
                "SELECT * FROM workspaces WHERE stripe_subscription_id != '' AND ended_at = ''",
            ).fetchall()
            return [dict(r) for r in rows]

    def update_workspace_subscription(
        self,
        workspace_id: str,
        *,
        status: str,
        plan: str | None = None,
    ) -> None:
        """Update subscription status and clear ended_at on reactivation (fixes m-2 data-loss risk!)."""
        now = _utc_now()
        is_live = status in {"active", "trialing", "past_due"}
        ended_val = now if status in {"canceled", "unpaid", "incomplete_expired"} else ""
        with self._conn() as conn:
            if plan in {"shop", "agency"}:
                quota = 2500 if plan == "agency" else 500
                if is_live:
                    self._exec(
                        conn,
                        "UPDATE workspaces SET subscription_status = ?, plan = ?, monthly_quota = ?, status_checked_at = ?, ended_at = '' WHERE id = ?",
                        (status, plan, quota, now, workspace_id),
                    )
                else:
                    self._exec(
                        conn,
                        "UPDATE workspaces SET subscription_status = ?, plan = ?, monthly_quota = ?, status_checked_at = ?, ended_at = CASE WHEN ended_at = '' THEN ? ELSE ended_at END WHERE id = ?",
                        (status, plan, quota, now, ended_val, workspace_id),
                    )
            else:
                if is_live:
                    self._exec(
                        conn,
                        "UPDATE workspaces SET subscription_status = ?, status_checked_at = ?, ended_at = '' WHERE id = ?",
                        (status, now, workspace_id),
                    )
                else:
                    self._exec(
                        conn,
                        "UPDATE workspaces SET subscription_status = ?, status_checked_at = ?, ended_at = CASE WHEN ended_at = '' THEN ? ELSE ended_at END WHERE id = ?",
                        (status, now, ended_val, workspace_id),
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

    def peek_magic_link(self, raw_token: str) -> bool:
        if not raw_token:
            return False
        th = _sha256(raw_token)
        now = _utc_now()
        with self._conn() as conn:
            row = self._exec(
                conn,
                "SELECT expires_at, used_at FROM magic_links WHERE token_hash = ?",
                (th,),
            ).fetchone()
            return bool(row and not row["used_at"] and row["expires_at"] >= now)

    def consume_magic_link(self, raw_token: str) -> str | None:
        if not raw_token:
            return None
        th = _sha256(raw_token)
        now = _utc_now()
        with self._conn() as conn:
            cur = self._exec(
                conn,
                "UPDATE magic_links SET used_at = ? WHERE token_hash = ? AND used_at = '' AND expires_at >= ?",
                (now, th, now),
            )
            if cur.rowcount != 1:
                return None
            row = self._exec(conn, "SELECT workspace_id FROM magic_links WHERE token_hash = ?", (th,)).fetchone()
            return str(row["workspace_id"]) if row else None

    def reserve_workspace_usage(self, workspace_id: str, units: int = 1) -> bool:
        """Atomically reserve workspace monthly quota (fixes MA-1 race condition!)."""
        ws = self.get_workspace(workspace_id)
        if not ws:
            return False
        with self._conn() as conn:
            cur = self._exec(
                conn,
                "UPDATE workspaces SET used_this_month = used_this_month + ? WHERE id = ? AND used_this_month + ? <= monthly_quota",
                (units, workspace_id, units),
            )
            return cur.rowcount == 1

    def refund_workspace_usage(self, workspace_id: str, units: int = 1) -> None:
        with self._conn() as conn:
            self._exec(
                conn,
                "UPDATE workspaces SET used_this_month = CASE WHEN used_this_month >= ? THEN used_this_month - ? ELSE 0 END WHERE id = ?",
                (units, units, workspace_id),
            )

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
        coverage_checked: int = 0,
        coverage_total: int = 0,
        coverage_complete: bool = True,
        source_truncated: bool = False,
    ) -> dict[str, Any]:
        rid = f"rev_{uuid.uuid4().hex[:12]}"
        now_dt = datetime.now(timezone.utc)
        created = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        updated = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._conn() as conn:
            self._exec(
                conn,
                """
                INSERT INTO review_logs
                (id, workspace_id, client_folder_id, item_label, source_kind, high_risk_count,
                 evidence_count, low_risk_count, status, reviewer_note,
                 coverage_checked, coverage_total, coverage_complete, source_truncated,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?)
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
                    int(coverage_checked),
                    int(coverage_total),
                    1 if coverage_complete else 0,
                    1 if source_truncated else 0,
                    created,
                    updated,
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

    def count_review_logs(self, workspace_id: str, client_folder_id: str = "") -> int:
        with self._conn() as conn:
            if client_folder_id:
                row = self._exec(
                    conn,
                    "SELECT COUNT(*) AS cnt FROM review_logs WHERE workspace_id = ? AND client_folder_id = ?",
                    (workspace_id, client_folder_id),
                ).fetchone()
            else:
                row = self._exec(
                    conn,
                    "SELECT COUNT(*) AS cnt FROM review_logs WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchone()
            return int(row["cnt"]) if row else 0

    def list_review_logs(
        self,
        workspace_id: str,
        client_folder_id: str = "",
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Return review logs. limit=None returns ALL rows (for complete CSV export per AVV lit. g, fixes M-2!)."""
        with self._conn() as conn:
            if client_folder_id:
                if limit is None:
                    rows = self._exec(
                        conn,
                        "SELECT * FROM review_logs WHERE workspace_id = ? AND client_folder_id = ? ORDER BY created_at DESC",
                        (workspace_id, client_folder_id),
                    ).fetchall()
                else:
                    rows = self._exec(
                        conn,
                        "SELECT * FROM review_logs WHERE workspace_id = ? AND client_folder_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (workspace_id, client_folder_id, int(limit), max(0, int(offset))),
                    ).fetchall()
            else:
                if limit is None:
                    rows = self._exec(
                        conn,
                        "SELECT * FROM review_logs WHERE workspace_id = ? ORDER BY created_at DESC",
                        (workspace_id,),
                    ).fetchall()
                else:
                    rows = self._exec(
                        conn,
                        "SELECT * FROM review_logs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                        (workspace_id, int(limit), max(0, int(offset))),
                    ).fetchall()
            return [dict(r) for r in rows]
