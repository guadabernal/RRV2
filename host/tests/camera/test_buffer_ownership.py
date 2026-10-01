"""Production camera ownership, metadata and drain faults; no hardware involved."""
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASE = runpy.run_path(str(Path(__file__).with_name("test_lifecycle.py")))


def build_binary(build, enabled, sanitizer="address,undefined"):
    arduino = BASE["ARDUINO"].replace("extern uint32_t nowMs, freeHeap;", "extern uint32_t nowMs, freeHeap;\nextern uint64_t nowUsFake;")
    arduino = arduino.replace("nowMs += ms;", "nowMs += ms; nowUsFake += uint64_t(ms) * 1000;")
    camera = BASE["CAMERA"]
    a = camera.index("inline camera_fb_t *esp_camera_fb_get()")
    b = camera.index("inline void esp_camera_fb_return", a)
    camera = camera[:a] + r'''
extern camera_fb_t fakeFrame;
extern void (*getHook)();
inline camera_fb_t *esp_camera_fb_get() {
 assert(locked && driverAllocated && !frameBorrowed); ++frameGets;
 if (!frameOk) return nullptr;
 frameBorrowed = true;
 if (getHook) getHook();
 return &fakeFrame;
}
''' + camera[b:]
    http = BASE["HTTP"].replace("extern int starts80, starts81, errors, chunks;", "extern int starts80, starts81, errors, chunks, failChunk;")
    http = http.replace("++chunks; return httpd_resp_send(r, b, n);", "++chunks; if (chunks == failChunk) return ESP_FAIL; return httpd_resp_send(r, b, n);")
    for name, text in {"Arduino.h": arduino, "esp_camera.h": camera, "esp_http_server.h": http,
                       "esp_timer.h": '#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowUsFake); }\n'}.items():
        (build / name).write_text(text)
    pins = "Y2 Y3 Y4 Y5 Y6 Y7 Y8 Y9 XCLK PCLK VSYNC HREF SIOD SIOC".split()
    (build / "board_config.h").write_text("\n".join(f"#define CAM_{pin}_PIN {i}" for i, pin in enumerate(pins)))
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler
    out = build / "buffers"
    # Include the actual source in the harness TU: test only counter exhaustion and
    # interrupted-publication states without adding production test hooks.
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-pthread",
                             f"-fsanitize={sanitizer}", "-fno-omit-frame-pointer", f"-DCAMERA_OV={enabled}",
                             "-I", str(build), "-I", str(ROOT / "include"), "-I", str(ROOT),
                             str(ROOT / "host/tests/camera/buffer_harness.cpp"), "-o", str(out)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return out


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_binary(tmp_path_factory.mktemp("camera-buffer"), 1)


@pytest.mark.parametrize("psram", [False, True], ids=["dram", "psram"])
@pytest.mark.parametrize("scenario", [
    "lease", "pause", "drain-timeout", "drain-late-release", "idle", "reset-generation", "busy-release",
    "snapshot-busy", "deadline-before", "deadline-after", "init-late", "limit-bytes",
    "invalid-length", "invalid-null", "invalid-head", "invalid-tail", "invalid-width",
    "invalid-height", "invalid-format", "invalid-seconds", "invalid-micros",
    "invalid-future", "invalid-overflow", "invalid-short", "acquisition-gap",
    "stream-pause", "stream-failure1", "stream-failure2", "stream-failure3", "capture-disconnect",
    "driver-busy", "counter-exhaustion", "snapshot-stress",
])
def test_buffer_ownership(binary, psram, scenario):
    result = subprocess.run([str(binary), scenario, "1" if psram else "0"], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_disabled_buffers(tmp_path):
    binary = build_binary(tmp_path, 0)
    result = subprocess.run([str(binary), "disabled", "0"], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_snapshot_thread_safety(tmp_path):
    binary = build_binary(tmp_path, 1, "thread")
    result = subprocess.run([str(binary), "snapshot-stress", "0"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
