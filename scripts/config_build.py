"""Bind the retained build descriptor to the actual generated partition binary."""
import hashlib
import json
from pathlib import Path

Import("env")

if not env.get("RRV2_BUILD_CONFIGURED"):
    env["RRV2_BUILD_CONFIGURED"] = True
    env.Append(CPPPATH=[env.subst("$BUILD_DIR")], CPPDEFINES=["RRV2_BUILD_DESCRIPTOR"])
    env.Append(LINKFLAGS=["-Wl,-u,rrv2_build_descriptor"])
else:
    settings = dict(
        FLASH_BYTES=int(env.BoardConfig().get("upload.flash_size")[:-2]) * 1024 * 1024,
        FLASH_SIZE=env.BoardConfig().get("upload.flash_size"),
        FLASH_MODE=env.subst("${__get_board_flash_mode(__env__)}"),
        FLASH_FREQUENCY=env.subst("${__get_board_f_image(__env__)}"),
        MEMORY_TYPE=env.subst("${__get_board_memory_type(__env__)}"),
    )


    def generate(source, target, env):
        digest = hashlib.sha256(Path(str(source[0])).read_bytes()).digest()
        text = "#pragma once\n"
        for name, value in settings.items():
            text += "#define RRV2_BUILD_" + name + " " + json.dumps(value) + "\n"
        text += "#define RRV2_BUILD_PARTITION_DIGEST {" + ",".join(map(str, digest)) + "}\n"
        Path(str(target[0])).write_text(text)


    header = env.Command(
        "$BUILD_DIR/rrv2_build_generated.h",
        ["$BUILD_DIR/partitions.bin", env.Value(json.dumps(settings, sort_keys=True))],
        generate,
    )
    env.Depends("$BUILD_DIR/src/control/build_facts.cpp.o", header)
