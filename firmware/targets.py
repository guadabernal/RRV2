"""Before a build that asks for more targets a zone: SparkFun's platform.h sets VL53L5CX_NB_TARGET_PER_ZONE with no
#ifndef round it, which would undo the flag. Put one round it, in this environment's own copy of the library."""
from pathlib import Path

Import("env")  # noqa: F821

path = Path(env.subst("$PROJECT_LIBDEPS_DIR"), env["PIOENV"], "SparkFun VL53L5CX Arduino Library", "src", "platform.h")  # noqa: F821
text = path.read_text(encoding="utf-8", errors="surrogateescape")
lines = text.split("\n")
at = next((i for i, line in enumerate(lines) if line.split()[:2] == ["#define", "VL53L5CX_NB_TARGET_PER_ZONE"]), None)
if at is None:
    raise SystemExit(f"{path}: no VL53L5CX_NB_TARGET_PER_ZONE to give way to the build flag")
if "#ifndef VL53L5CX_NB_TARGET_PER_ZONE" not in text:
    lines[at:at + 1] = ["#ifndef VL53L5CX_NB_TARGET_PER_ZONE", lines[at], "#endif"]
    path.write_text("\n".join(lines), encoding="utf-8", errors="surrogateescape", newline="")
