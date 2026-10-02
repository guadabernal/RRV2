"""Tk stays on the main thread; the API client belongs to one I/O thread."""
import asyncio
from dataclasses import replace
import threading
import time

from rrv2.api.remote import connect
from rrv2.protocol.types import Ok
from .controller import Controller, View
from .input import Inputs, Intent, Keys


class Bridge:
    """Two latest-value slots, never an input or response backlog."""
    def __init__(self):
        self.lock = threading.Lock()
        self.intent, self.view = Intent(), View()

    def input(self, value):
        with self.lock:
            self.intent = value

    def read(self):
        with self.lock:
            return self.intent

    def publish(self, value):
        with self.lock:
            self.view = value

    def output(self):
        with self.lock:
            return self.view


def worker(bridge, endpoint, credential):
    async def run():
        result = await connect(endpoint, credential)
        if not isinstance(result, Ok):
            bridge.publish(View(status=f'Connection failed: {result.code}', closed=True))
            return
        await Controller(result.value, bridge.read, bridge.publish).run()
    try:
        asyncio.run(run())
    except Exception:
        bridge.publish(View(status='Client failed — motion disabled', closed=True))


class Window:
    def __init__(self, root, bridge, thread):
        from tkinter import StringVar
        from tkinter import ttk
        self.root, self.bridge, self.thread = root, bridge, thread
        self.inputs = Inputs()
        self.rows = ()
        self.closing = False
        root.title('RRV2 manual control')
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=16)
        frame.grid()
        ttk.Label(frame, text='Robot').grid(row=0, column=0, sticky='w')
        self.dropdown = ttk.Combobox(frame, state='readonly', width=46)
        self.dropdown.grid(row=1, column=0, columnspan=2, pady=(4, 12))
        self.dropdown.bind('<<ComboboxSelected>>', self.select)
        self.arm_button = ttk.Button(frame, text='Arm', command=self.arm)
        self.arm_button.grid(row=2, column=0, sticky='ew')
        ttk.Button(frame, text='Stop / disarm', command=self.stop).grid(row=2, column=1, sticky='ew')
        ttk.Label(frame, text='Speed (m/s)').grid(row=3, column=0, sticky='w', pady=(12, 0))
        self.speed = StringVar(value='0.03')
        speed = ttk.Combobox(frame, textvariable=self.speed, state='readonly', values=('0.01', '0.03', '0.05', '0.10', '0.15'), width=8)
        speed.grid(row=3, column=1)
        speed.bind('<<ComboboxSelected>>', self.limits)
        self.status = StringVar(value='Connecting')
        ttk.Label(frame, textvariable=self.status, wraplength=400).grid(row=4, column=0, columnspan=2, pady=12)
        ttk.Label(frame, text='Arm, then hold arrows. Release any arrow to disarm.\nLeft/right: ±0.3 rad/s. Opposing arrows cancel.\nReverse/pivot can be rejected by sensing coverage.\nFocus loss stops. Reconnect never rearms.', justify='left').grid(row=5, column=0, columnspan=2)
        self.keys = Keys(self.inputs, root.after, root.after_cancel, self.pulse)
        root.bind('<KeyPress>', self.press)
        root.bind('<KeyRelease>', self.release)
        root.bind('<FocusOut>', self.focus_out)
        root.bind('<FocusIn>', lambda _: self.focus())
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()

    def pulse(self):
        self.bridge.input(self.inputs.snapshot(time.monotonic()))

    def focus(self):
        focused = self.root.focus_displayof() is not None
        if not focused:
            self.keys.clear()
        self.inputs.focus(focused)
        self.pulse()

    def focus_out(self, event):
        # Armed arrows focus the root. Latch its loss immediately, even if a
        # FocusIn arrives before idle; a child's Arm-to-root transfer is benign.
        if event.widget is self.root:
            self.keys.clear()
            self.inputs.focus(False)
            self.pulse()
        self.root.after_idle(self.focus)

    def select(self, _=None):
        index = self.dropdown.current()
        self.inputs.select(self.rows[index] if 0 <= index < len(self.rows) else None)
        self.keys.clear()
        self.pulse()

    def arm(self):
        if not self.bridge.output().busy:
            # Move focus off Combobox class bindings before armed arrows.
            self.root.focus_set()
            self.focus()
            self.inputs.arm()
            self.pulse()

    def stop(self):
        self.keys.clear()

    def limits(self, _=None):
        self.inputs.limits(float(self.speed.get()), .3)
        self.pulse()

    def press(self, event):
        self.keys.press(event.keysym, event.time)
        if event.keysym in ('Up', 'Down', 'Left', 'Right') and self.inputs.armed:
            return 'break'

    def release(self, event):
        self.keys.release(event.keysym, event.time)

    def close(self):
        self.closing = True
        self.keys.clear()
        self.inputs.close()
        self.pulse()
        self.arm_button.configure(state='disabled')
        self.dropdown.configure(state='disabled')

    def refresh(self):
        view = self.bridge.output()
        if view.robots != self.rows:
            selected = self.inputs.robot
            self.rows = view.robots
            self.dropdown.configure(values=tuple(f'{r.name} [{r.robot_id:012x}]'+('' if r.available else ' — unavailable') for r in self.rows))
            index = next((i for i, r in enumerate(self.rows) if r.robot_id == getattr(selected, 'robot_id', None)), -1)
            if index >= 0:
                self.dropdown.current(index)
                self.inputs.select(self.rows[index])
            else:
                self.dropdown.set('')
                self.inputs.select(None)
        if self.inputs.armed and (self.inputs.serial <= view.rejected_serial or view.closed):
            self.keys.clear()
        prefix = 'Armed — awaiting arrows. ' if self.inputs.armed and not self.inputs.keys else ''
        self.status.set(prefix+view.status)
        enabled = (not self.closing and not view.closed and not view.busy
                   and self.inputs.robot is not None and self.inputs.robot.available)
        self.arm_button.configure(state='normal' if enabled else 'disabled')
        self.pulse()
        if self.closing and not self.thread.is_alive():
            self.thread.join()
            self.root.destroy()
            return
        self.root.after(20, self.refresh)


def launch(endpoint, credential):
    import tkinter as tk
    root = tk.Tk()
    bridge = Bridge()
    thread = threading.Thread(target=worker, args=(bridge, endpoint, credential), name='teleop-client', daemon=False)
    window = Window(root, bridge, thread)
    thread.start()
    try:
        root.mainloop()
    finally:
        # Handles programmatic mainloop exit as well as the window close button.
        bridge.input(replace(bridge.read(), closing=True, armed=False, keys=frozenset()))
        thread.join()
