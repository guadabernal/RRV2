"""Native Build parity and opt-in real PlatformIO artifact pairing checks."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

from rrv2.config import build_manifest as bm
from rrv2.config.schema import ConfigValidationError

ROOT = Path(__file__).resolve().parents[3]
TARGETS = ("rrv2", "rrv2_wt901", "rrv2_cam", "rrv2_cam_nocam")


@pytest.mark.parametrize("flags,variant,imu,camera,count,budget", [
    ([], "rrv2", "bno085", "none", 21, 0),
    (["-DRRV2_IMU_WT901"], "rrv2_wt901", "wt901", "none", 15, 0),
    (["-DRRV2_BOARD_CAM"], "rrv2_cam", "none", "ov3660", 28, 1048576),
    (["-DRRV2_BOARD_CAM", "-DRRV2_NO_CAMERA"], "rrv2_cam_nocam", "none", "none", 14, 1048576),
])
def test_native_build_and_descriptor_share_effective_values(tmp_path, flags, variant, imu, camera, count, budget):
    (tmp_path / "Arduino.h").write_text("""
#pragma once
#include <stdint.h>
struct Esp {
 uint32_t getFlashChipSize(){return 12345678;}
 uint32_t getPsramSize(){return 0;}
};
static Esp ESP;
""")
    (tmp_path / "esp_partition.h").write_text("""
#pragma once
#include <stdint.h>
constexpr int ESP_PARTITION_TYPE_ANY=-1, ESP_PARTITION_SUBTYPE_ANY=-1;
struct esp_partition_t {uint32_t address,size;};
inline const esp_partition_t *esp_partition_find_first(int,int,const char*){return nullptr;}
""")
    main = tmp_path / "main.cpp"
    main.write_text("""
