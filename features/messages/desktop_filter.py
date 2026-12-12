"""Windows PC desktop notification filter for Golden Hour.

Runs a local desktop filter + background scheduler that checks a recipient's
local work schedule before firing Windows notifications:
  - On shift: fires a Windows notification immediately.
  - Off work: prompts the sender ("Is this message urgent?").
    - Urgent: fires a Windows notification immediately.
    - Routine: holds the message silently until the start of the recipient's
      next work window, then releases queued items together in one notification.

Optionally forwards delivered messages to a Microsoft Teams Workflow/Webhook URL.

Note on Windows API limits: unpackaged scripts cannot intercept/suppress
notifications from the native Microsoft Teams client via UserNotificationListener
(Windows returns AccessStatus.Denied without MSIX package identity). This daemon
uses System.Windows.Forms.NotifyIcon for native Windows desktop alerts.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable
import urllib.error
import urllib.request
from uuid import uuid4

from core.demo import TEAMS, get_snapshot
from features.messages.domain import (
    DEMO_NAMES,
    TEAMS_BY_KEY,
    evaluate_teams_send,
    format_local_moment,
    is_on_shift,
    next_shift_start,
    release_custom_morning_messages,
    resolve_pending_teams,
)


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


def post_teams_webhook(webhook_url: str, title: str, message: str) -> tuple[bool, str]:
    """Post a delivered message to a Microsoft Teams Workflow/Incoming Webhook."""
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
                return True, "Posted to Microsoft Teams webhook."
            return False, f"Teams webhook returned HTTP {resp.status}."
    except (urllib.error.URLError, ValueError) as exc:
        return False, f"Teams webhook error: {exc}"


@dataclass
class DesktopFilterState:
    """In-memory state and scheduler logic for the desktop notification filter."""

    messages: list[dict[str, object]] = field(default_factory=list)
    notify_fn: Callable[[str, str, bool], bool] = send_windows_notification
    webhook_fn: Callable[[str, str, str], tuple[bool, str]] = post_teams_webhook
    webhook_url: str = ""

    def submit_message(self, sender_key: str, recipient_key: str, body: str,
                       now: datetime) -> dict[str, object]:
        """Evaluate an outgoing Teams message against the receiver's schedule."""
        result = evaluate_teams_send(sender_key, recipient_key, body, now, uuid4().hex[:8])
        if result["action"] == "deliver_now":
            msg = result["message"]
            self.messages.append(msg)
            self._dispatch_alert(
                title=f"Teams · {msg['sender_name']} → {msg['recipient_name']}",
                body=str(msg["body"]),
                urgent=False,
            )
        return result

    def confirm_off_hours(self, pending: dict[str, object], is_urgent: bool) -> dict[str, object]:
        """Finalize an off-hours Teams message after sender urgency confirmation."""
        msg = resolve_pending_teams(pending, is_urgent=is_urgent)
        self.messages.append(msg)
        if is_urgent:
            self._dispatch_alert(
                title=f"URGENT Teams · {msg['sender_name']} → {msg['recipient_name']}",
                body=str(msg["body"]),
                urgent=True,
            )
        return msg

    def tick(self, now: datetime, force_release: bool = False) -> list[dict[str, object]]:
        """Check queued messages and notify once their next work window starts."""
        before_queued = {m["id"] for m in self.messages if m.get("status") == "queued"}
        self.messages = release_custom_morning_messages(
            self.messages, now=now, force_release=force_release
        )
        newly_released = [
            m for m in self.messages
            if m["id"] in before_queued and m.get("status") == "morning"
        ]
        if newly_released:
            lines = [f"{m['sender_name']} → {m['recipient_name']}: {m['body']}"
                     for m in newly_released]
            summary = "\n".join(lines[:3])
            if len(newly_released) > 3:
                summary += f"\n(+{len(newly_released) - 3} more)"
            self._dispatch_alert(
                title=f"Golden Hour Morning Batch ({len(newly_released)} delivered)",
                body=summary,
                urgent=False,
            )
        return newly_released

    def queued(self) -> list[dict[str, object]]:
        return [m for m in self.messages if m.get("status") == "queued"]

    def immediate(self) -> list[dict[str, object]]:
        return [m for m in self.messages if m.get("status") == "immediate"]

    def morning(self) -> list[dict[str, object]]:
        return [m for m in self.messages if m.get("status") == "morning"]

    def _dispatch_alert(self, title: str, body: str, urgent: bool) -> None:
        self.notify_fn(title, body, urgent)
        if self.webhook_url.strip():
            self.webhook_fn(self.webhook_url, title, body)


