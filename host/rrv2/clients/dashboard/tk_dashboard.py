"""Native Tk dashboard. The network/control loop runs on its own thread."""
from __future__ import annotations

import asyncio
import json
import math
import queue
import threading
import tkinter as tk
from tkinter import ttk

import fleet_protocol as wire

BG = "#101923"
PANEL = "#182635"
FG = "#e7edf3"
MUTED = "#9eb0c2"
ACCENTS = ("#53d3b7", "#70aaff", "#f2b970", "#c39af5")


class Dashboard:
    def __init__(self, root, args):
        self.root = root
        self.args = args
        self.loop = None
        self.server = None
        self.latest = {}
        self.closing = False
        self.frames = queue.Queue(maxsize=1)
        self.messages = queue.Queue()
        self.shutdown = threading.Event()
        self.selected = {}
        self.cards = {}
        self.result = 0
        root.title("RRV2 · Fleet control" + (" · SIMULATION" if args.demo else ""))
        root.geometry("1260x850")
        root.minsize(1020, 730)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG, font=("Helvetica", 11))
        style.configure("TButton", font=("Helvetica", 11), padding=(12, 7))
        style.configure("TCheckbutton", background=PANEL, foreground=FG)
        style.map("TCheckbutton", background=[("active", PANEL)])
        style.configure("TNotebook", background=BG)
        style.configure("TNotebook.Tab", padding=(14, 7))
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=25)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=22, pady=(18, 8))
        tk.Label(header, text="RRV2 / FLEET CONTROL", bg=BG, fg=FG,
                 font=("Helvetica", 21, "bold")).pack(side="left")
        tk.Label(header, text="SIMULATION · real TCP / virtual motors" if args.demo else "LIVE ROBOTS · Wi-Fi",
                 bg=BG, fg="#f2b970" if args.demo else ACCENTS[0], font=("Helvetica", 11, "bold")).pack(side="right")
        self.summary = tk.Label(root, text="Starting fleet server…", bg=BG, fg=MUTED, anchor="w")
        self.summary.pack(fill="x", padx=22)
        toolbar = tk.Frame(root, bg=BG)
        toolbar.pack(fill="x", padx=22, pady=12)
        self.forward_button = ttk.Button(toolbar, text="Selected robots → 0.5 m forward", command=self.forward)
        self.forward_button.pack(side="left")
        self.forward_button.configure(state="disabled")
        self.explore_button = ttk.Button(toolbar, text="Selected robots → Explore", command=self.explore)
        self.explore_button.pack(side="left", padx=(8, 0))
        self.explore_button.configure(state="disabled")
        tk.Button(toolbar, text="STOP ALL  ·  Esc", command=lambda: self.submit("stop"),
                  bg="#e05c65", fg="white", activebackground="#b83d49", relief="flat",
                  padx=18, pady=9, font=("Helvetica", 11, "bold")).pack(side="left", padx=12)
        tk.Label(toolbar, text="Each robot uses its own local odometry frame.", bg=BG, fg=MUTED).pack(side="right")
        root.bind("<Escape>", lambda _: self.submit("stop"))
        self.card_area = tk.Frame(root, bg=BG)
        self.card_area.pack(fill="x", padx=22)
        for i in range(4):
            self.card_area.columnconfigure(i, weight=1, uniform="robot")

        tabs = ttk.Notebook(root)
        self.tabs = tabs
        tabs.pack(fill="both", expand=True, padx=22, pady=12)
        navigation = ttk.Frame(tabs)
        sensors = ttk.Frame(tabs)
        raw = ttk.Frame(tabs)
        self.navigation_tab, self.sensors_tab, self.raw_tab = navigation, sensors, raw
        tabs.add(navigation, text="Waypoints & telemetry")
        tabs.add(sensors, text="ToF measurements")
        tabs.add(raw, text="All streamed values")
        self.map = tk.Canvas(navigation, bg=PANEL, highlightthickness=0, height=260)
        self.map.pack(fill="both", expand=True, pady=(0, 10))
        columns = ("id", "x", "y", "yaw", "left", "right", "pwm", "hz", "age", "rssi")
        self.table = ttk.Treeview(navigation, columns=columns, show="headings", height=4)
        for col, label in zip(columns, ("Robot ID", "X (m)", "Y (m)", "Yaw (°)", "Encoder L", "Encoder R", "PWM L / R", "State Hz", "Age (ms)", "Wi-Fi dBm")):
            self.table.heading(col, text=label)
            self.table.column(col, width=115 if col == "id" else 85, anchor="center", stretch=True)
        self.table.pack(fill="x")

        choices = tk.Frame(sensors, bg=BG)
        choices.pack(fill="x", pady=10)
        tk.Label(choices, text="Robot", bg=BG, fg=FG).pack(side="left", padx=8)
        self.sensor_choice = ttk.Combobox(choices, state="readonly", width=25)
        self.sensor_choice.pack(side="left")
        tk.Label(choices, text="Sensor", bg=BG, fg=FG).pack(side="left", padx=8)
        self.sensor_index = ttk.Combobox(choices, state="readonly", width=3, values=("A", "B", "C"))
        self.sensor_index.set("A")
        self.sensor_index.pack(side="left")
        tk.Label(choices, text="Channel", bg=BG, fg=FG).pack(side="left", padx=8)
        self.channel = ttk.Combobox(choices, state="readonly", width=12,
                                    values=("dist", "status", "sig", "sigma", "refl", "amb", "spads", "ntgt"))
        self.channel.set("dist")
        self.channel.pack(side="left")
        tk.Label(choices, text="Target", bg=BG, fg=FG).pack(side="left", padx=8)
        self.target = ttk.Combobox(choices, state="readonly", width=4, values=("0", "1"))
        self.target.set("0")
        self.target.pack(side="left")
        self.sensor_info = tk.Label(sensors, bg=BG, fg=MUTED, anchor="w")
        self.sensor_info.pack(fill="x", padx=8)
        self.heatmap = tk.Canvas(sensors, bg=PANEL, highlightthickness=0)
        self.heatmap.pack(fill="both", expand=True, pady=8)
        self.raw = tk.Text(raw, bg=PANEL, fg=FG, font=("Menlo", 10), wrap="none", state="disabled")
        scroll = ttk.Scrollbar(raw, orient="vertical", command=self.raw.yview)
        self.raw.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.raw.pack(fill="both", expand=True)
        self.notice = tk.Label(root, bg=BG, fg=ACCENTS[0], anchor="w", text="Select robots to start the preset test.")
        self.notice.pack(fill="x", padx=22)
        self.capture = tk.Label(root, bg=BG, fg=MUTED, anchor="w", font=("Helvetica", 10))
        self.capture.pack(fill="x", padx=22, pady=(4, 12))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.worker = threading.Thread(target=self._worker, daemon=False, name="fleet-network")
        self.worker.start()
        root.after(100, self.refresh)

    def _worker(self):
        from rrv2.runtime.launcher import run
        async def main():
            self.loop = asyncio.get_running_loop()
            return await run(self.args, self._publish, lambda server: setattr(self, "server", server.client_api), self.shutdown)
        try:
            self.result = asyncio.run(main())
        except Exception as exc:
            self.result = 1
            self.messages.put(f"Server error: {exc}")

    def _publish(self, snapshot):
        try:
            self.frames.get_nowait()
        except queue.Empty:
            pass
        self.frames.put_nowait(snapshot)

    def submit(self, method, *args):
        if self.server is None or self.loop is None or not self.worker.is_alive() or self.closing:
            return
        future = asyncio.run_coroutine_threadsafe(getattr(self.server, method)(*args), self.loop)
        def done(result):
            try:
                result.result()
                self.messages.put({"stop": "Stop requested.", "explore": "Exploration started on the selected robots."}
                                  .get(method, "Waypoint sent to the selected robots."))
            except Exception as exc:
                self.messages.put(str(exc))
        future.add_done_callback(done)

    def explore(self):
        keys = [key for key, value in self.selected.items() if value.get()]
        if not keys:
            self.notice.configure(text="Select at least one robot.")
            return
        self.submit("explore", keys)

    def forward(self):
        keys = [key for key, value in self.selected.items() if value.get()]
        if not keys:
            self.notice.configure(text="Select at least one robot.")
            return
        self.submit("forward", keys)

    def _card(self, robot, index):
        key = robot["robot_id"]
        if key not in self.cards:
            frame = tk.Frame(self.card_area, bg=PANEL, padx=12, pady=12)
            frame.grid(row=0, column=index, sticky="nsew", padx=(0, 8))
            self.selected[key] = tk.BooleanVar(value=False)
            ttk.Checkbutton(frame, text=robot["name"], variable=self.selected[key]).pack(anchor="w")
            label = tk.Label(frame, bg=PANEL, fg=FG, justify="left", anchor="w", font=("Helvetica", 10))
            label.pack(fill="x", pady=6)
            stop = ttk.Button(frame, text="Stop robot", command=lambda k=key: self.submit("stop", [k]))
            stop.pack(anchor="w")
            self.cards[key] = (frame, label)
        caps = robot["capabilities"]
        names = [label for bit, label in ((1, "motors"), (2, "encoders"), (4, "ToF")) if caps & bit]
        goal = robot["goal"]
        progress = f"Error {robot['goal_error_m']:.3f} m" if goal else "No active waypoint"
        if goal and goal["reason"]:
            progress += "\n" + goal["reason"]
        stale = robot["connected"] and (robot["age_s"] is None or robot["age_s"] > .35)
        state = "STALE TELEMETRY" if stale else robot["status"].upper()
        self.cards[key][1].configure(text=f"{key}\n{robot['peer']}\n{state}\n{' · '.join(names)}\n{progress}",
                                     fg=ACCENTS[index % 4] if robot["connected"] else MUTED)
        self.cards[key][0].grid(row=0, column=index, sticky="nsew", padx=(0, 8))

    def _draw_maps(self, robots):
        canvas = self.map
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if not robots:
            canvas.create_text(width / 2, height / 2, text="Waiting for robots to connect…", fill=MUTED, font=("Helvetica", 16))
            return
        lane = width / len(robots)
        for i, robot in enumerate(robots):
            color = ACCENTS[i % 4]
            start = i * lane
            if i:
                canvas.create_line(start, 0, start, height, fill=BG, width=3)
            canvas.create_text(start + 14, 18, anchor="w", text=robot["name"] + " · local frame", fill=color)
            if not robot["pose"]:
                canvas.create_text(start + lane / 2, height / 2, text="Calibrate to enable odometry", fill=MUTED)
                continue
            points = [(0, 0)] + robot["trajectory"]
            goal = robot["goal"]
            if goal:
                points.append((goal["x_m"], goal["y_m"]))
            min_x = min(-.12, min(p[0] for p in points) - .1)
            max_x = max(.65, max(p[0] for p in points) + .1)
            extent_y = max(.2, max(abs(p[1]) for p in points) + .1)
            scale = min((lane - 45) / (max_x - min_x), (height - 75) / (extent_y * 2))
            def xy(x, y):
                return start + 22 + (x - min_x) * scale, (height + 30) / 2 - y * scale
            canvas.create_line(*xy(min_x, 0), *xy(max_x, 0), fill="#354a5e")
            canvas.create_line(*xy(0, -extent_y), *xy(0, extent_y), fill="#354a5e")
            for x in (0, .25, .5):
                a, b = xy(x, 0)
                canvas.create_line(a, b - 4, a, b + 4, fill=MUTED)
                canvas.create_text(a, b + 16, text=f"{x:g} m", fill=MUTED, font=("Helvetica", 9))
            path = [v for point in robot["trajectory"] for v in xy(*point)]
            if len(path) >= 4:
                canvas.create_line(*path, fill=color, width=2)
            if goal:
                gx, gy = xy(goal["x_m"], goal["y_m"])
                canvas.create_oval(gx - 8, gy - 8, gx + 8, gy + 8, outline="#f2b970", width=2)
                canvas.create_text(gx, gy - 18, text=goal["status"], fill="#f2b970", font=("Helvetica", 9))
            pose = robot["pose"]
            x, y = xy(pose["x_m"], pose["y_m"])
            angle = pose["heading_rad"]
            canvas.create_oval(x - 6, y - 6, x + 6, y + 6, fill=color, outline="")
            canvas.create_line(x, y, x + 20 * math.cos(angle), y - 20 * math.sin(angle), fill=color, width=3, arrow="last")

    def _draw_sensor(self, robots):
        keys = [r["robot_id"] for r in robots]
        self.sensor_choice.configure(values=keys)
        if self.sensor_choice.get() not in keys and keys:
            self.sensor_choice.set(keys[0])
        robot = next((r for r in robots if r["robot_id"] == self.sensor_choice.get()), None)
        canvas = self.heatmap
        canvas.delete("all")
        index = "ABC".index(self.sensor_index.get() or "A")
        tofs = (robot or {}).get("tofs") or {}
        tof = tofs.get(index) if tofs else (robot["tof"] if robot and index == 0 else None)
        if not tof:
            self.sensor_info.configure(text=f"No ToF data from sensor {'ABC'[index]}. Robots without this sensor still stream encoder and system values.")
            return
        field, target = self.channel.get(), int(self.target.get())
        if target >= tof["targets_per_zone"]:
            target = 0
            self.target.set("0")
        units = {"dist": "mm", "sigma": "mm", "sig": "kcps/SPAD", "amb": "kcps/SPAD", "refl": "%"}.get(field, "raw")
        age = ((robot.get("tof_ages_s") or {}).get(index)) if robot.get("tof_ages_s") else robot.get("tof_age_s")
        freshness = f" · last sample {age:.1f} s ago" if age is not None else ""
        self.sensor_info.configure(text=f"{robot['robot_id']} · sensor {'ABC'[index]} seq {tof['seq']} · {field} ({units}) · target {target} · raw sensor orientation{freshness}")
        values = [x[target] if isinstance(x, list) else x for x in tof[field]]
        side = math.isqrt(tof["resolution"])
        cell = min((canvas.winfo_width() - 25) / side, (canvas.winfo_height() - 20) / side)
        offset = (canvas.winfo_width() - cell * side) / 2
        low, high = min(values), max(values)
        for i, value in enumerate(values):
            valid = tof["status"][i][target] in (5, 6, 9) and tof["ntgt"][i] > target
            fraction = (value - low) / max(1, high - low)
            color = f"#{int(30 + 30 * fraction):02x}{int(80 + 110 * fraction):02x}{int(120 + 65 * fraction):02x}"
            if field == "dist" and not valid:
                color = "#42474d"
            x, y = offset + (i % side) * cell, 8 + (i // side) * cell
            canvas.create_rectangle(x + 1, y + 1, x + cell - 1, y + cell - 1, fill=color, outline="")
            canvas.create_text(x + cell / 2, y + cell / 2, text=str(value), fill=FG, font=("Helvetica", 10))

    def refresh(self):
        try:
            self.latest = self.frames.get_nowait()
        except queue.Empty:
            pass
        while True:
            try:
                self.notice.configure(text=self.messages.get_nowait())
            except queue.Empty:
                break
        snapshot = self.latest
        robots = sorted(snapshot.get("robots", []), key=lambda r: (not r["connected"], r["robot_id"]))[:4]
        for key in list(self.cards):
            if key not in {r["robot_id"] for r in robots}:
                self.cards.pop(key)[0].destroy()
                self.selected.pop(key)
        for index, robot in enumerate(robots):
            self._card(robot, index)
        online = sum(r["connected"] for r in robots)
        self.summary.configure(text=f"{snapshot.get('address', 'Starting…')}     {online} / {self.args.max_robots} robots connected     {snapshot.get('records', 0):,} records captured")
        self.capture.configure(text="Capture: " + snapshot.get("capture", "Starting…"))
        self.forward_button.configure(state="normal" if self.server and self.worker.is_alive() and not self.closing else "disabled")
        self.explore_button.configure(state="normal" if self.server and self.worker.is_alive() and not self.closing else "disabled")
        children = self.table.get_children()
        if children:
            self.table.delete(*children)
        for robot in robots:
            state, pose = robot["state"], robot["pose"]
            self.table.insert("", "end", values=(robot["robot_id"],
                f"{pose['x_m']:.3f}" if pose else "—", f"{pose['y_m']:.3f}" if pose else "—",
                f"{math.degrees(pose['heading_rad']):.1f}" if pose else "—",
                state.get("encoder_left", "—"), state.get("encoder_right", "—"),
                f"{state.get('pwm_left', 0)} / {state.get('pwm_right', 0)}", f"{robot['state_hz']:.1f}",
                f"{robot['age_s'] * 1000:.0f}" if robot["age_s"] is not None else "—", state.get("rssi_dbm", "—")))
        active_tab = self.tabs.select()
        if active_tab == str(self.navigation_tab):
            self._draw_maps(robots)
        elif active_tab == str(self.sensors_tab):
            self._draw_sensor(robots)
        elif active_tab == str(self.raw_tab):
            raw = json.dumps({r["robot_id"]: {k: v for k, v in r.items() if k != "trajectory"} for r in robots}, indent=2)
            position = self.raw.yview()[0]
            self.raw.configure(state="normal")
            self.raw.delete("1.0", "end")
            self.raw.insert("1.0", raw + "\n\nRecent events:\n" + "\n".join(snapshot.get("events", [])[-12:]))
            self.raw.configure(state="disabled")
            self.raw.yview_moveto(position)
        if self.closing and not self.worker.is_alive():
            self.root.destroy()
            return
        self.root.after(150, self.refresh)

    def close(self):
        self.closing = True
        self.shutdown.set()
        self.notice.configure(text="Stopping all robots and closing the capture…")


def launch(args):
    # Apple's legacy Tk 8.5 can abort inside Tk_Init on recent macOS releases;
    # check before constructing a window so the CLI can give a useful error.
    if tk.TkVersion < 8.6:
        raise ValueError("the GUI requires Tk 8.6+. See docs/WIFI_FLEET.md for the separate .venv-fleet setup; --headless works with this Python.")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise ValueError(f"Tk GUI unavailable: {exc}. Use --headless or install Python with Tk 8.6+.") from exc
    app = Dashboard(root, args)
    try:
        root.mainloop()
    finally:
        app.shutdown.set()
        app.worker.join(timeout=3)
        try:
            root.destroy()
        except tk.TclError:
            pass
    return app.result
