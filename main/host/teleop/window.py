"""Desktop arrow-key teleop. Drives through the page that owns the robots, so start one first:

    python test/run.py                                  then  python main/host/teleop/window.py
    python main/host/website/server.py                  then  python main/host/teleop/window.py --url http://127.0.0.1:8080

Arm a robot, then hold the arrows. Letting go, losing focus or closing the window stops it.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk
from urllib.error import URLError
from urllib.request import Request, urlopen

KEYS = {"Up": "forward", "Down": "back", "Left": "left", "Right": "right"}
REPEAT_MS = 100     # the server stops a robot about 300 ms after the last command
REFRESH_MS = 1000


class Teleop:
    def __init__(self, root: tk.Tk, url: str):
        self.root, self.url = root, url.rstrip("/")
        self.robots = []
        self.held = []          # arrows down, latest last
        self.armed = False
        self.pending = {}       # X11 auto-repeat sends a release and a press with one timestamp
        self.replies = queue.SimpleQueue()    # only the main thread may touch Tk
        root.title("RRV2 manual control")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=16)
        frame.grid()
        ttk.Label(frame, text="Robot").grid(row=0, column=0, sticky="w")
        self.choice = ttk.Combobox(frame, state="readonly", width=36)
        self.choice.grid(row=1, column=0, columnspan=2, pady=(4, 12))
        self.choice.bind("<<ComboboxSelected>>", lambda _: self.disarm())
        self.arm_button = ttk.Button(frame, text="Arm", command=self.arm)
        self.arm_button.grid(row=2, column=0, sticky="ew")
        ttk.Button(frame, text="Stop", command=self.disarm).grid(row=2, column=1, sticky="ew")
        self.status = tk.StringVar(value="Connecting")
        ttk.Label(frame, textvariable=self.status, wraplength=300).grid(row=3, column=0, columnspan=2, pady=12)
        root.bind("<KeyPress>", self.press)
        root.bind("<KeyRelease>", self.release)
        root.bind("<FocusOut>", self.focus_out)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.drain()
        self.repeat()

    def robot(self) -> str | None:
        index = self.choice.current()
        return self.robots[index]["id"] if 0 <= index < len(self.robots) else None

    def post(self, robot: str | None, direction: str):
        """Off the Tk thread, so a slow server cannot freeze the window and its key handling."""
        if robot is None:
            return
        body = json.dumps(dict(robot=robot, direction=direction)).encode()
        request = Request(f"{self.url}/api/drive", body, {"Content-Type": "application/json"})

        def send():
            try:
                urlopen(request, timeout=1).read()
            except (URLError, OSError):
                pass
        threading.Thread(target=send, daemon=True).start()

    def arm(self):
        if self.robot():
            self.armed = True
            self.root.focus_set()    # off the combobox, which would take the arrows
            self.status.set("Armed: hold the arrows")

    def disarm(self):
        if self.armed or self.held:
            self.post(self.robot(), "stop")
        self.armed = False
        self.held.clear()
        self.status.set("Stopped")

    def press(self, event):
        if event.keysym not in KEYS:
            return None
        waiting = self.pending.pop(event.keysym, None)
        if waiting:
            self.root.after_cancel(waiting[1])
            if waiting[0] != event.time:
                self.up(event.keysym)
        if self.armed and event.keysym not in self.held:
            self.held.append(event.keysym)
            self.post(self.robot(), KEYS[event.keysym])
        return "break" if self.armed else None

    def release(self, event):
        if event.keysym in KEYS and event.keysym not in self.pending:
            def apply(key=event.keysym):
                self.pending.pop(key, None)
                self.up(key)
            self.pending[event.keysym] = (event.time, self.root.after(1, apply))

    def up(self, key: str):
        if key in self.held:
            self.held.remove(key)
            self.post(self.robot(), KEYS[self.held[-1]] if self.held else "stop")

    def focus_out(self, event):
        if event.widget is self.root:
            self.disarm()

    def repeat(self):
        if self.armed and self.held:
            self.post(self.robot(), KEYS[self.held[-1]])
        self.root.after(REPEAT_MS, self.repeat)

    def refresh(self):
        def fetch():
            try:
                with urlopen(f"{self.url}/api/state", timeout=1) as reply:
                    robots = json.load(reply)["robots"]
            except (URLError, OSError, ValueError):
                robots = None
            self.replies.put(robots)
        threading.Thread(target=fetch, daemon=True).start()
        self.root.after(REFRESH_MS, self.refresh)

    def drain(self):
        while not self.replies.empty():
            self.show(self.replies.get())
        self.root.after(50, self.drain)

    def show(self, robots):
        if robots is None:
            self.armed = False
            self.held.clear()
            self.status.set(f"No server at {self.url}")
            return
        selected = self.robot()
        self.robots = robots
        self.choice.configure(values=[f"{r['name']} [{r['id']}]" for r in robots])
        index = next((i for i, r in enumerate(robots) if r["id"] == selected), -1)
        self.choice.current(index) if index >= 0 else self.choice.set("")
        if index < 0:
            self.armed = False
            self.held.clear()
        if not self.armed:
            self.status.set("Choose a robot and press Arm" if robots else "Waiting for robots")

    def close(self):
        self.disarm()
        self.root.after(150, self.root.destroy)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000", help="the test page or website")
    a = ap.parse_args()
    root = tk.Tk()
    Teleop(root, a.url)
    root.mainloop()


if __name__ == "__main__":
    main()