#include "control/build_facts.h"
#include <cstdio>
int main(){
 auto b=control::configuration::buildFacts();
 printf("%s %s %s %s %lu %lu %lu %lu %lu\\n",b.variant,b.imu,b.camera,b.pin_map,
  (unsigned long)b.flash_bytes,(unsigned long)b.psram_bytes,(unsigned long)b.internal_bytes,
  (unsigned long)b.psram_budget,(unsigned long)rrv2_build_descriptor.pin_count);
}
""")
    binary = tmp_path / "build"
    command = [shutil.which("clang++") or shutil.which("g++"), "-std=c++11", "-Wall", "-Wextra", "-Werror",
               "-I", str(tmp_path), "-I", str(ROOT / "include"),
               str(ROOT / "src/control/build_facts.cpp"), str(main), "-o", str(binary), *flags]
    compiled = subprocess.run(command, capture_output=True, text=True)
    assert compiled.returncode == 0, compiled.stderr
    output = subprocess.check_output([binary], text=True).split()
    assert output[:3] == [variant, imu, camera]
    assert output[4:] == ["12345678", "0", "65536", str(budget), str(count)]
    baseline_pin = output[3]
    compiled = subprocess.run([*command, "-DPIN_R_PWM=17"], capture_output=True, text=True)
    assert compiled.returncode == 0, compiled.stderr
    changed = subprocess.check_output([binary], text=True).split()
    assert changed[3] != baseline_pin and changed[:3] == output[:3] and changed[4:] == output[4:]


@pytest.mark.skipif(not os.environ.get("RRV2_PIO_CORE"), reason="set RRV2_PIO_CORE for real firmware builds")
def test_actual_production_and_ota_pairing_and_changed_partition_rebuild(tmp_path):
    core = Path(os.environ["RRV2_PIO_CORE"])
    tool = core / "packages/tool-esptoolpy/esptool.py"
    config = tmp_path / "platformio.ini"
    builds = tmp_path / "build"
    text = (ROOT / "platformio.ini").read_text().replace(
        "default_envs = rrv2", f"default_envs = rrv2\nbuild_dir = {builds}")
    config.write_text(text)
    env = dict(os.environ, PLATFORMIO_CORE_DIR=str(core), PYTHONDONTWRITEBYTECODE="1")
    def run(*targets):
        result = subprocess.run([sys.executable, "-m", "platformio", "run", "-c", str(config),
                                 *(arg for name in targets for arg in ("-e", name))],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        (tmp_path / f"build-{len(list(tmp_path.glob('build-*.log')))}.log").write_text(result.stdout + result.stderr)
        assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]

    def export(target):
        directory = builds / target
        return bm.export_build(directory / "firmware.elf", directory / "firmware.bin",
                               directory / "partitions.bin", tool)
    def retain(target, name):
        retained = tmp_path / "retained" / name
        retained.mkdir(parents=True)
        for filename in ("firmware.elf", "firmware.bin", "partitions.bin", "firmware.map"):
            shutil.copyfile(builds / target / filename, retained / filename)
        manifest = export(target)
        (retained / "build.json").write_text(json.dumps(manifest, sort_keys=True))
        return manifest
    targets = [name for target in TARGETS for name in (target, target + "_ota")]
    run(*targets)
    manifests = {target: retain(target, target) for target in targets}
    (tmp_path / "manifests.json").write_text(json.dumps(manifests, sort_keys=True))
    for target in TARGETS:
        assert manifests[target]["facts"] == manifests[target + "_ota"]["facts"]
        assert manifests[target]["facts"]["variant"] == target
        assert manifests[target]["facts"]["protocol_mode"] == 0
        assert manifests[target]["runtime_capacity"] == "unavailable"
    assert len({manifests[target]["facts"]["pin_map_revision"] for target in TARGETS}) == 4
    native = builds / "rrv2_wt901"
    for image, partitions in (
        (builds / "rrv2_cam/firmware.bin", native / "partitions.bin"),
        (native / "firmware.bin", builds / "rrv2_cam/partitions.bin"),
    ):
        with pytest.raises(ConfigValidationError):
            bm.export_build(native / "firmware.elf", image, partitions, tool)
    raw_elf = (native / "firmware.elf").read_bytes()
    bad = bytearray(raw_elf)
    struct.pack_into("<H", bad, 18, 62)
    with pytest.raises(ConfigValidationError):
        bm.extract_descriptor(bad)
    stripped = tmp_path / "stripped.elf"
    shutil.copyfile(native / "firmware.elf", stripped)
    strip = next((core / "packages/toolchain-xtensa-esp32s3/bin").glob("*-strip"))
    subprocess.run([strip, "--strip-all", stripped], check=True, capture_output=True)
    with pytest.raises(ConfigValidationError, match="retained build symbol"):
        bm.extract_descriptor(stripped.read_bytes())
    partition_csv = tmp_path / "partitions.csv"
    original_csv = (core / "packages/framework-arduinoespressif32/tools/partitions/default_16MB.csv").read_text()
    partition_csv.write_text(original_csv)
    config.write_text(text.replace("board_build.partitions = default_16MB.csv",
                                   f"board_build.partitions = {partition_csv}"))
    run("rrv2_wt901")
    before = retain("rrv2_wt901", "partition-before")
    old_partitions = tmp_path / "old-partitions.bin"
    old_partitions.write_bytes((native / "partitions.bin").read_bytes())
    partition_csv.write_text(original_csv.replace("0x360000", "0x350000"))
    run("rrv2_wt901")
    after = retain("rrv2_wt901", "partition-after")
    assert before["facts"]["partitions_sha256"] != after["facts"]["partitions_sha256"]
    assert before["facts"]["flash_layout_revision"] != after["facts"]["flash_layout_revision"]
    assert before["artifacts"]["image_sha256"] != after["artifacts"]["image_sha256"]
    with pytest.raises(ConfigValidationError, match="descriptor digest mismatch"):
        bm.export_build(native / "firmware.elf", native / "firmware.bin", old_partitions, tool)
    config.write_text(text.replace("-DRRV2_IMU_WT901", "-DRRV2_IMU_WT901 -DPIN_R_PWM=17 -DRRV2_PROTOCOL_MODE=1"))
    run("rrv2_wt901")
    override = retain("rrv2_wt901", "pin-protocol-override")
    assert override["facts"]["pins"][0] == dict(role="right_pwm", value=17)
    assert override["facts"]["pin_map_revision"] != manifests["rrv2_wt901"]["facts"]["pin_map_revision"]
    assert override["facts"]["protocol_mode"] == 1
    run("bringup", "conntest", "tofinit", "camtest")
    for target in ("bringup", "conntest", "tofinit", "camtest"):
        with pytest.raises(ConfigValidationError, match="retained build symbol"):
            bm.extract_descriptor((builds / target / "firmware.elf").read_bytes())
