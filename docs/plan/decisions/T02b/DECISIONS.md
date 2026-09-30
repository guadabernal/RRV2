# T02b decision proposals

- T02b-D1: Compile sensor lifecycle/acquisition as a separate `sensors/service.cpp` translation unit, with main-owned log/ACK/banner/USB/LED callbacks. Preserve each existing setup/loop invocation point, task, delay, retry, sequence counter and timestamp location.
- T02b-D2: Keep unchanged driver APIs under `include/sensors/` with legacy forwarding headers; compile only the ToF driver for the `tofinit` bench target. Move all three driver implementations byte-for-byte.
- T02b-D3: Expose the existing configuration cache and primary sensor only as synchronous legacy USB compatibility handles, alongside read-only status accessors. Do not claim new concurrency/snapshot semantics; safe contracts are frozen at T21a/T02g, and acquisition scheduling changes belong to T11b.
- T02b-D4: Characterize the separately compiled production service and actual ToF topology code using native fake hardware; verify full envelope bytes independently in Python. Preserve known baseline quirks rather than repairing them in extraction.
