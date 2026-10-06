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

Native JSON write/idle/heartbeat deadline projection is not part of this implementation.
Only the accepted connect-timeout projection controls that existing configurable
deadline; the network-owned send-progress/peer defaults remain separate.

## Implemented native application boundary

The accepted `FeatureHooks.read_config` projection now supplies the actual
committed radio request to `beginRadio` at startup and each new application-owned
association attempt. An online connection keeps its previous radio settings:
activation of a new configuration does **not** reconfigure radio mid-session.
Its radio settings take effect at the next association attempt or reboot. A
TCP-only reconnect does not operate the radio. Applied radio revision can thus
legitimately differ from the latest active control revision.

For a present valid active radio request, the caller applies DHCP/static
addressing, passes channel/BSSID hints to `WiFi.begin`, then applies and reads
back power save, HT20 and maximum TX power. Every SDK return is checked. Failed
addressing never silently becomes DHCP. Malformed/mismatched/inactive projection,
unsupported TX power, failed calls or inconsistent readbacks prevent TCP admission
for that attempt even if a GOT_IP event arrives. Partial driver changes are not
claimed rolled back; the attempt remains unavailable until the existing deadline
and retry path. Absent unconfigured legacy projections retain compile-time radio
behavior, explicitly labelled unverified legacy. Losing an already configured
projection does not silently downgrade to that legacy path.

The pinned platform is espressif32 7.0.1, Arduino-ESP32 2.0.17 framework
`3.20017.241212+sha.dcc1105b` / IDF 4.4.7. Read-only source evidence:

- `libraries/WiFi/src/WiFiSTA.cpp:393–405`: `config` calls
  `set_esp_interface_ip`; its `_useStaticIp` flag becomes true on success.
- `libraries/WiFi/src/WiFiGeneric.cpp:86–122`: that helper stops DHCP, writes
  the provided address information, and **restarts DHCP when address is zero**.
  `_useStaticIp=true` then prevents `begin` from repeating interface setup; it
  does not turn the zero-address request into a usable static address.
- `tools/sdk/esp32s3/include/esp_wifi/include/esp_wifi.h:930–952`: TX setter
  accepts quarter-dBm 8..84, with stepped output bands. The schema permits 0..20
  dBm; this consumer explicitly rejects requests below 2 dBm and floors other
  requests to a quarter-dBm upper bound. The documented output bands are
  8..19→8, 20..27→20, 28..33→28, 34..43→34, 44..51→44, 52..55→52,
  56..59→56, 60..65→60, 66..71→66, 72..79→72 and 80..84→80.
  A readback from 8 through the requested bound is accepted; lower country/PHY
  limits and quantization may reduce it. `verified` means accepted calls,
  matching PS/HT20 and a safe power-bound readback, **not exact requested power,
  measured radiated power, association success or physical calibration**.

The existing fixed 10-second association/IP window includes the pinned SDK's
one-time bootstrap subattempt. No event extends it. Expiry selects the existing
equal-jitter backoff; cancellation remains `disconnect(false,false)` at expiry
and before the next application begin, and failed cancellation cannot start a
new attempt. A hinted attempt that reached `begin` gets explicit dynamic-scan
fallback only at this boundary: subsequent attempts clear channel/BSSID hints
while preserving the exact DHCP/static request. Fallback stays selected until a
new full configuration revision or reboot. No scan task, extra retry scheduler,
credential erase or radio-off operation is introduced.

## Requested settings and diagnostics

Network-owner-loop `fleetRadioSettings()` (include `network/radio_settings.h`)
returns a bounded detached status. `revision` identifies the request captured at
that attempt; `applied_revision` is present only after successful application
and safe readback. It does not track a later active configuration. `attempted_us`
is the original device observation time. Missing PS/bandwidth readback is -1;
missing TX readback is zero with its attempted/result fields, never 0 dBm proof.
There are no credential, IP or BSSID bytes in this status.

`RRR1 radio` is a bounded, best-effort latest-status LOG after WELCOME. It includes
original boot/attempt time, request revision/hash, outcome, `applied`, static/hint/
fallback flags, requested and observed power/PS/width, and attempted/result
fields. Outcome values are legacy=0, rejected=1, failed=2, verified=3. Its eight
result positions are address, begin, PS set, HT20 set, TX set, PS get, HT20 get,
TX get; attempted-mask bit positions match that order. Address result is the
Arduino bool wrapper mapped to success0/failure1, begin is its `wl_status_t`,
and remaining results are original `esp_err_t` codes. Untouched slots are not
successful operations. LOG admission respects control reserves and creates no
recursive drop event under pressure. A disconnect rearms the latest status with
its original time/revision; intermediate statuses may be superseded, and LOG
delivery is not a retained history or a guaranteed fair sensor/log stream.

Bounded RRD1 retained events separately identify configuration rejection,
address/begin/PS/width/power failure, readback mismatch, verified application and
dynamic-scan fallback. Original SDK codes remain numeric; wrapper bool failures
and comparisons use application-source events without invented errno. Existing
redacted replay/loss behavior is unchanged. Failed offline attempts may therefore
be observed later as retained failure events even though the latest RRR1 report
describes a succeeding attempt. No new remote read endpoint is implied.

## Software resource evidence

ESP32-S3 target object inspection on the actual CAM mode2 build gives 152 bytes
for `radioStatus`, 40 for the captured revision and three one-byte flags (195
bytes of new named static state; linker alignment is additional). The compiler
inlines `reportRadio` into `fleetPoll`: the complete caller's own frame is 1,008
bytes, including its 512-byte report buffer, 65-byte hash and other locals/call
arguments. `beginRadio` has a 352-byte own frame; detached status copying has
a 32-byte own frame. SDK/newlib callee frames are additional; these figures are
not whole-task stack high water or measured hardware execution time. Existing
native stack checks retain their 1,536-byte per-function bound.

Final dummy-credential builds report default Plus RAM 195,992 / flash 1,000,913
bytes and default CAM RAM 195,704 / flash 1,078,849 bytes. Actual opt-in Plus mode1
uses RAM 203,080 / flash 1,001,629; CAM mode2 uses RAM 202,792 / flash 1,079,581.
All twelve default environments and both opt-in builds pass. Builds do not
measure antenna performance, runtime stack peaks or physical supply safety.
