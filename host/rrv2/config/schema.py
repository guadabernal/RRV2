"""Offline v1 contract validation and hashing; never loads or activates profiles."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import ipaddress
import json
import math
from pathlib import Path
from importlib.resources import files

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

# Editable/source runs use the authoritative repository documents; wheels carry
# byte-identical copies selected by the build manifest. Neither uses HTTP lookup.
_SOURCE_SCHEMAS = Path(__file__).resolve().parents[3] / "contracts" / "config"
SCHEMA_ROOT = (_SOURCE_SCHEMAS if _SOURCE_SCHEMAS.is_dir()
               else files("rrv2").joinpath("_schemas"))
KINDS = ("hardware", "robot", "experiment", "resolved")
MAX_INTEGER = 2**53 - 1
MAX_DOCUMENT_BYTES = 65536


class ConfigValidationError(ValueError):
    """Invalid public configuration; messages report paths, never input values."""


def _require(condition, path, reason):
    if not condition:
        raise ConfigValidationError(f"{path}: {reason}")


def _normalized(value, depth=0):
    _require(depth <= 32, "$", "maximum nesting exceeded")
    if type(value) is dict:
        _require(all(type(k) is str and k.isascii() for k in value), "$", "ASCII string keys required")
        return {k: _normalized(v, depth + 1) for k, v in value.items()}
    if type(value) is list:
        return [_normalized(v, depth + 1) for v in value]
    if type(value) in (int, float):
        _require(math.isfinite(value) if type(value) is float else True, "$", "finite numbers required")
        _require(abs(value) <= MAX_INTEGER, "$", "number exceeds exact integer domain")
        return int(value) if type(value) is float and value.is_integer() else value
    _require(type(value) in (str, bool, type(None)), "$", "JSON values required")
    if type(value) is str:
        _require(not any(0xD800 <= ord(c) <= 0xDFFF for c in value), "$", "Unicode scalar strings required")
    return value


def canonical_bytes(value):
    """RRV2-PYJSON-1: Python 3.12 JSON, sorted keys, finite normalized numbers."""
    data = json.dumps(_normalized(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")
    _require(len(data) <= MAX_DOCUMENT_BYTES, "$", "document exceeds 65536 canonical bytes")
    return data


@lru_cache(maxsize=1)
def _validators():
    schemas = [json.loads((SCHEMA_ROOT / f"{name}.schema.json").read_text())
               for name in ("common", *KINDS)]
    registry = Registry()  # No retrieve callback: unknown references cannot use the network.
    for schema in schemas:
        Draft202012Validator.check_schema(schema)
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    return {kind: Draft202012Validator(schema, registry=registry)
            for kind, schema in zip(KINDS, schemas[1:])}


def _unique(sensors, path):
    ids = [sensor["id"] for sensor in sensors]
    _require(len(ids) == len(set(ids)), path, "duplicate sensor identity")


def _calibration(cal):
    _unique(cal["sensors"], "$.calibration.sensors")
    tof_ids = {s["id"] for s in cal["sensors"] if s["kind"] == "tof"}
    _require(set(cal["sensor_roles"].values()) <= tof_ids, "$.calibration.sensor_roles", "roles must reference calibrated ToF sensors")
    for sensor in cal["sensors"]:
        path = "$.calibration.sensors." + sensor["id"]
        q = sensor["base_from_sensor"]["rotation_xyzw"]
        _require(abs(sum(v * v for v in q) - 1) <= 1e-6, path, "unit quaternion required")
        _require(("tof" in sensor) == (sensor["kind"] == "tof"), path, "ToF model must match sensor kind")
        if "tof" in sensor:
            tof = sensor["tof"]
            _require(tof["rows"] == tof["columns"], path, "square ToF grid required")
            _require(tof["min_range_m"] < tof["max_range_m"], path, "invalid range interval")
            _require(tof["exclude_bottom_rows"] < tof["rows"], path, "cannot exclude entire grid")


def _compiled(compiled):
    _unique(compiled["sensors"], "$.compiled.sensors")
    _require(compiled["psram_budget_bytes"] <= compiled["psram_bytes"], "$.compiled", "PSRAM budget exceeds capacity")
    variant = compiled["variant"]
    camera = variant == "rrv2_cam"
    expected_imu = {"rrv2": "bno085", "rrv2_wt901": "wt901"}.get(variant, "none")
    kinds = [s["kind"] for s in compiled["sensors"]]
    _require(compiled["imu_driver"] == expected_imu, "$.compiled", "IMU driver does not match variant")
    _require(compiled["camera_driver"] == ("ov3660" if camera else "none"), "$.compiled", "camera driver does not match variant")
    _require(kinds.count("camera") == int(camera) and kinds.count("imu") == int(expected_imu != "none"), "$.compiled.sensors", "sensor inventory does not match drivers")
    _require(kinds.count("tof") == (2 if variant.startswith("rrv2_cam") else 3), "$.compiled.sensors", "ToF inventory does not match variant")


def _policy(policy, compiled=None):
    # Sparse overrides get local pair checks; complete resolved policy gets every check.
    def order(section, low, high, strict=False):
        values = policy.get(section, {})
        if low in values and high in values:
            _require(values[low] < values[high] if strict else values[low] <= values[high],
                     "$.policy." + section, f"{low} must be {'below' if strict else 'at most'} {high}")
    for args in [("network", "heartbeat_ms", "transport_idle_ms", True),
                 ("network", "reconnect_min_ms", "reconnect_max_ms"),
                 ("network", "reserved_control_bytes", "outgoing_queue_bytes", True),
                 ("motion", "renewal_ms", "remote_lease_ms", True),
                 ("motion", "local_watchdog_ms", "remote_lease_ms"),
                 ("motion", "min_pwm", "max_pwm"), ("camera", "delivery_hz", "capture_hz")]:
        order(*args)
    order("controller", "min_speed_mps", "cruise_speed_mps")
    radio = policy.get("radio", {})
    if "static_ipv4" in radio:
        try:
            static = radio["static_ipv4"]
            net = ipaddress.IPv4Network(f"{static['address']}/{static['netmask']}", strict=False)
            _require(all(ipaddress.IPv4Address(static[k]) in net and ipaddress.IPv4Address(static[k]) not in (net.network_address, net.broadcast_address) for k in ("address", "gateway")), "$.policy.radio", "static hosts must be in subnet")
        except ipaddress.AddressValueError:
            raise ConfigValidationError("$.policy.radio: invalid IPv4 address") from None
        except ipaddress.NetmaskValueError:
            raise ConfigValidationError("$.policy.radio: invalid IPv4 netmask") from None
    if compiled is None:
        return
    _require(("static_ipv4" in radio) == (radio["address_mode"] == "static"), "$.policy.radio", "static settings must match address mode")
    _require(policy["controller"]["cruise_speed_mps"] <= policy["motion"]["max_speed_mps"], "$.policy.controller", "cruise speed exceeds motion ceiling")
    network, motion, streams, camera, memory = (policy[k] for k in ("network", "motion", "streams", "camera", "memory"))
    _require(network["transport_idle_ms"] > motion["remote_lease_ms"], "$.policy", "transport timeout must not define motion lease")
    _require(memory["internal_bytes"] <= compiled["internal_budget_bytes"] and memory["psram_bytes"] <= compiled["psram_budget_bytes"], "$.policy.memory", "allocation exceeds compiled envelope")
    reserved = network["outgoing_queue_bytes"] + sum(memory[k] for k in ("local_grid_bytes", "observation_buffer_bytes", "camera_copy_bytes"))
    _require(reserved <= memory["internal_bytes"] + memory["psram_bytes"], "$.policy.memory", "reservations exceed allocated memory")
    kinds = {s["kind"] for s in compiled["sensors"]}
    _require("imu" in kinds or streams["imu_hz"] == 0, "$.policy.streams", "IMU unavailable")
    if camera["enabled"]:
        _require("camera" in kinds, "$.policy.camera", "camera unavailable")
        _require(all(camera[k] > 0 for k in ("capture_hz", "delivery_hz", "max_jpeg_bytes", "frame_buffers", "max_clients", "thermal_limit_c")), "$.policy.camera", "enabled camera needs explicit positive budgets")
        _require(memory["camera_copy_bytes"] >= camera["max_jpeg_bytes"] * (camera["frame_buffers"] + 1), "$.policy.memory", "camera buffers and one retained copy must fit")
    else:
        _require(all(camera[k] == 0 for k in ("capture_hz", "delivery_hz", "max_jpeg_bytes", "frame_buffers", "max_clients")) and memory["camera_copy_bytes"] == 0, "$.policy.camera", "disabled camera must have zero workload and buffers")


def validate_document(document, kind=None):
    """Validate one detached JSON value, raising ConfigValidationError; no mutation.

    Layer references and override application belong to T03b. This validates a
    complete resolved document, not its provenance against source documents.
    """
    canonical_bytes(document)  # Reject non-JSON/nonfinite/oversized input before schema checks.
    _require(type(document) is dict, "$", "object required")
    kind = document.get("kind") if kind is None else kind
    _require(type(kind) is str and kind in KINDS, "$.kind", "unsupported document kind")
    error = next(_validators()[kind].iter_errors(document), None)
    if error is not None:
        path = "$" + "".join(f".{part}" for part in error.absolute_path)
        raise ConfigValidationError(f"{path}: schema constraint {error.validator}")
    if kind in ("hardware", "resolved"):
        _compiled(document["compiled"])
        _policy(document["defaults" if kind == "hardware" else "policy"], document["compiled"])
    if kind in ("robot", "resolved"):
        key = document["identity"]["robot_key"]
        _require(int(key, 16) != 0 and key == f"{int(key, 16):012x}", "$.identity.robot_key", "canonical nonzero wire identity required")
        _calibration(document["calibration"])
    if kind in ("robot", "experiment"):
        _policy(document["overrides"])
    if kind == "resolved":
        slots = {(s["id"], s["kind"]) for s in document["compiled"]["sensors"]}
        sensors = {(s["id"], s["kind"]) for s in document["calibration"]["sensors"]}
        _require(slots == sensors, "$.calibration.sensors", "calibration must exactly cover compiled inventory")


def config_hash(resolved):
    """Return SHA-256 hex of validated resolved RRV2-PYJSON-1 bytes."""
    validate_document(resolved, "resolved")
    return hashlib.sha256(canonical_bytes(resolved)).hexdigest()
