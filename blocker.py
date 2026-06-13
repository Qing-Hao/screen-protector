"""Pops fullscreen Edge kiosk windows on every monitor to hide the screen.

Each monitor gets its own Edge process (separate --user-data-dir) so window
positioning is reliable and unblocking kills exactly our windows, never the
user's real Edge session.

Standalone test:  python blocker.py --test
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from screeninfo import get_monitors

PROJECT_DIR = Path(__file__).resolve().parent


def load_config():
    with open(PROJECT_DIR / "config.json", encoding="utf-8") as f:
        return json.load(f)


class Blocker:
    def __init__(self, config=None):
        self.config = config or load_config()
        self.processes = []

    @property
    def active(self):
        return any(p.poll() is None for p in self.processes)

    def block(self):
        if self.active:
            return
        self.processes = []
        edge = self.config["edge_path"]
        decoy_url = (PROJECT_DIR / self.config["decoy_page"]).as_uri()
        for i, mon in enumerate(get_monitors()):
            profile = Path(tempfile.gettempdir()) / f"edgeguard_{i}"
            cmd = [
                edge,
                "--new-window",
                "--kiosk", decoy_url,
                "--edge-kiosk-type=fullscreen",
                f"--window-position={mon.x},{mon.y}",
                f"--window-size={mon.width},{mon.height}",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--disable-features=msEdgeSidebarV2",
            ]
            self.processes.append(
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            )

    def unblock(self):
        for p in self.processes:
            if p.poll() is None:
                # Kill the whole tree: Edge spawns child renderer processes.
                subprocess.run(
                    ["taskkill", "/PID", str(p.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        self.processes = []


def main():
    if "--test" in sys.argv:
        b = Blocker()
        mons = get_monitors()
        print(f"Detected {len(mons)} monitor(s):")
        for m in mons:
            print(f"  {m.name} at ({m.x},{m.y}) {m.width}x{m.height}")
        print("Blocking for 5 seconds...")
        b.block()
        time.sleep(5)
        b.unblock()
        print("Unblocked.")
    else:
        print("Usage: python blocker.py --test")


if __name__ == "__main__":
    main()
