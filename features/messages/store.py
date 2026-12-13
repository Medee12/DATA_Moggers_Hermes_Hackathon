"""SQLite persistence for Golden Hour in-app messaging and clock-off holding."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from core.demo import TEAMS, Team
from features.messages.domain import (
    DEMO_NAMES,
    TEAMS_BY_KEY,
    format_local_moment,
    next_shift_start,
)


def default_db_path() -> Path:
    """Return the SQLite database path used by the messaging feature."""
    env_path = os.environ.get("GOLDEN_HOUR_DB", "").strip()
    if env_path:
        return Path(env_path)
    return Path(tempfile.gettempdir()) / "golden_hour_messages.sqlite3"


class MessageStore:
    """Thread-safe SQLite repository for employee clock status and messages."""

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
                    display_name TEXT NOT NULL DEFAULT '',
                    city TEXT NOT NULL DEFAULT '',
                    zone TEXT NOT NULL DEFAULT '',
                    start_hour INTEGER NOT NULL DEFAULT 9,
                    end_hour INTEGER NOT NULL DEFAULT 17,
                    clocked_off INTEGER NOT NULL DEFAULT 0,
                    clocked_in_override INTEGER NOT NULL DEFAULT 0,
                    next_shift_iso TEXT NOT NULL DEFAULT '',
                    next_shift_label TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS active_shifts (
                    team_key TEXT PRIMARY KEY,
                    clock_in_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS shift_overtime (
                    team_key TEXT NOT NULL,
                    work_date TEXT NOT NULL,
                    shift_id TEXT NOT NULL,
                    minutes INTEGER NOT NULL,
                    clock_out_at TEXT,
                    PRIMARY KEY (team_key, shift_id)
                );
                CREATE TABLE IF NOT EXISTS handoff_acknowledgments (
                    update_id INTEGER PRIMARY KEY,
                    acknowledged_by TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS shared_handoffs (
                    id INTEGER PRIMARY KEY,
                    sender_key TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    sender_city TEXT NOT NULL,
                    recipients_json TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    next_action TEXT NOT NULL,
                    report_summary TEXT NOT NULL DEFAULT '',
                    timestamp_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS factory_handoffs (
                    id TEXT PRIMARY KEY,
                    sender_key TEXT NOT NULL,
                    recipient_key TEXT NOT NULL,
                    report_date TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    acknowledged_by TEXT,
                    acknowledged_at TEXT,
                    UNIQUE (sender_key, report_date)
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
                    next_window_label TEXT NOT NULL,
                    next_window_iso TEXT NOT NULL,
                    delivery_note TEXT NOT NULL,
                    digest_batch_id TEXT NOT NULL DEFAULT '',
                    released_at TEXT NOT NULL DEFAULT '',
                    is_read INTEGER NOT NULL DEFAULT 0,
                    inbox_deleted INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_existing_schema(conn)
            overtime_columns = {row["name"] for row in conn.execute("PRAGMA table_info(shift_overtime)")}
            if "clock_out_at" not in overtime_columns:
                conn.execute("ALTER TABLE shift_overtime ADD COLUMN clock_out_at TEXT")

            count = conn.execute("SELECT COUNT(*) FROM employee_status").fetchone()[0]
            if count == 0:
                self._seed_default_employees(conn)

    def _migrate_existing_schema(self, conn: sqlite3.Connection) -> None:
        emp_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(employee_status)").fetchall()
        }
        for col_name, col_def in (
            ("display_name", "TEXT NOT NULL DEFAULT ''"),
            ("city", "TEXT NOT NULL DEFAULT ''"),
            ("zone", "TEXT NOT NULL DEFAULT ''"),
            ("start_hour", "INTEGER NOT NULL DEFAULT 9"),
            ("end_hour", "INTEGER NOT NULL DEFAULT 17"),
            ("clocked_in_override", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in emp_cols:
                conn.execute(f"ALTER TABLE employee_status ADD COLUMN {col_name} {col_def}")

        msg_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(messages)").fetchall()
        }
        for col_name, col_def in (
            ("digest_batch_id", "TEXT NOT NULL DEFAULT ''"),
            ("released_at", "TEXT NOT NULL DEFAULT ''"),
            ("is_read", "INTEGER NOT NULL DEFAULT 0"),
            ("inbox_deleted", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in msg_cols:
                conn.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")

        # Normalize any legacy statuses left over in an existing local database.
        conn.execute("UPDATE messages SET status = 'held' WHERE status = 'queued'")
        conn.execute("UPDATE messages SET status = 'delivered' WHERE status = 'immediate'")
        conn.execute("UPDATE messages SET status = 'digest' WHERE status = 'morning'")

        # Migrate legacy demo roster (london/Alex/Maya -> berlin/Luca/Sam) if present.
        existing_rows = conn.execute(
            "SELECT team_key, display_name, city, clocked_off, clocked_in_override FROM employee_status"
        ).fetchall()
        if existing_rows:
            existing_map = {str(r["team_key"]): r for r in existing_rows}
            needs_roster_sync = set(existing_map) != set(TEAMS_BY_KEY) or any(
                str(existing_map[t.key]["display_name"]) != DEMO_NAMES[t.key]
                or str(existing_map[t.key]["city"]) != t.city
                for t in TEAMS
                if t.key in existing_map
            )
            if needs_roster_sync:
                conn.execute(
                    "UPDATE messages SET sender_key = 'berlin', sender_name = 'Luca' WHERE sender_key = 'london'"
                )
                conn.execute(
                    "UPDATE messages SET recipient_key = 'berlin', recipient_name = 'Luca', recipient_city = 'Berlin' "
                    "WHERE recipient_key = 'london'"
                )
                conn.execute("UPDATE messages SET sender_name = 'Sam' WHERE sender_key = 'new_york' AND sender_name != 'Sam'")
                conn.execute(
                    "UPDATE messages SET recipient_name = 'Sam' WHERE recipient_key = 'new_york' AND recipient_name != 'Sam'"
                )
                now_utc = datetime.now(timezone.utc)
                conn.execute("DELETE FROM employee_status")
                for team in TEAMS:
                    prev = existing_map.get(team.key) or (existing_map.get("london") if team.key == "berlin" else None)
                    clocked_off = int(prev["clocked_off"]) if prev else 0
                    clocked_in_override = int(prev["clocked_in_override"]) if prev else 0
                    next_start = next_shift_start(team, now_utc)
                    conn.execute(
                        """
                        INSERT INTO employee_status (
                            team_key, display_name, city, zone, start_hour, end_hour,
                            clocked_off, clocked_in_override, next_shift_iso, next_shift_label, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            team.key,
                            DEMO_NAMES[team.key],
                            team.city,
                            team.zone,
                            team.start_hour,
                            team.end_hour,
                            clocked_off,
                            clocked_in_override,
                            next_start.isoformat(),
                            format_local_moment(next_start, team),
                            now_utc.isoformat(),
                        ),
                    )

    def _seed_default_employees(self, conn: sqlite3.Connection) -> None:
        now_utc = datetime.now(timezone.utc)
        for team in TEAMS:
            next_start = next_shift_start(team, now_utc)
            conn.execute(
                """
                INSERT INTO employee_status (
                    team_key, display_name, city, zone, start_hour, end_hour,
                    clocked_off, clocked_in_override, next_shift_iso, next_shift_label, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
                """,
                (
                    team.key,
                    DEMO_NAMES[team.key],
                    team.city,
                    team.zone,
                    team.start_hour,
                    team.end_hour,
                    next_start.isoformat(),
                    format_local_moment(next_start, team),
                    now_utc.isoformat(),
                ),
            )

    def get_team_directory(self) -> list[Team]:
        """Return Team schedule objects stored in SQLite (preserving insertion order)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM employee_status ORDER BY rowid ASC"
            ).fetchall()
        teams: list[Team] = []
        for row in rows:
            key = str(row["team_key"])
            fallback = TEAMS_BY_KEY.get(key)
            city = str(row["city"]) or (fallback.city if fallback else key.title())
            zone = str(row["zone"]) or (fallback.zone if fallback else "UTC")
            start_hour = int(row["start_hour"]) if row["zone"] else (fallback.start_hour if fallback else 9)
            end_hour = int(row["end_hour"]) if row["zone"] else (fallback.end_hour if fallback else 17)
            teams.append(Team(key, city, zone, start_hour, end_hour))
        return teams or list(TEAMS)

    def get_team_names(self) -> dict[str, str]:
        """Return mapping from team_key to display name."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT team_key, display_name FROM employee_status ORDER BY rowid ASC"
            ).fetchall()
        names = {}
        for row in rows:
            key = str(row["team_key"])
            names[key] = str(row["display_name"]) or DEMO_NAMES.get(key, key.title())
        return names or dict(DEMO_NAMES)

    def get_employee_statuses(self) -> dict[str, dict[str, object]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM employee_status ORDER BY rowid ASC").fetchall()
        return {
            row["team_key"]: {
                "team_key": row["team_key"],
                "name": row["display_name"] or DEMO_NAMES.get(row["team_key"], row["team_key"]),
                "city": row["city"] or (TEAMS_BY_KEY[row["team_key"]].city if row["team_key"] in TEAMS_BY_KEY else ""),
                "clocked_off": bool(row["clocked_off"]),
                "clocked_in_override": bool(row["clocked_in_override"]),
                "next_shift_iso": row["next_shift_iso"],
                "next_shift_label": row["next_shift_label"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        }

    def upsert_employee(
        self,
        team: Team,
        display_name: str,
        clocked_off: bool = False,
        clocked_in_override: bool = False,
        reference_moment: datetime | None = None,
    ) -> None:
        now = reference_moment or datetime.now(timezone.utc)
        next_start = next_shift_start(team, now)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO employee_status (
                    team_key, display_name, city, zone, start_hour, end_hour,
                    clocked_off, clocked_in_override, next_shift_iso, next_shift_label, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_key) DO UPDATE SET
                    display_name = excluded.display_name,
                    city = excluded.city,
                    zone = excluded.zone,
                    start_hour = excluded.start_hour,
                    end_hour = excluded.end_hour,
                    clocked_off = excluded.clocked_off,
                    clocked_in_override = excluded.clocked_in_override,
                    next_shift_iso = excluded.next_shift_iso,
                    next_shift_label = excluded.next_shift_label,
                    updated_at = excluded.updated_at
                """,
                (
                    team.key,
                    display_name,
                    team.city,
                    team.zone,
                    team.start_hour,
                    team.end_hour,
                    1 if clocked_off else 0,
                    1 if clocked_in_override else 0,
                    next_start.isoformat(),
                    format_local_moment(next_start, team),
                    now.isoformat(),
                ),
            )

    def replace_employees(
        self,
        employees: list[tuple[Team, str, bool]],
        reference_moment: datetime | None = None,
    ) -> None:
        """Replace employee roster in SQLite."""
        with self._connect() as conn:
            conn.execute("DELETE FROM employee_status")
        for team, name, clocked_off in employees:
            self.upsert_employee(team, name, clocked_off=clocked_off, reference_moment=reference_moment)

    def is_clocked_off(self, team_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT clocked_off FROM employee_status WHERE team_key = ?",
                (team_key,),
            ).fetchone()
        return bool(row and row["clocked_off"])

    def is_clocked_in_override(self, team_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT clocked_in_override FROM employee_status WHERE team_key = ?",
                (team_key,),
            ).fetchone()
        return bool(row and row["clocked_in_override"])

    def set_clocked_off(
        self,
        team_key: str,
        clocked_off: bool,
        reference_moment: datetime | None = None,
        clocked_in_override: bool = False,
    ) -> None:
        now = reference_moment or datetime.now(timezone.utc)
        teams_map = {t.key: t for t in self.get_team_directory()}
        names_map = self.get_team_names()
        team = teams_map[team_key]
        next_start = next_shift_start(team, now)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO employee_status (
                    team_key, display_name, city, zone, start_hour, end_hour,
                    clocked_off, clocked_in_override, next_shift_iso, next_shift_label, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_key) DO UPDATE SET
                    clocked_off = excluded.clocked_off,
                    clocked_in_override = excluded.clocked_in_override,
                    next_shift_iso = excluded.next_shift_iso,
                    next_shift_label = excluded.next_shift_label,
                    updated_at = excluded.updated_at
                """,
                (
                    team_key,
                    names_map.get(team_key, team_key.title()),
                    team.city,
                    team.zone,
                    team.start_hour,
                    team.end_hour,
                    1 if clocked_off else 0,
                    1 if clocked_in_override else 0,
                    next_start.isoformat(),
                    format_local_moment(next_start, team),
                    now.isoformat(),
                ),
            )

    def clear_all_clock_offs(self, reference_moment: datetime | None = None) -> None:
        for team in self.get_team_directory():
            self.set_clocked_off(team.key, False, reference_moment=reference_moment, clocked_in_override=False)

    def add_message(self, msg: dict[str, object]) -> None:
        with self._connect() as conn:
            self._insert_message(conn, msg)

    @staticmethod
    def _insert_message(conn: sqlite3.Connection, msg: dict[str, object]) -> None:
        now_iso = msg.get("created_at") or datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT OR REPLACE INTO messages (
                id, sender_key, sender_name, recipient_key, recipient_name,
                recipient_city, body, status, urgent, off_work,
                next_window_label, next_window_iso, delivery_note,
                digest_batch_id, released_at, is_read, inbox_deleted, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                str(msg["next_window_label"]),
                str(msg["next_window_iso"]),
                str(msg["delivery_note"]),
                str(msg.get("digest_batch_id", "")),
                str(msg.get("released_at", "")),
                1 if msg.get("is_read") else 0,
                1 if msg.get("inbox_deleted") else 0,
                now_iso,
            ),
        )

    def list_messages(
        self,
        status: str | None = None,
        recipient_key: str | None = None,
        sender_key: str | None = None,
        newest_first: bool = False,
    ) -> list[dict[str, object]]:
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if recipient_key is not None:
            clauses.append("recipient_key = ?")
            params.append(recipient_key)
        if sender_key is not None:
            clauses.append("sender_key = ?")
            params.append(sender_key)

        query = "SELECT * FROM messages"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        order = "DESC" if newest_first else "ASC"
        query += f" ORDER BY created_at {order}, rowid {order}"

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def list_inbox(self, recipient_key: str) -> list[dict[str, object]]:
        """Return visible delivered and digest messages for the recipient (never held or deleted)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM messages
                WHERE recipient_key = ? AND status IN ('delivered', 'digest') AND inbox_deleted = 0
                ORDER BY created_at DESC, rowid DESC
                """,
                (recipient_key,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def set_message_read(self, message_id: str, recipient_key: str, is_read: bool) -> dict[str, object]:
        """Mark an inbox message as read or unread for its recipient."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE messages
                SET is_read = ?
                WHERE id = ? AND recipient_key = ? AND status IN ('delivered', 'digest') AND inbox_deleted = 0
                """,
                (1 if is_read else 0, message_id, recipient_key),
            )
            if cur.rowcount == 0:
                raise ValueError("Message not found in your inbox.")
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return self._row_to_dict(row)

    def delete_inbox_message(self, message_id: str, recipient_key: str) -> None:
        """Remove a message from the recipient's inbox."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE messages
                SET inbox_deleted = 1
                WHERE id = ? AND recipient_key = ? AND status IN ('delivered', 'digest') AND inbox_deleted = 0
                """,
                (message_id, recipient_key),
            )
            if cur.rowcount == 0:
                raise ValueError("Message not found in your inbox.")

    def list_sent(self, sender_key: str) -> list[dict[str, object]]:
        """Return messages sent by the given user, newest first."""
        return self.list_messages(sender_key=sender_key, newest_first=True)

    def release_held_messages(self, recipient_key: str | None = None, *, moment: datetime | None = None) -> list[dict[str, object]]:
        """Release all held messages for a recipient into their inbox as a Morning Digest."""
        to_release = self.list_messages(status="held", recipient_key=recipient_key)
        if not to_release:
            return []

        batch_id = uuid4().hex[:8]
        released_at = (moment or datetime.now(timezone.utc)).isoformat()

        with self._connect() as conn:
            for msg in to_release:
                note = "Delivered in Morning Digest upon clock-in."
                conn.execute(
                    """
                    UPDATE messages
                    SET status = 'digest',
                        delivery_note = ?,
                        digest_batch_id = ?,
                        released_at = ?
                    WHERE id = ? AND status = 'held'
                    """,
                    (note, batch_id, released_at, str(msg["id"])),
                )
                msg["status"] = "digest"
                msg["delivery_note"] = note
                msg["digest_batch_id"] = batch_id
                msg["released_at"] = released_at

        return to_release

    def start_shift(self, team_key: str, clock_in_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO active_shifts (team_key, clock_in_at) VALUES (?, ?)",
                (team_key, clock_in_at),
            )

    def get_active_shift(self, team_key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT clock_in_at FROM active_shifts WHERE team_key = ?", (team_key,)
            ).fetchone()
        return row["clock_in_at"] if row else None

    def save_overtime(
        self, team_key: str, work_date: str, shift_id: str, minutes: int,
        clock_out_at: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO shift_overtime (team_key, work_date, shift_id, minutes, clock_out_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(team_key, shift_id)
                   DO UPDATE SET work_date = excluded.work_date, minutes = excluded.minutes,
                                 clock_out_at = COALESCE(excluded.clock_out_at, shift_overtime.clock_out_at)""",
                (team_key, work_date, shift_id, minutes, clock_out_at),
            )
            conn.execute("DELETE FROM active_shifts WHERE team_key = ?", (team_key,))

    def get_overtime(self, team_key: str, work_date: str) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT SUM(minutes) AS total FROM shift_overtime WHERE team_key = ? AND work_date = ?",
                (team_key, work_date),
            ).fetchone()
        return int(row["total"]) if row["total"] is not None else None

    def overtime_history(self, team_key: str, through_date: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT work_date, shift_id, minutes, clock_out_at
                   FROM shift_overtime
                   WHERE team_key = ? AND work_date <= ?
                   ORDER BY work_date DESC, shift_id""",
                (team_key, through_date),
            ).fetchall()
        return [dict(row) for row in rows]

    def acknowledge_update(self, update_id: int, name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO handoff_acknowledgments (update_id, acknowledged_by) VALUES (?, ?)",
                (update_id, name),
            )

    def handoff_acknowledgments(self) -> dict[int, str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT update_id, acknowledged_by FROM handoff_acknowledgments"
            ).fetchall()
        return {row["update_id"]: row["acknowledged_by"] for row in rows}

    def add_shared_handoff(
        self,
        *,
        sender_key: str,
        sender_name: str,
        sender_city: str,
        recipient_keys: list[str],
        fact: str,
        next_action: str,
        report_summary: str,
        timestamp_utc: datetime,
    ) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 999) AS max_id FROM shared_handoffs").fetchone()
            next_id = max(1000, int(row["max_id"]) + 1)
            conn.execute(
                """
                INSERT INTO shared_handoffs (
                    id, sender_key, sender_name, sender_city, recipients_json,
                    fact, next_action, report_summary, timestamp_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_id,
                    sender_key,
                    sender_name,
                    sender_city,
                    json.dumps(list(recipient_keys)),
                    fact,
                    next_action,
                    report_summary,
                    timestamp_utc.astimezone(timezone.utc).isoformat(),
                ),
            )
        return next_id

    def list_shared_handoffs(self) -> list[dict[str, object]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM shared_handoffs ORDER BY timestamp_utc DESC, id DESC"
            ).fetchall()
        results: list[dict[str, object]] = []
        for row in rows:
            ts = datetime.fromisoformat(row["timestamp_utc"]).astimezone(timezone.utc)
            try:
                recips = json.loads(row["recipients_json"] or "[]")
            except json.JSONDecodeError:
                recips = []
            results.append({
                "id": int(row["id"]),
                "sender_key": str(row["sender_key"]),
                "owner": str(row["sender_name"]),
                "owner_city": str(row["sender_city"]),
                "recipient_keys": [str(k) for k in recips],
                "fact": str(row["fact"]),
                "next_action": str(row["next_action"]),
                "report_summary": str(row["report_summary"]),
                "timestamp": ts,
                "timestamp_iso": ts.isoformat(),
                "is_shared": True,
            })
        return results

    def send_factory_handoff(self, msg: dict, report: dict, sent_at: str) -> bool:
        """Save the report and its ordinary message together, once per sender/day."""
        with self._connect() as conn:
            inserted = conn.execute(
                """INSERT OR IGNORE INTO factory_handoffs
                   (id, sender_key, recipient_key, report_date, report_json, sent_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (msg["id"], msg["sender_key"], msg["recipient_key"],
                 report["date"], json.dumps(report), sent_at),
            ).rowcount
            if inserted:
                self._insert_message(conn, {**msg, "created_at": sent_at})
        return bool(inserted)

    def factory_handoffs(self, team_key: str) -> list[dict]:
        """Return this company's sent/received handoffs and their delivery state."""
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT h.*, m.status, m.sender_name, m.recipient_name
                   FROM factory_handoffs h JOIN messages m ON m.id = h.id
                   WHERE h.sender_key = ? OR h.recipient_key = ?
                   ORDER BY h.sent_at DESC""",
                (team_key, team_key),
            ).fetchall()
        return [{**dict(row), "report": json.loads(row["report_json"])} for row in rows]

    def acknowledge_factory_handoff(
        self, handoff_id: str, recipient_key: str, name: str, now: str,
    ) -> bool:
        """Only the recipient can acknowledge a delivered handoff, once."""
        with self._connect() as conn:
            updated = conn.execute(
                """UPDATE factory_handoffs
                   SET acknowledged_by = COALESCE(acknowledged_by, ?),
                       acknowledged_at = COALESCE(acknowledged_at, ?)
                   WHERE id = ? AND recipient_key = ?
                     AND julianday(sent_at) <= julianday(?)
                     AND EXISTS (SELECT 1 FROM messages m
                                 WHERE m.id = factory_handoffs.id
                                   AND m.status IN ('delivered', 'digest'))""",
                (name, now, handoff_id, recipient_key, now),
            ).rowcount
        return bool(updated)

    def reset_report(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE id IN (SELECT id FROM factory_handoffs)")
            conn.execute("DELETE FROM factory_handoffs")
            conn.execute("DELETE FROM active_shifts")
            conn.execute("DELETE FROM shift_overtime")
            conn.execute("DELETE FROM handoff_acknowledgments")
            conn.execute("DELETE FROM shared_handoffs")

    def reset_messages(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM factory_handoffs")
            conn.execute("DELETE FROM active_shifts")
            conn.execute("DELETE FROM messages")
            conn.execute("DELETE FROM employee_status")
            self._seed_default_employees(conn)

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
            "next_window_label": row["next_window_label"],
            "next_window_iso": row["next_window_iso"],
            "delivery_note": row["delivery_note"],
            "digest_batch_id": row["digest_batch_id"],
            "released_at": row["released_at"],
            "is_read": bool(row["is_read"]),
            "inbox_deleted": bool(row["inbox_deleted"]),
            "created_at": row["created_at"],
        }
