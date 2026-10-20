# Regression tests

From the repository root, using the existing project environment:

```sh
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
```

The suite exercises wire/config validation, networking and recovery, camera capture,
safety, mapping primitives and the persistent API/teleop. Native C++ harnesses use
fake SDKs; browser behavior checks use Node.js. Python 3.12, a C++ compiler and Node.js
must be available. Tests use loopback sockets: permission failures binding 127.0.0.1
are environmental, not robot failures (17 such false failures occurred previously).

Use a test directory or file with the same command for focused changes. The
`foundation/` directory retains shared native fakes and compatibility regressions;
`contracts/` checks public data and API invariants. Neither establishes hardware
calibration, actual radio performance or thermal safety.

Migration-document checks, synthetic selector/oracle tests and repeated distribution
reinstallation have been removed. Real recovery, timing, invalid input and safety
regressions remain. CI runs this suite once; there is no separate orchestration gate.

Provisioning tests use synthetic declarations and loopback peers. The optional
actual-build suite compiles all twelve environments and checks eight production
exports, partition relinking, pin overrides, v2 opt-in, and mismatched artifacts:

```sh
RRV2_PIO_CORE="$PLATFORMIO_CORE_DIR" PYTHONPATH=host python -m pytest -q -p no:cacheprovider \
  --basetemp=data/provision-build-tests host/tests/contracts/test_provision_build.py
```

The build suite uses an isolated build directory below the supplied test
directory and never flashes firmware. Without `RRV2_PIO_CORE`, its actual-build
case is explicitly skipped; native fake Build-parity cases still run.
