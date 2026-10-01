# Controlled radio experiments — physical outcomes unvalidated

This procedure and the offline tooling prepare human experiments. No trial has
been run by this task. Compilation and fake SDK results do not validate RF,
antenna selection, supply integrity, range or conference performance.

## Plan and preserve evidence

Run from the repository root, without a robot connection:

```sh
python3 scripts/radio/experiment.py matrix --seed 41 --repeats 3 > trials.csv
python3 scripts/radio/experiment.py header > observations.csv
python3 scripts/radio/experiment.py summarize observations.csv > summary.json
```

The matrix randomizes the six conditions within each repetition: baseline, camera
on, host Wi-Fi uplink, greater AP distance, busier channel, and approved lower
supply condition. Exactly one factor changes from baseline per trial. Keep the
other four constant. Record actual distance, camera capture/delivery rate,
host uplink interface, channel occupancy source and supply voltage/current in a
separate trial manifest. The labels `far`, `busy` and `approved_low` are plans,
not calibrated values or instructions to induce a brownout. A qualified operator
must choose safe conditions; unavailable conditions stay unvalidated.

For every trial retain start/end UTC, host monotonic span, plan seed, trial ID,
firmware commit/build/board, resolved configuration hash/revision, host software
and OS versions, AP model/firmware, anonymous site label, distance/orientation,
antenna assembly evidence, sample duration, warm-up interval and abort reason.
Keep original read-only diagnostic exports separately with hashes. Never include
SSID credentials, fleet tokens, private configuration files or raw frame payloads.
Use an existing approved diagnostic export; this script adds no fleet endpoint,
collector subscription or hardware control. In-process host diagnostics are
described in [host-diagnostics.md](host-diagnostics.md).

## Numeric observation format

Use the exact CSV header emitted by `header`. Each row belongs to one trial,
robot, original boot (blank for unknown legacy boot) and original session; elapsed
seconds must not regress within that identity. ACK latency is measured from host
first write to accepted ACK receipt. STATE/ToF gaps are host-visible accepted
receipt gaps, not acquisition age or radio packet loss. Record each measured
latency/gap once; do not repeatedly copy a cached maximum or fabricate a zero for
missing observations. RSSI is optional and must be -127..-1 dBm.

Disconnect reason is the shared numeric reason 0..10 and SDK code is the original
signed code, both optional. `event_loss` is the number of newly lost retained
events since the previous export, not a cumulative counter to repeat on every
row. Preserve historical identities from RRD1 records rather than relabeling
them with the current transport envelope. Deduplicate replayed event IDs before
manual numeric extraction and retain those IDs in the original export. Do not
infer a cause merely from a timestamp correlation.

The report keeps identities separate, counts missing samples explicitly, and
reports lower median, nearest-rank p95 and maximum of submitted observations.
At most 50,000 rows, 1,024 identity groups and 2,048 characters per physical line
are admitted. Larger trials must be split with documented time ranges; never
silently truncate. This is offline bounded analysis of operator-supplied numeric
evidence, not automatic capture or an independent validation of that evidence.

## Settings, antenna and host isolation

1. Start with the approved baseline, motors disabled/stopped and camera off.
   Compare power save `none`, `min_modem` and `max_modem` in separate trial sets.
   Verify requested value, API return code and driver readback independently.
2. Keep HT20 explicit. Unsupported bandwidth or driver rejection is a failed
   application, not evidence that the requested value was used. Never change AP
   width/channel automatically as part of this procedure.
3. Sweep only permitted TX power within the device/regulatory limits. Preserve
   requested dBm and actual driver quarter-dBm/quantized readback separately.
   A successful call is not measured radiated power or an antenna health result.
4. Compare DHCP and an operator-approved nonconflicting static address in separate
   sets. Record acceptance and acquired-IP evidence separately. Fixed BSSID or
   channel is an association hint, not proof of better reliability. Record whether
   the attempt used the hint or the explicit dynamic-scan fallback. A failed
   static configuration must not be described as applied or silently become DHCP.
5. With power removed, a qualified operator checks the correct antenna connector,
   seating, cable condition, board-specific antenna path and enclosure orientation
   against the board documentation. Avoid transmitting into an unverified antenna
   path. Software RSSI alone cannot verify the assembly.
6. Hold the AP and robot setup constant while comparing wired and Wi-Fi host
   uplinks. Record the OS-reported selected route/interface without changing it;
   stop rather than modifying route/firewall/router settings. Host scheduler and
   subscriber backlog metrics distinguish host delays from radio hypotheses.
7. Repeat the isolated camera/distance/congestion/supply matrix, preserve all
   failures and compare within matched trial blocks. Never call a static address,
   fixed BSSID, higher power or disabled sleep a cure from these software tests.

Native JSON write/idle/heartbeat deadline projection is not part of this card.
Only the accepted connect-timeout projection controls that existing configurable
deadline; the network-owned send-progress/peer defaults remain separate (Q008).
Actual radio projection/application is pending REQ-T10a-1 at this checkpoint.
