"""Keep the laptop from idle-sleeping while Autopilot is on and JobPilot is open.

Sleep pauses everything (job search, local AI, applying), so a laptop that sleeps after 15 minutes
would get almost nothing done. This blocks *idle* sleep only: closing the lid or choosing Sleep still works,
the screen may still turn off, and nothing changes in the user's power settings. It stops when JobPilot closes.
"""
from __future__ import annotations

import os
import subprocess
import sys

_mac_proc: subprocess.Popen | None = None
_on = False


def keep_awake(on: bool) -> None:
    """Call from the same thread each time (Windows ties the request to the calling thread)."""
    global _mac_proc, _on
    if on == _on:
        return
    try:
        if sys.platform == "win32":
            import ctypes

            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        elif sys.platform == "darwin":
            if on and _mac_proc is None:
                # -i: no idle sleep; -w: ends by itself when JobPilot exits
                _mac_proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            elif not on and _mac_proc is not None:
                _mac_proc.terminate()
                _mac_proc = None
        _on = on
    except Exception:  # noqa: BLE001 - never let this stop the app
        pass
