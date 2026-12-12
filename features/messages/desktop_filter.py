"""Windows PC desktop notification daemon backed by Golden Hour's shared SQLite state.

Coordinates with the Flask app via MessageStore (SQLite):
  - Employee clock-off status & next shift start are persisted in SQLite.
  - Clocked-off recipients suppress routine PC alerts until shift start or resume.
  - Senders get an off-work delay warning with a "Mark as Urgent (Break-Glass)"
    override that fires both a Windows PC notification and Teams Workflows webhook.
  - Queued routine messages are released together as a shift-start digest via
    both Windows desktop notification and Teams Workflows webhook.

Note on Windows API limits: unpackaged Python scripts cannot intercept or
dismiss native Microsoft Teams app toasts (Windows UserNotificationListener
returns AccessStatus.Denied without MSIX package identity). This daemon manages
Golden Hour desktop alerts using System.Windows.Forms.NotifyIcon.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable
from uuid import uuid4

from core.demo import TEAMS, get_snapshot
from features.messages.domain import (
    DEMO_NAMES,
    TEAMS_BY_KEY,
    evaluate_teams_send,
    format_local_moment,
    is_on_shift,
    next_shift_start,
    resolve_pending_teams,
)
from features.messages.store import MessageStore, default_db_path, post_teams_webhook


def send_windows_notification(title: str, message: str, urgent: bool = False,
                              duration_ms: int = 4000) -> bool:
    """Show a native Windows notification via System.Windows.Forms.NotifyIcon."""
    if sys.platform != "win32":
        return False

    icon_name = "Warning" if urgent else "Info"
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip($args[2], $args[0], $args[1], "
        f"[System.Windows.Forms.ToolTipIcon]::{icon_name}); "
        "Start-Sleep -Milliseconds 1200; "
        "$n.Dispose()"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script, title, message, str(duration_ms)],
        capture_output=True,
        text=True,
        creationflags=creationflags,
        check=False,
    )
    return result.returncode == 0


@dataclass
class DesktopFilterState:
    """SQLite-backed state and notification scheduler for the desktop daemon."""

    store: MessageStore = field(default_factory=lambda: MessageStore(default_db_path()))
    notify_fn: Callable[[str, str, bool], bool] = send_windows_notification
    webhook_fn: Callable[[str, str, str], tuple[bool, str]] = post_teams_webhook

    def set_webhook_url(self, url: str) -> None:
        self.store.set_webhook_url(url)

    def get_webhook_url(self) -> str:
        return self.store.get_webhook_url()

    def is_clocked_off(self, team_key: str) -> bool:
        return self.store.is_clocked_off(team_key)

    def set_clocked_off(self, team_key: str, clocked_off: bool,
                        now: datetime | None = None) -> list[dict[str, object]]:
        self.store.set_clocked_off(team_key, clocked_off, reference_moment=now)
        if not clocked_off:
            return self.tick(now or datetime.now(timezone.utc), resumed_key=team_key)
        return []

    def submit_message(self, sender_key: str, recipient_key: str, body: str,
                       now: datetime) -> dict[str, object]:
        """Evaluate an outgoing message against SQLite clock-off state and schedule."""
        result = evaluate_teams_send(
            sender_key,
            recipient_key,
            body,
            now,
            uuid4().hex[:8],
            recipient_clocked_out=self.store.is_clocked_off(recipient_key),
        )
        if result["action"] == "deliver_now":
            msg = result["message"]
            self._deliver_immediate(msg)
        return result

    def confirm_off_hours(self, pending: dict[str, object], is_urgent: bool) -> dict[str, object]:
        """Hold routine messages in SQLite or fire Break-Glass urgent override."""
        msg = resolve_pending_teams(pending, is_urgent=is_urgent)
        if is_urgent:
            self._deliver_immediate(msg)
        else:
            self.store.add_message(msg, webhook_status="Held in SQLite until shift start", pc_notified=False)
        return msg

    def tick(self, now: datetime, force_release: bool = False,
             resumed_key: str | None = None) -> list[dict[str, object]]:
        """Release due digests and pop Windows notifications for pending alerts."""
        released = self.store.release_queued_messages(
            now=now,
            recipient_key=resumed_key,
            force_release=force_release,
            webhook_fn=self.webhook_fn,
        )
        self.flush_pc_notifications()
        return released

    def flush_pc_notifications(self) -> int:
        """Notify Windows once for any immediate or morning-digest SQLite items."""
        pending = self.store.list_pending_pc_notifications()
        if not pending:
            return 0

        immediate_items = [m for m in pending if m["status"] == "immediate"]
        morning_items = [m for m in pending if m["status"] == "morning"]
        notified_ids: list[str] = []

        for msg in immediate_items:
            is_urgent = bool(msg.get("urgent"))
            prefix = "URGENT Break-Glass" if is_urgent else "Teams"
            self.notify_fn(
                f"{prefix} · {msg['sender_name']} → {msg['recipient_name']}",
                str(msg["body"]),
                is_urgent,
            )
            notified_ids.append(str(msg["id"]))

        if morning_items:
            lines = [
                f"{m['sender_name']} → {m['recipient_name']}: {m['body']}"
                for m in morning_items
            ]
            summary = "\n".join(lines[:3])
            if len(morning_items) > 3:
                summary += f"\n(+{len(morning_items) - 3} more)"
            self.notify_fn(
                f"Golden Hour Shift-Start Digest ({len(morning_items)} delivered)",
                summary,
                False,
            )
            notified_ids.extend(str(m["id"]) for m in morning_items)

        self.store.mark_pc_notified(notified_ids)
        return len(notified_ids)

    def queued(self) -> list[dict[str, object]]:
        return self.store.list_messages(status="queued")

    def immediate(self) -> list[dict[str, object]]:
        return self.store.list_messages(status="immediate")

    def morning(self) -> list[dict[str, object]]:
        return self.store.list_messages(status="morning")

    def _deliver_immediate(self, msg: dict[str, object]) -> None:
        webhook_url = self.store.get_webhook_url()
        webhook_status = ""
        if webhook_url:
            prefix = "URGENT BREAK-GLASS" if msg.get("urgent") else "Teams"
            ok, status_text = self.webhook_fn(
                webhook_url,
                f"{prefix} · {msg['sender_name']} -> {msg['recipient_name']}",
                str(msg["body"]),
            )
            webhook_status = status_text if ok else f"Webhook skipped: {status_text}"

        self.store.add_message(msg, webhook_status=webhook_status, pc_notified=False)
        self.flush_pc_notifications()


class DesktopFilterApp:
    """Monochrome Tkinter desktop daemon connected to Golden Hour's SQLite store."""

    def __init__(self, root: tk.Tk, db_path: str | Path | None = None,
                 demo_mode: bool = True, webhook_url: str = "") -> None:
        self.root = root
        self.root.title("Golden Hour · PC & Teams Notification Daemon")
        self.root.geometry("860x660")
        self.root.configure(bg="#f7f7f7")

        store = MessageStore(db_path)
        if webhook_url.strip():
            store.set_webhook_url(webhook_url)

        self.state = DesktopFilterState(
            store=store,
            notify_fn=lambda t, b, u: self._run_async(send_windows_notification, t, b, u),
            webhook_fn=lambda url, t, b: self._run_async(post_teams_webhook, url, t, b),
        )
        self.clock_mode = tk.StringVar(value="demo_after_hours" if demo_mode else "live")
        self.sender_var = tk.StringVar(value="Luca (Berlin)")
        self.recipient_var = tk.StringVar(value="Ana (Cluj-Napoca)")
        self.clocked_off_var = tk.BooleanVar(value=store.is_clocked_off("cluj"))
        self.webhook_var = tk.StringVar(value=store.get_webhook_url())
        self._label_to_key = {f"{DEMO_NAMES[t.key]} ({t.city})": t.key for t in TEAMS}

        self._build_ui()
        self._refresh_views()
        self._schedule_tick()

    def current_moment(self) -> datetime:
        mode = self.clock_mode.get()
        if mode == "demo_after_hours":
            return get_snapshot("overtime")  # Wed 17:20 EET
        if mode == "demo_morning":
            return datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)  # Thu 09:00 EET
        return datetime.now().astimezone()

    def _build_ui(self) -> None:
        pad = {"padx": 14, "pady": 8}
        header = tk.Frame(self.root, bg="#1b1b1b", padx=16, pady=12)
        header.pack(fill="x")
        tk.Label(
            header, text="Golden Hour · Hybrid SQLite & Windows Notification Daemon",
            bg="#1b1b1b", fg="#ffffff", font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w")
        self.clock_label = tk.Label(
            header, text="", bg="#1b1b1b", fg="#d1d1d1", font=("Segoe UI", 9)
        )
        self.clock_label.pack(anchor="w", pady=(2, 0))

        controls = tk.Frame(self.root, bg="#f7f7f7", padx=14, pady=8)
        controls.pack(fill="x")
        tk.Label(controls, text="Clock:", bg="#f7f7f7", font=("Segoe UI", 9, "bold")).pack(side="left")
        for label, val in (
            ("Live PC clock", "live"),
            ("Demo off-hours (17:20 EET)", "demo_after_hours"),
            ("Demo morning (Thu 09:00 EET)", "demo_morning"),
        ):
            tk.Radiobutton(
                controls, text=label, value=val, variable=self.clock_mode,
                command=self._on_clock_change, bg="#f7f7f7",
            ).pack(side="left", padx=(8, 4))

        composer = tk.LabelFrame(
            self.root, text="Send message (reads shared SQLite clock-off state)",
            bg="#ffffff", padx=12, pady=10, font=("Segoe UI", 10, "bold"),
        )
        composer.pack(fill="x", **pad)

        row1 = tk.Frame(composer, bg="#ffffff")
        row1.pack(fill="x", pady=(0, 8))
        labels = list(self._label_to_key.keys())

        tk.Label(row1, text="From:", bg="#ffffff").pack(side="left")
        ttk.Combobox(row1, textvariable=self.sender_var, values=labels,
                     state="readonly", width=20).pack(side="left", padx=(6, 12))
        tk.Label(row1, text="To:", bg="#ffffff").pack(side="left")
        recipient_box = ttk.Combobox(row1, textvariable=self.recipient_var, values=labels,
                                     state="readonly", width=20)
        recipient_box.pack(side="left", padx=(6, 12))
        recipient_box.bind("<<ComboboxSelected>>", lambda _e: self._on_recipient_change())

        tk.Checkbutton(
            row1, text="Clocked off work", variable=self.clocked_off_var,
            command=self._on_clocked_off_toggle, bg="#ffffff",
        ).pack(side="left", padx=(4, 8))

        self.status_badge = tk.Label(row1, text="", bg="#eaeaea", fg="#1b1b1b", padx=8, pady=3)
        self.status_badge.pack(side="right")

        row2 = tk.Frame(composer, bg="#ffffff")
        row2.pack(fill="x", pady=(0, 8))
        self.body_entry = tk.Entry(row2, font=("Segoe UI", 10))
        self.body_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.body_entry.insert(0, "Can you review the deployment notes?")
        tk.Button(
            row2, text="Send message", command=self._on_send,
            bg="#1b1b1b", fg="#ffffff", padx=14, pady=5, relief="flat",
        ).pack(side="left", padx=(8, 0))

        webhook_row = tk.Frame(composer, bg="#ffffff")
        webhook_row.pack(fill="x")
        tk.Label(webhook_row, text="Teams Workflows Webhook URL:", bg="#ffffff",
                 fg="#585858", font=("Segoe UI", 8)).pack(side="left")
        tk.Entry(webhook_row, textvariable=self.webhook_var, font=("Segoe UI", 8)).pack(
            side="left", fill="x", expand=True, padx=(6, 8)
        )
        tk.Button(
            webhook_row, text="Save URL", command=self._on_save_webhook,
            bg="#eaeaea", fg="#1b1b1b", padx=10, pady=2, relief="flat",
        ).pack(side="right")

        panels = tk.Frame(self.root, bg="#f7f7f7")
        panels.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.queued_box = self._make_panel(panels, "Queued in SQLite (Silenced)")
        self.immediate_box = self._make_panel(panels, "Immediate / Break-Glass Alerts")
        self.morning_box = self._make_panel(panels, "Shift-Start Digest (Delivered)")

    def _make_panel(self, parent: tk.Frame, title: str) -> tk.Listbox:
        frame = tk.LabelFrame(parent, text=title, bg="#ffffff", padx=8, pady=8,
                              font=("Segoe UI", 9, "bold"))
        frame.pack(side="left", fill="both", expand=True, padx=4)
        listbox = tk.Listbox(frame, bg="#f7f7f7", fg="#1b1b1b", borderwidth=0,
                             highlightthickness=0, font=("Segoe UI", 9))
        listbox.pack(fill="both", expand=True)
        return listbox

    def _on_save_webhook(self) -> None:
        self.state.set_webhook_url(self.webhook_var.get())
        self._refresh_views()

    def _on_clock_change(self) -> None:
        now = self.current_moment()
        if self.clock_mode.get() == "demo_morning":
            self.state.store.clear_all_clock_offs(reference_moment=now)
            self.state.tick(now, force_release=True)
        else:
            self.state.tick(now)
        self._refresh_views()

    def _on_recipient_change(self) -> None:
        recipient_key = self._label_to_key[self.recipient_var.get()]
        self.clocked_off_var.set(self.state.is_clocked_off(recipient_key))
        self._refresh_views()

    def _on_clocked_off_toggle(self) -> None:
        recipient_key = self._label_to_key[self.recipient_var.get()]
        self.state.set_clocked_off(
            recipient_key, self.clocked_off_var.get(), now=self.current_moment()
        )
        self._refresh_views()

    def _on_send(self) -> None:
        self.state.set_webhook_url(self.webhook_var.get())
        sender_key = self._label_to_key[self.sender_var.get()]
        recipient_key = self._label_to_key[self.recipient_var.get()]
        body = self.body_entry.get()
        now = self.current_moment()

        try:
            result = self.state.submit_message(sender_key, recipient_key, body, now)
        except ValueError as exc:
            messagebox.showwarning("Golden Hour", str(exc), parent=self.root)
            return

        if result["action"] == "ask_urgency":
            pending = result["pending"]
            is_urgent = messagebox.askyesnocancel(
                f"{pending['recipient_name']} is clocked off",
                (
                    f"{pending['recipient_name']} ({pending['recipient_city']}) is at "
                    f"{pending['recipient_local_clock']} ({pending['off_work_reason']}).\n\n"
                    f"Message: \"{pending['body']}\"\n\n"
                    f"Routine messages are held in SQLite until {pending['next_window_label']}.\n\n"
                    "• Yes = Mark as Urgent (Break-Glass — notify PC & Teams now)\n"
                    f"• No = Hold silently until {pending['next_window_label']}\n"
                    "• Cancel = Do not send"
                ),
                parent=self.root,
            )
            if is_urgent is None:
                return
            self.state.confirm_off_hours(pending, is_urgent=bool(is_urgent))

        self.body_entry.delete(0, tk.END)
        self._refresh_views()

    def _refresh_views(self) -> None:
        now = self.current_moment()
        recipient_key = self._label_to_key[self.recipient_var.get()]
        recipient = TEAMS_BY_KEY[recipient_key]
        clocked_off = self.state.is_clocked_off(recipient_key)
        self.clocked_off_var.set(clocked_off)

        on_shift = is_on_shift(recipient, now) and not clocked_off
        next_win = format_local_moment(next_shift_start(recipient, now), recipient)
        cluj_label = format_local_moment(now, TEAMS_BY_KEY["cluj"])

        self.clock_label.config(
            text=f"Cluj: {cluj_label}  ·  SQLite: {self.state.store.db_path}"
        )
        state_text = (
            "On shift"
            if on_shift
            else f"{'Clocked off' if clocked_off else 'Off work'} · Next: {next_win}"
        )
        self.status_badge.config(text=f"{DEMO_NAMES[recipient_key]}: {state_text}")

        self._fill_listbox(
            self.queued_box, self.state.queued(),
            lambda m: f"{m['sender_name']} → {m['recipient_name']}: {m['body']} ({m['next_window_label']})",
        )
        self._fill_listbox(
            self.immediate_box, self.state.immediate(),
            lambda m: f"{'[BREAK-GLASS] ' if m.get('urgent') else ''}{m['sender_name']} → {m['recipient_name']}: {m['body']}",
        )
        self._fill_listbox(
            self.morning_box, self.state.morning(),
            lambda m: f"{m['sender_name']} → {m['recipient_name']}: {m['body']}",
        )

    @staticmethod
    def _run_async(fn: Callable[..., object], *args: object) -> bool:
        threading.Thread(target=fn, args=args, daemon=True).start()
        return True

    @staticmethod
    def _fill_listbox(box: tk.Listbox, items: list[dict[str, object]],
                      formatter: Callable[[dict[str, object]], str]) -> None:
        box.delete(0, tk.END)
        for item in items:
            box.insert(tk.END, formatter(item))

    def _schedule_tick(self) -> None:
        self.state.tick(self.current_moment())
        self._refresh_views()
        self.root.after(2000, self._schedule_tick)


def main() -> None:
    parser = argparse.ArgumentParser(description="Golden Hour SQLite + Windows notification daemon")
    parser.add_argument("--live", action="store_true", help="Start with live PC clock instead of demo off-hours")
    parser.add_argument("--db", default="", help="Path to shared SQLite file")
    parser.add_argument("--webhook", default=os.environ.get("GOLDEN_HOUR_TEAMS_WEBHOOK", ""),
                        help="Optional Microsoft Teams Workflows Webhook URL")
    args = parser.parse_args()

    root = tk.Tk()
    DesktopFilterApp(root, db_path=args.db or None, demo_mode=not args.live, webhook_url=args.webhook)
    root.mainloop()


if __name__ == "__main__":
    main()
