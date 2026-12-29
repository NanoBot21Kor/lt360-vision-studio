"""Silent launcher for LT360 Vision editor shortcut.

If the hidden background service is already listening on 127.0.0.1:18540, opens
the browser immediately. Otherwise triggers the scheduled task silently and
waits up to 3.5 seconds before opening the editor URL.
"""

from __future__ import annotations

import subprocess
import time
import urllib.request
import webbrowser

URL = "http://127.0.0.1:18540"
PING_URL = f"{URL}/api/config"
TASK_NAME = "LT360VisionCustom"
CREATE_NO_WINDOW = 0x08000000


def _is_alive(timeout: float = 0.4) -> bool:
    try:
        with urllib.request.urlopen(PING_URL, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    if not _is_alive(0.4):
        try:
            subprocess.Popen(
                ["schtasks", "/Run", "/TN", TASK_NAME],
                creationflags=CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
        deadline = time.monotonic() + 3.5
        while time.monotonic() < deadline:
            if _is_alive(0.4):
                break
            time.sleep(0.2)

    webbrowser.open(URL)


if __name__ == "__main__":
    main()
