# Current status, 2026-10-19

Implemented: separated firmware/host subsystems, validated layered JSON
configuration with durable activation, independent Wi-Fi/TCP recovery, bounded
telemetry queues, camera request recovery and fanout, local acquisition/grid/safety,
and an authenticated loopback API with standalone arrow-key teleop and raw
STATE/IMU/per-sensor ToF subscriptions. Sensor publication preserves original
receipt and source provenance, separates delivery-loss stages, and releases
subscription and client state on teardown. Sensor uint64 fields use decimal
strings; legacy observations leave unavailable provenance absent.

Recent performance fixes rate-limit diagnostic enrichment, preserve normal IMU
batches, distinguish loss causes, reduce buffer sizes and cache mounting geometry.
They recover about 19.3 KiB of static RAM. The earlier reported loop rate and free
heap have not been remeasured on hardware; see [performance notes](docs/control/firmware-performance.md).

Remaining limitations:

- Native `sensors::sampleStamp()` returns false. Authentic v2 ToF/IMU emission through
  that path is unavailable; `invalid_metadata` counts it separately from queue pressure.
- The persistent API publishes health/config/registry and sensor observations.
  Reset, navigation and map-query operations remain unsupported.
- Typed mapping and recording can block the host event loop under CPU/disk load.
  Persistent merged maps, storage isolation, outage replay, obstacle-aware fleet
  planning and multi-robot coordination remain unfinished.
- No candidate-generation or complete compiled-manifest export CLI exists.
  Configuration examples do not constitute calibration evidence.
- Live Tk visual QA and physical calibration, stopping/cliff response, radio,
  camera thermal and stack/heap qualification remain pending.

Recorded hardware is three Plus/WT901 robots and one Sense/OV3660 camera robot.
Robot 2 has historical tilt issues; robot 3 has placeholder calibration, a failed
right encoder and severe IMU tilt. These records are not current physical findings.
See [inventory](docs/inventory/recorded-fleet.json) before assuming readiness.

See [HANDOFF.md](HANDOFF.md) for next steps and validation evidence.
