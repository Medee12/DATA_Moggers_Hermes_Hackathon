"""SQLite shared state for Golden Hour's hybrid web + desktop + Teams Webhook flow."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import urllib.error
import urllib.request

from core.demo import TEAMS
from features.messages.domain import (
    DEMO_NAMES,
    format_local_moment,
    next_shift_start,
)


def default_db_path() -> Path:
    """Return the shared SQLite path used by both Flask and the desktop daemon."""
    env_path = os.environ.get("GOLDEN_HOUR_DB", "").strip()
    if env_path:
        return Path(env_path)
    return Path(tempfile.gettempdir()) / "golden_hour_messages.sqlite3"


def post_teams_webhook(webhook_url: str, title: str, message: str) -> tuple[bool, str]:
    """Post a message or morning digest to a Teams Workflows / Incoming Webhook URL."""
    url = webhook_url.strip()
    if not url:
        return False, "No Teams webhook configured."

    payload = json.dumps({"text": f"**{title}**\n\n{message}"}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            if 200 <= resp.status < 300:
                return True, "Posted to Microsoft Teams Workflows webhook."
            return False, f"Teams webhook returned HTTP {resp.status}."
    except (urllib.error.URLError, ValueError) as exc:
        return False, f"Teams webhook error: {exc}"


class MessageStore:
    """Thread-safe SQLite repository shared between Flask and the Windows daemon."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS employee_status (
                    team_key TEXT PRIMARY KEY,
                    clocked_off INTEGER NOT NULL DEFAULT 0,
                    next_shift_iso TEXT NOT NULL DEFAULT '',
                    next_shift_label TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    sender_key TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    recipient_key TEXT NOT NULL,
                    recipient_name TEXT NOT NULL,
                    recipient_city TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL,
                    urgent INTEGER NOT NULL DEFAULT 0,
                    off_work INTEGER NOT NULL DEFAULT 0,
                    off_work_reason TEXT NOT NULL DEFAULT '',
                    next_window_label TEXT NOT NULL,
                    next_window_iso TEXT NOT NULL,
                    delivery_note TEXT NOT NULL,
                    webhook_status TEXT NOT NULL DEFAULT '',
                    pc_notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            now_utc = datetime.now(timezone.utc)
            for team in TEAMS:
                next_start = next_shift_start(team, now_utc)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO employee_status
                        (team_key, clocked_off, next_shift_iso, next_shift_label, updated_at)
                    VALUES (?, 0, ?, ?, ?)
                    """,
                    (
                        team.key,
                        next_start.isoformat(),
                        format_local_moment(next_start, team),
                        now_utc.isoformat(),
                    ),
                )

    def get_webhook_url(self) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'teams_webhook_url'"
            ).fetchone()
        if row and row["value"].strip():
            return row["value"].strip()
        return os.environ.get("GOLDEN_HOUR_TEAMS_WEBHOOK", "").strip()

    def set_webhook_url(self, url: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES ('teams_webhook_url', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (url.strip(),),
            )

    def get_employee_statuses(self) -> dict[str, dict[str, object]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM employee_status").fetchall()
        return {
            row["team_key"]: {
                "team_key": row["team_key"],
                "name": DEMO_NAMES.get(row["team_key"], row["team_key"]),
                "clocked_off": bool(row["clocked_off"]),
                "next_shift_iso": row["next_shift_iso"],
                "next_shift_label": row["next_shift_label"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        }

    def is_clocked_off(self, team_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT clocked_off FROM employee_status WHERE team_key = ?",
                (team_key,),
            ).fetchone()
        return bool(row and row["clocked_off"])

    def set_clocked_off(self, team_key: str, clocked_off: bool,
                        reference_moment: datetime | None = None) -> None:
        now = reference_moment or datetime.now(timezone.utc)
        team = next(t for t in TEAMS if t.key == team_key)
        next_start = next_shift_start(team, now)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO employee_status
                    (team_key, clocked_off, next_shift_iso, next_shift_label, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(team_key) DO UPDATE SET
                    clocked_off = excluded.clocked_off,
                    next_shift_iso = excluded.next_shift_iso,
                    next_shift_label = excluded.next_shift_label,
                    updated_at = excluded.updated_at
                """,
                (
                    team_key,
                    1 if clocked_off else 0,
                    next_start.isoformat(),
                    format_local_moment(next_start, team),
                    now.isoformat(),
                ),
            )

    def clear_all_clock_offs(self, reference_moment: datetime | None = None) -> None:
        for team in TEAMS:
            self.set_clocked_off(team.key, False, reference_moment=reference_moment)

    def add_message(self, msg: dict[str, object], webhook_status: str = "",
                    pc_notified: bool = False) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO messages (
                    id, sender_key, sender_name, recipient_key, recipient_name,
                    recipient_city, body, status, urgent, off_work, off_work_reason,
                    next_window_label, next_window_iso, delivery_note,
                    webhook_status, pc_notified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(msg["id"]),
                    str(msg["sender_key"]),
                    str(msg["sender_name"]),
                    str(msg["recipient_key"]),
                    str(msg["recipient_name"]),
                    str(msg.get("recipient_city", "")),
                    str(msg["body"]),
                    str(msg["status"]),
                    1 if msg.get("urgent") else 0,
                    1 if msg.get("off_work") else 0,
                    str(msg.get("off_work_reason", "")),
                    str(msg["next_window_label"]),
                    str(msg["next_window_iso"]),
                    str(msg["delivery_note"]),
                    webhook_status,
                    1 if pc_notified else 0,
                    now_iso,
                ),
            )

    def list_messages(self, status: str | None = None) -> list[dict[str, object]]:
        query = "SELECT * FROM messages"
        params: tuple[object, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY created_at ASC, rowid ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def list_pending_pc_notifications(self) -> list[dict[str, object]]:
        """Return immediate or morning-released messages not yet popped on Windows."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM messages
                WHERE status IN ('immediate', 'morning') AND pc_notified = 0
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def mark_pc_notified(self, message_ids: list[str]) -> None:
        if not message_ids:
            return
        placeholders = ",".join("?" for _ in message_ids)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE messages SET pc_notified = 1 WHERE id IN ({placeholders})",
                tuple(message_ids),
            )

    def release_queued_messages(self, now: datetime | None = None,
                                recipient_key: str | None = None,
                                force_release: bool = False,
                                webhook_fn=post_teams_webhook) -> list[dict[str, object]]:
        """Release queued messages whose shift started or whose recipient resumed work."""
        queued = self.list_messages(status="queued")
        emp_statuses = self.get_employee_statuses()
        to_release: list[dict[str, object]] = []

        for msg in queued:
            rec_key = str(msg["recipient_key"])
            if recipient_key is not None and rec_key != recipient_key:
                continue
            due = force_release
            if not due and recipient_key is not None:
                due = True
            if not due and now is not None:
                window_start = datetime.fromisoformat(str(msg["next_window_iso"]))
                rec_clocked_off = emp_statuses.get(rec_key, {}).get("clocked_off", False)
                if now >= window_start and not rec_clocked_off:
                    due = True
            if due:
                to_release.append(msg)

        if not to_release:
            return []

        webhook_url = self.get_webhook_url()
        webhook_status = ""
        if webhook_url:
            digest_lines = [
                f"- **{m['sender_name']} -> {m['recipient_name']}**: {m['body']}"
                for m in to_release
            ]
            ok, msg_status = webhook_fn(
                webhook_url,
                f"Golden Hour Shift-Start Digest ({len(to_release)} queued)",
                "\n".join(digest_lines),
            )
            webhook_status = msg_status if ok else f"Webhook skipped: {msg_status}"

        with self._connect() as conn:
            for msg in to_release:
                note = f"Delivered in shift-start digest ({msg['next_window_label']})."
                conn.execute(
                    """
                    UPDATE messages
                    SET status = 'morning',
                        delivery_note = ?,
                        webhook_status = ?,
                        pc_notified = 0
                    WHERE id = ? AND status = 'queued'
                    """,
                    (note, webhook_status, str(msg["id"])),
                )
                msg["status"] = "morning"
                msg["delivery_note"] = note
                msg["webhook_status"] = webhook_status
                msg["pc_notified"] = False

        return to_release

    def reset_messages(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages")
            conn.execute("UPDATE employee_status SET clocked_off = 0")

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, object]:
        return {
            "id": row["id"],
            "sender_key": row["sender_key"],
            "sender_name": row["sender_name"],
            "recipient_key": row["recipient_key"],
            "recipient_name": row["recipient_name"],
            "recipient_city": row["recipient_city"],
            "body": row["body"],
            "status": row["status"],
            "urgent": bool(row["urgent"]),
            "off_work": bool(row["off_work"]),
            "off_work_reason": row["off_work_reason"],
            "next_window_label": row["next_window_label"],
            "next_window_iso": row["next_window_iso"],
            "delivery_note": row["delivery_note"],
            "webhook_status": row["webhook_status"],
            "pc_notified": bool(row["pc_notified"]),
            "created_at": row["created_at"],
        }
