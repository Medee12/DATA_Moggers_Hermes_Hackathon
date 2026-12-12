"""Non-blocking Windows desktop toast notifications for Golden Hour."""

from __future__ import annotations

import subprocess
import sys
import threading


def show_windows_toast(title: str, message: str, urgent: bool = False,
                       duration_ms: int = 5000) -> bool:
    """Display a Windows desktop notification without blocking the caller."""
    if sys.platform != "win32":
        return False

    tooltip_icon = "Warning" if urgent else "Info"
    sys_icon = "Warning" if urgent else "Information"
    wait_ms = max(4000, int(duration_ms))
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        f"$n.Icon = [System.Drawing.SystemIcons]::{sys_icon}; "
        "$n.Text = 'Golden Hour'; "
        "$n.BalloonTipTitle = $args[0]; "
        "$n.BalloonTipText = $args[1]; "
        f"$n.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::{tooltip_icon}; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip([int]$args[2]); "
        f"Start-Sleep -Milliseconds {wait_ms}; "
        "$n.Visible = $false; "
        "$n.Dispose()"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def _run() -> None:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script, title, message, str(duration_ms)],
            capture_output=True,
            text=True,
            creationflags=creationflags,
            check=False,
        )

    threading.Thread(target=_run, daemon=True).start()
    return True