class DesktopFilterApp:
    """Monochrome Tkinter desktop interface for the Windows notification filter."""

    def __init__(self, root: tk.Tk, demo_mode: bool = True, webhook_url: str = "") -> None:
        self.root = root
        self.root.title("Golden Hour · PC Teams Notification Filter")
        self.root.geometry("820x640")
        self.root.configure(bg="#f7f7f7")

        self.state = DesktopFilterState(
            notify_fn=lambda t, b, u: self._run_async(send_windows_notification, t, b, u),
            webhook_fn=lambda url, t, b: self._run_async(post_teams_webhook, url, t, b),
            webhook_url=webhook_url,
        )
        self.clock_mode = tk.StringVar(value="demo_after_hours" if demo_mode else "live")
        self.sender_var = tk.StringVar(value="Luca (Berlin)")
        self.recipient_var = tk.StringVar(value="Ana (Cluj-Napoca)")
        self.webhook_var = tk.StringVar(value=webhook_url)
        self._label_to_key = {
            f"{DEMO_NAMES[t.key]} ({t.city})": t.key for t in TEAMS
        }

        self._build_ui()
        self._refresh_views()
        self._schedule_tick()

    def current_moment(self) -> datetime:
        mode = self.clock_mode.get()
        if mode == "demo_after_hours":
            return get_snapshot("overtime")  # Wed 17:20 EET (Ana off work)
        if mode == "demo_morning":
            return datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)  # Thu 09:00 EET
        return datetime.now().astimezone()

    def _build_ui(self) -> None:
        pad = {"padx": 14, "pady": 8}
        header = tk.Frame(self.root, bg="#1b1b1b", padx=16, pady=12)
        header.pack(fill="x")
        tk.Label(
            header, text="Golden Hour · PC & Teams Notification Filter",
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
            self.root, text="Send Teams message (filtered by receiver schedule)",
            bg="#ffffff", padx=12, pady=10, font=("Segoe UI", 10, "bold"),
        )
        composer.pack(fill="x", **pad)

        row1 = tk.Frame(composer, bg="#ffffff")
        row1.pack(fill="x", pady=(0, 8))
        labels = list(self._label_to_key.keys())

        tk.Label(row1, text="From:", bg="#ffffff").pack(side="left")
        ttk.Combobox(row1, textvariable=self.sender_var, values=labels,
                     state="readonly", width=22).pack(side="left", padx=(6, 16))
        tk.Label(row1, text="To:", bg="#ffffff").pack(side="left")
        recipient_box = ttk.Combobox(row1, textvariable=self.recipient_var, values=labels,
                                     state="readonly", width=22)
        recipient_box.pack(side="left", padx=(6, 16))
        recipient_box.bind("<<ComboboxSelected>>", lambda _e: self._refresh_views())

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
        tk.Label(webhook_row, text="Optional Teams Webhook URL:", bg="#ffffff",
                 fg="#585858", font=("Segoe UI", 8)).pack(side="left")
        tk.Entry(webhook_row, textvariable=self.webhook_var, font=("Segoe UI", 8)).pack(
            side="left", fill="x", expand=True, padx=(6, 0)
        )

        panels = tk.Frame(self.root, bg="#f7f7f7")
        panels.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.queued_box = self._make_panel(panels, "Queued until next work window (Silent)")
        self.immediate_box = self._make_panel(panels, "Immediate PC notifications")
        self.morning_box = self._make_panel(panels, "Morning batch (Released at shift start)")

    def _make_panel(self, parent: tk.Frame, title: str) -> tk.Listbox:
        frame = tk.LabelFrame(parent, text=title, bg="#ffffff", padx=8, pady=8,
                              font=("Segoe UI", 9, "bold"))
        frame.pack(side="left", fill="both", expand=True, padx=4)
        listbox = tk.Listbox(frame, bg="#f7f7f7", fg="#1b1b1b", borderwidth=0,
                             highlightthickness=0, font=("Segoe UI", 9))
        listbox.pack(fill="both", expand=True)
        return listbox

    def _on_clock_change(self) -> None:
        now = self.current_moment()
        self.state.tick(now)
        self._refresh_views()

    def _on_send(self) -> None:
        self.state.webhook_url = self.webhook_var.get()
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
                f"{pending['recipient_name']} is off work",
                (
                    f"{pending['recipient_name']} ({pending['recipient_city']}) is currently off work "
                    f"({pending['recipient_local_clock']}; shift {pending['shift_label']}).\n\n"
                    f"Message: \"{pending['body']}\"\n\n"
                    "Is this message URGENT?\n"
                    f"• Yes = Send PC notification immediately\n"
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
        on_shift = is_on_shift(recipient, now)
        next_win = format_local_moment(next_shift_start(recipient, now), recipient)

        cluj_label = format_local_moment(now, TEAMS_BY_KEY["cluj"])
        self.clock_label.config(text=f"Active clock (Cluj): {cluj_label}  ·  Next shift check runs automatically")
        self.status_badge.config(
            text=f"{DEMO_NAMES[recipient_key]}: {'On shift' if on_shift else f'Off work · Next: {next_win}'}"
        )

        self._fill_listbox(self.queued_box, self.state.queued(),
                           lambda m: f"{m['sender_name']} → {m['recipient_name']}: {m['body']} ({m['next_window_label']})")
        self._fill_listbox(self.immediate_box, self.state.immediate(),
                           lambda m: f"{'[URGENT] ' if m.get('urgent') else ''}{m['sender_name']} → {m['recipient_name']}: {m['body']}")
        self._fill_listbox(self.morning_box, self.state.morning(),
                           lambda m: f"{m['sender_name']} → {m['recipient_name']}: {m['body']}")

    @staticmethod
    def _run_async(fn: Callable[..., object], *args: object) -> bool:
        threading.Thread(target=fn, args=args, daemon=True).start()
        return True

    @staticmethod
    def _fill_listbox(box: tk.Listbox, items: list[dict[str, object]], formatter: Callable[[dict[str, object]], str]) -> None:
        box.delete(0, tk.END)
        for item in items:
            box.insert(tk.END, formatter(item))

    def _schedule_tick(self) -> None:
        released = self.state.tick(self.current_moment())
        if released:
            self._refresh_views()
        self.root.after(2000, self._schedule_tick)


def main() -> None:
    parser = argparse.ArgumentParser(description="Golden Hour PC & Teams notification filter")
    parser.add_argument("--live", action="store_true", help="Start with your live PC clock instead of demo off-hours")
    parser.add_argument("--webhook", default=os.environ.get("GOLDEN_HOUR_TEAMS_WEBHOOK", ""),
                        help="Optional Microsoft Teams Workflow/Webhook URL")
    args = parser.parse_args()

    root = tk.Tk()
    DesktopFilterApp(root, demo_mode=not args.live, webhook_url=args.webhook)
    root.mainloop()


if __name__ == "__main__":
    main()
