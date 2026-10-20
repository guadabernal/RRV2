"""Export bounded public facts from a linked ESP32S3 target and its exact images."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from .schema import ConfigValidationError, canonical_bytes

SYMBOL = b"rrv2_build_descriptor"
DESCRIPTOR = struct.Struct("<8sII24s24s24s12s12s16s6I8s8s8s16s32sI")
PIN = struct.Struct("<20sI")
PARTITION = struct.Struct("<HBBII16sI")
LAYOUT_LABELS = ("nvs", "otadata", "app0", "app1", "spiffs", "coredump")
MAX_ARTIFACT = 32 * 1024 * 1024


def require(condition, reason):
    if not condition:
        raise ConfigValidationError(reason)


def read_file(path, limit=MAX_ARTIFACT):
    path = Path(path).absolute()
    require(not any(p.is_symlink() for p in (path, *path.parents)), "artifact: symlink forbidden")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "artifact: byte limit")
    return data


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def word_hash(words):
    value = 2166136261
    for word in words:
        for byte in struct.pack("<I", word):
            value = ((value ^ byte) * 16777619) & 0xffffffff
    return f"{value:08x}"


def _text(raw):
    head, separator, tail = raw.partition(b"\0")
    require(separator and not any(tail), "build descriptor: unterminated or padded string")
    try:
        text = head.decode("ascii")
    except UnicodeError:
        raise ConfigValidationError("build descriptor: ASCII required") from None
    require(text and all(c.isalnum() or c == "_" or c == "-" for c in text),
            "build descriptor: invalid public string")
    return text


def extract_descriptor(elf):
    require(52 <= len(elf) <= MAX_ARTIFACT and elf[:7] == b"\x7fELF\x01\x01\x01",
            "ELF: little-endian ELF32 required")
    h = struct.unpack_from("<HHIIIIIHHHHHH", elf, 16)
    kind, machine, version, _, phoff, shoff, _, ehsize, phsize, phnum, shsize, shnum, shstr = h
    require((kind, machine, version, ehsize, phsize, shsize) == (2, 94, 1, 52, 32, 40)
            and 0 < phnum <= 64 and 0 < shnum <= 4096, "ELF: unsupported target or tables")

    def span(offset, size):
        require(0 <= offset <= len(elf) and 0 <= size <= len(elf) - offset, "ELF: invalid bounds")
        return elf[offset:offset + size]

    span(phoff, phnum * phsize)
    span(shoff, shnum * shsize)
    sections = [struct.unpack_from("<10I", elf, shoff + i * shsize) for i in range(shnum)]
    matches = []
    for section in sections:
        _, stype, _, _, offset, size, link, _, _, entrysize = section
        if stype != 2:
            continue
        require(entrysize == 16 and size % 16 == 0 and link < shnum, "ELF: invalid symbol table")
        strings = sections[link]
        require(strings[1] == 3, "ELF: invalid string table")
        table = span(strings[4], strings[5])
        symbols = span(offset, size)
        for at in range(0, size, 16):
            name, address, length, info, _, index = struct.unpack_from("<IIIBBH", symbols, at)
            require(name < len(table), "ELF: invalid symbol name")
            if table[name:].split(b"\0", 1)[0] == SYMBOL:
                matches.append((address, length, info, index))
    require(len(matches) == 1, "ELF: exactly one retained build symbol required")
    address, length, info, index = matches[0]
    require(info == 0x11 and 0 < index < shnum and length == 996, "ELF: invalid build symbol")
    section = sections[index]
    require(shstr < shnum, "ELF: invalid section names")
    names = sections[shstr]
    section_names = span(names[4], names[5])
    require(section_names[section[0]:].split(b"\0", 1)[0] == b".flash.rodata"
            and section[1] == 1 and section[2] & 2
            and section[3] <= address and address + length <= section[3] + section[5],
            "ELF: descriptor must be in allocated flash rodata")
    offset = section[4] + address - section[3]
    loads = [struct.unpack_from("<8I", elf, phoff + i * phsize) for i in range(phnum)]
    require(any(p[0] == 1 and p[2] <= address and address + length <= p[2] + p[4]
                and offset == p[1] + address - p[2] for p in loads),
            "ELF: descriptor is not loadable")
    return span(offset, length)


def descriptor_facts(raw):
    require(len(raw) == 996, "build descriptor: size")
    values = DESCRIPTOR.unpack_from(raw)
    require(values[:3] == (b"RRV2BLD\0", 1, 996), "build descriptor: magic/version")
    board, variant, manifest, imu, camera, topology = map(_text, values[3:9])
    internal, budget, tof, protocol, psram, flash = values[9:15]
    mode, frequency, flash_size, memory = map(_text, values[15:19])
    digest, count = values[19:]
    require(variant in ("rrv2", "rrv2_wt901", "rrv2_cam", "rrv2_cam_nocam")
            and board in ("plus", "cam") and manifest == "rrv2-control-v1"
            and imu in ("bno085", "wt901", "none") and camera in ("ov3660", "none")
            and topology in ("decoder", "one_lpn", "per_bus")
            and 1 <= count <= 32 and tof in (2, 3) and protocol in (0, 1, 2)
            and psram in (0, 1) and internal == 65536 and budget in (0, 1048576),
            "build descriptor: unsupported facts")
    cam_board = variant.startswith("rrv2_cam")
    require(board == ("cam" if cam_board else "plus") and tof == (2 if cam_board else 3)
            and imu == {"rrv2": "bno085", "rrv2_wt901": "wt901"}.get(variant, "none")
            and camera == ("ov3660" if variant == "rrv2_cam" else "none")
            and budget == (1048576 if cam_board else 0),
            "build descriptor: inconsistent variant inventory")
    require(mode in ("dio", "dout", "qio", "qout") and frequency in ("20m", "26m", "40m", "80m")
            and flash_size in ("8MB", "16MB") and flash == int(flash_size[:-2]) * 1024 * 1024
            and memory in ("qio_opi", "qio_qspi", "dio_qspi", "opi_opi", "opi_qspi"),
            "build descriptor: unsupported image settings")
    pins = []
    for i in range(count):
        role, value = PIN.unpack_from(raw, DESCRIPTOR.size + PIN.size * i)
        pins.append(dict(role=_text(role), value=value))
    require(len({p["role"] for p in pins}) == count
            and not any(raw[DESCRIPTOR.size + PIN.size * count:]), "build descriptor: invalid pins")
    sensors = [dict(id=chr(65 + i), kind="tof") for i in range(tof)]
    if imu != "none":
        sensors.append(dict(id="IMU", kind="imu"))
    if camera != "none":
        sensors.append(dict(id="CAM", kind="camera"))
    return dict(board=board, variant=variant, manifest_revision=manifest, imu_driver=imu,
                camera_driver=camera, topology=topology, sensors=sensors, pins=pins,
                pin_map_revision="pins-v1-" + word_hash(p["value"] for p in pins),
                internal_budget_bytes=internal, psram_budget_bytes=budget,
                protocol_mode=protocol, psram_support=bool(psram), configured_flash_bytes=flash,
                image_settings=dict(chip="esp32s3", flash_mode=mode, flash_frequency=frequency,
                                    flash_size=flash_size, memory_type=memory),
                partitions_sha256=digest.hex())


def partition_facts(raw, flash_bytes):
    require(len(raw) == 3072, "partitions: expected 3072-byte table")
    entries = []
    for offset in range(0, len(raw), 32):
        block = raw[offset:offset + 32]
        if block[:2] == b"\xeb\xeb":
            require(block[2:16] == b"\xff" * 14
                    and block[16:] == hashlib.md5(raw[:offset]).digest()
                    and raw[offset + 32:] == b"\xff" * (len(raw) - offset - 32),
                    "partitions: checksum or padding mismatch")
            break
        magic, kind, subtype, address, size, label, flags = PARTITION.unpack(block)
        require(magic == 0x50aa and size > 0 and address >= 0x9000
                and address + size <= flash_bytes and flags in (0, 1),
                "partitions: malformed or out of flash")
        entries.append(dict(label=_text(label), type=kind, subtype=subtype,
                            address=address, size=size, flags=flags))
    else:
        raise ConfigValidationError("partitions: checksum required")
    by_name = {p["label"]: p for p in entries}
    require(len(by_name) == len(entries) and {"nvs", "app0"} <= by_name.keys(),
            "partitions: duplicate or missing labels")
    require((by_name["nvs"]["type"], by_name["nvs"]["subtype"]) == (1, 2)
            and (by_name["app0"]["type"], by_name["app0"]["subtype"]) == (0, 16),
            "partitions: unsupported application or NVS type")
    ordered = sorted(entries, key=lambda p: p["address"])
    require(all(a["address"] + a["size"] <= b["address"] for a, b in zip(ordered, ordered[1:])),
            "partitions: overlap")
    words = [by_name.get(name, {}).get(field, 0xffffffff)
             for name in LAYOUT_LABELS for field in ("address", "size")]
    return entries, "layout-v1-" + word_hash(words)


def _manifest(descriptor, partitions, hashes):
    facts = descriptor_facts(descriptor)
    require(sha256(partitions) == facts["partitions_sha256"], "partitions: descriptor digest mismatch")
    entries, layout = partition_facts(partitions, facts["configured_flash_bytes"])
    return dict(format="rrv2.build.v1", evidence_kind="compiled_target", target_architecture="xtensa-esp32s3",
                descriptor_hex=descriptor.hex(), partitions_hex=partitions.hex(),
                facts=dict(facts, flash_layout_revision=layout, partitions=entries),
                artifacts=hashes, exporter="rrv2.build.v1", image_tool="esptool-4.11.0",
                runtime_capacity="unavailable", deployment="unobserved")


def validate_manifest(value):
    try:
        hashes = value["artifacts"]
        require(set(hashes) == {"elf_sha256", "image_sha256", "partitions_sha256"}
                and all(type(v) is str and len(v) == 64 and bytes.fromhex(v).hex() == v
                        for v in hashes.values()), "build manifest: invalid hashes")
        expected = _manifest(bytes.fromhex(value["descriptor_hex"]),
                             bytes.fromhex(value["partitions_hex"]), hashes)
        require(hashes["partitions_sha256"] == expected["facts"]["partitions_sha256"]
                and canonical_bytes(value) == canonical_bytes(expected), "build manifest: content mismatch")
        return expected
    except (KeyError, TypeError, ValueError):
        raise ConfigValidationError("build manifest: invalid content") from None


def export_build(elf_path, image_path, partitions_path, esptool_path):
    elf, image, partitions = (read_file(p) for p in (elf_path, image_path, partitions_path))
    descriptor = extract_descriptor(elf)
    manifest = _manifest(descriptor, partitions, dict(elf_sha256=sha256(elf),
                         image_sha256=sha256(image), partitions_sha256=sha256(partitions)))
    facts = manifest["facts"]
    require(len(image) <= next(p["size"] for p in facts["partitions"] if p["label"] == "app0"),
            "image: exceeds app0 partition")
    tool = Path(esptool_path).absolute()
    read_file(tool)
    try:
        version = subprocess.run([sys.executable, str(tool), "version"], capture_output=True,
                                 timeout=10, check=True).stdout.decode()
        require(version.splitlines()[-1] == "4.11.0", "image: esptool 4.11.0 required")
        settings = facts["image_settings"]
        with tempfile.TemporaryDirectory(prefix=".rrv2-export-", dir=Path(elf_path).absolute().parent) as temp:
            # Convert the bytes inspected above so concurrent input changes cannot alter the proof.
            source, output = Path(temp) / "firmware.elf", Path(temp) / "firmware.bin"
            source.write_bytes(elf)
            subprocess.run([sys.executable, str(tool), "--chip", "esp32s3", "elf2image",
                            "--flash_mode", settings["flash_mode"], "--flash_freq", settings["flash_frequency"],
                            "--flash_size", settings["flash_size"], "-o", str(output), str(source)],
                           capture_output=True, timeout=30, check=True)
            require(read_file(output) == image, "image: ELF regeneration mismatch")
    except (subprocess.SubprocessError, UnicodeError, IndexError):
        raise ConfigValidationError("image: pinned esptool conversion failed") from None
    return manifest
