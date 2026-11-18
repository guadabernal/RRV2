# Shape detection

Robots move around a space (possibly the maze) and work out where the IR emitters are, from the ambient IR
each ToF zone reads. Every ToF packet carries each zone's ambient (kcps/SPAD) along with its range, so this
needs nothing from the firmware or link that exploring does not.

- Bench tests: **Start ToF recording** on the website's Test tab writes `data/tof/<run>.csv`; open it in the
  ToF LED viewer (the website's `/tof_led.html`) or draw it with `python shape/analysis/tof.py`.
- Moving trials: `python web/server.py --record shape` keeps every ToF frame with the encoders and IMU in
  `data/runs/`.
- `data/notes.md` says what each recording and run was. Figures go in `figures/`.
