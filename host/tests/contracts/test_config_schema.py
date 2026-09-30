"""Configuration contract checks; no application loading, sockets or hardware."""
import copy
import hashlib
import json
import math
from pathlib import Path
import socket
import sys

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.exceptions import NoSuchResource

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.config import schema

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "host/tests/fixtures/config"
EXAMPLES = [*ROOT.glob("configs/hardware/*.json"),
            *ROOT.glob("configs/robots/examples/*.json"),
            *ROOT.glob("configs/experiments/examples/*.json"),
            *FIXTURES.glob("*.resolved.json")]


def read(path):
    return json.loads(path.read_text())


@pytest.fixture
def resolved():
    return read(FIXTURES / "cam.resolved.json")


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_examples_are_valid_detached_nonoperational_documents(path):
    document = read(path)
    before = copy.deepcopy(document)
    schema.validate_document(document)
    assert document == before
    if document["kind"] == "resolved":
        assert document["hardware_evidence"]["status"] == "unvalidated"
        assert document["calibration"]["evidence"]["status"] == "unvalidated"
        for name in ("motion", "camera", "memory", "radio"):
            assert document["policy"][name]["evidence"]["status"] == "unvalidated"


def test_offline_schema_meta_validation_and_references(monkeypatch):
    def denied(*args, **kwargs):
        pytest.fail("schema validation attempted network access")
    monkeypatch.setattr(socket, "socket", denied)
    schema._validators.cache_clear()
    for path in schema.SCHEMA_ROOT.glob("*.schema.json"):
        Draft202012Validator.check_schema(read(path))
    for path in EXAMPLES:
        schema.validate_document(read(path))
    with pytest.raises(NoSuchResource):
        Registry().get_or_retrieve("https://rrv2.invalid/unknown")


@pytest.mark.parametrize("kind,path", [("hardware", "configs/hardware/cam.example.json"),
                                      ("robot", "configs/robots/examples/cam.json"),
                                      ("experiment", "configs/experiments/examples/cam.json"),
                                      ("resolved", "host/tests/fixtures/config/cam.resolved.json")])
def test_missing_root_fields_and_unknown_keys(kind, path):
    original = read(ROOT / path)
    for key in original:
        invalid = copy.deepcopy(original)
        del invalid[key]
        with pytest.raises(schema.ConfigValidationError):
            schema.validate_document(invalid, kind)
    invalid = dict(original, password="DO-NOT-ECHO")
    with pytest.raises(schema.ConfigValidationError) as error:
        schema.validate_document(invalid)
    assert "DO-NOT-ECHO" not in str(error.value)


@pytest.mark.parametrize("path,value", [
    ("schema_version", 2), ("schema_version", True), ("kind", "future"),
    ("identity.robot_key", "0000000000000000"),
    ("calibration.drive.left.encoder_sign", 0), ("calibration.drive.right.motor_sign", True),
    ("calibration.drive.track_width_m", 0), ("calibration.drive.left.counts_per_rev", 1.5),
    ("calibration.sensors.0.base_from_sensor.translation_m", [0, 0]),
    ("calibration.sensors.0.base_from_sensor.rotation_xyzw", [0, 0, 0, 0]),
    ("calibration.sensors.0.base_from_sensor.rotation_xyzw", [0, 0, 0, 1.00001]),
    ("calibration.sensors.0.tof.max_range_m", 0),
    ("calibration.sensors.0.tof.rows", 4),
    ("calibration.sensors.0.tof.exclude_bottom_rows", 8),
    ("calibration.sensor_roles.left", "missing"),
    ("calibration.sensors.1.id", "A"), ("calibration.sensors.0.id", "missing"),
    ("calibration.sensors.0.kind", "imu"),
    ("policy.fleet.capacity", 17), ("policy.network.transport_idle_ms", 300),
    ("policy.network.heartbeat_ms", 10000), ("policy.network.reserved_control_bytes", 8192),
    ("policy.motion.remote_lease_ms", 5000), ("policy.motion.renewal_ms", 300),
    ("policy.motion.local_watchdog_ms", 301), ("policy.motion.min_pwm", 60),
    ("policy.camera.delivery_hz", 3), ("policy.camera.frame_buffers", 0),
    ("policy.memory.camera_copy_bytes", 1), ("policy.memory.internal_bytes", 70000),
    ("policy.memory.psram_bytes", 1048577), ("policy.memory.local_grid_bytes", 1048576),
    ("compiled.psram_bytes", 0), ("compiled.camera_driver", "none"),
    ("compiled.imu_driver", "wt901"), ("compiled.sensors.1.id", "A"),
    ("policy.streams.imu_hz", 10), ("policy.controller.kff", 1),
    ("policy.controller.kp", 1), ("policy.controller.ki", 10),
    ("policy.controller.cruise_speed_mps", .3), ("policy.controller.min_speed_mps", .2),
    ("policy.radio.bandwidth_mhz", 40), ("policy.radio.address_mode", "static"),
    ("policy.radio.bssid", "password"), ("policy.radio.channel", 15),
    ("policy.radio.tx_power_dbm", 21), ("policy.motion.max_speed_mps", None),
])
def test_semantic_and_structural_rejections(resolved, path, value):
    node = resolved
    parts = path.split(".")
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    node[parts[-1]] = value
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(resolved)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, 2**53, 10**400, (1, 2), {1: 2}, "\ud800"])
def test_non_json_and_nonfinite_rejected_at_any_depth(resolved, value):
    resolved["calibration"]["sensors"][0]["base_from_sensor"]["translation_m"][0] = value
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(resolved)


def test_nested_unknown_keys_and_pin_or_secret_overrides(resolved):
    for target in (resolved["compiled"], resolved["calibration"]["drive"], resolved["policy"]["radio"]):
        target["pins"] = {"motor": 42}
        with pytest.raises(schema.ConfigValidationError):
            schema.validate_document(resolved)
        del target["pins"]
    experiment = read(ROOT / "configs/experiments/examples/cam.json")
    for key in ("compiled", "calibration", "identity", "wifi_password", "fleet_token"):
        experiment["overrides"][key] = {}
        with pytest.raises(schema.ConfigValidationError):
            schema.validate_document(experiment)
        del experiment["overrides"][key]


def test_camera_disabled_and_no_psram_envelopes():
    plain = read(FIXTURES / "plus-wt901.resolved.json")
    plain["policy"]["camera"]["enabled"] = True
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(plain)
    plain = read(FIXTURES / "plus-wt901.resolved.json")
    plain["policy"]["memory"]["psram_bytes"] = 1
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(plain)
    nocam = read(FIXTURES / "cam-nocam.resolved.json")
    nocam["policy"]["memory"]["camera_copy_bytes"] = 1
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(nocam)


def test_radio_atomic_replacement_static_and_return_to_dhcp(resolved):
    static = copy.deepcopy(resolved["policy"]["radio"])
    static.update(address_mode="static", bssid="02:00:00:00:00:01", channel=6,
                  static_ipv4={"address": "192.0.2.10", "gateway": "192.0.2.1", "netmask": "255.255.255.0"})
    resolved["policy"]["radio"] = static
    schema.validate_document(resolved)
    experiment = read(ROOT / "configs/experiments/examples/cam.json")
    experiment["overrides"]["radio"] = {"address_mode": "dhcp"}
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(experiment)
    dhcp = read(FIXTURES / "cam.resolved.json")["policy"]["radio"]
    experiment["overrides"]["radio"] = dhcp
    schema.validate_document(experiment)
    resolved["policy"]["radio"] = copy.deepcopy(dhcp)  # Contract: whole-object replacement.
    schema.validate_document(resolved)
    assert "static_ipv4" not in resolved["policy"]["radio"]
    assert "bssid" not in resolved["policy"]["radio"]
    for key, value in (("address", "999.1.1.1"), ("gateway", "198.51.100.1"),
                       ("address", "192.0.2.0"), ("netmask", "255.0.255.0")):
        invalid = copy.deepcopy(static)
        invalid["static_ipv4"][key] = value
        resolved["policy"]["radio"] = invalid
        with pytest.raises(schema.ConfigValidationError):
            schema.validate_document(resolved)


def test_float_boundary_values_preserve_legacy_gain_domain(resolved):
    resolved["policy"]["controller"].update(kff=math.nextafter(1, 0), kp=math.nextafter(1, 0), ki=math.nextafter(10, 0))
    schema.validate_document(resolved)


def test_hash_profile_golden_numbers_and_unicode():
    value = {"z": -0.0, "a": [1.0, .1, 1e-7, True, "é", "\n"]}
    expected = b'{"a":[1,0.1,1e-07,true,"\xc3\xa9","\\n"],"z":0}'
    assert schema.canonical_bytes(value) == expected
    assert schema.canonical_bytes(dict(reversed(list(value.items())))) == expected
    assert schema.canonical_bytes({"z": 0, "a": [1, .1, 1e-7, True, "é", "\n"]}) == expected
    with pytest.raises(schema.ConfigValidationError):
        schema.canonical_bytes({"data": "a" * 65536})
    cycle = []; cycle.append(cycle)
    with pytest.raises(schema.ConfigValidationError):
        schema.canonical_bytes(cycle)


def test_resolved_golden_hash_and_provenance_sensitivity(resolved):
    golden = (FIXTURES / "cam.canonical.json").read_bytes()
    assert schema.canonical_bytes(resolved) == golden
    expected = (FIXTURES / "cam.sha256").read_text().strip()
    assert hashlib.sha256(golden).hexdigest() == schema.config_hash(resolved) == expected
    reordered = dict(reversed(list(resolved.items())))
    assert schema.config_hash(reordered) == expected
    for path in (("sources", "robot", "revision"), ("calibration", "revision")):
        changed = copy.deepcopy(resolved)
        target = changed
        for key in path[:-1]: target = target[key]
        target[path[-1]] += 1
        assert schema.config_hash(changed) != expected
    with pytest.raises(schema.ConfigValidationError):
        schema.config_hash(read(ROOT / "configs/robots/examples/cam.json"))


def test_fixed_layering_fixture_pins_precedence_and_no_fallback():
    for variant in ("plus-bno085", "plus-wt901", "cam", "cam-nocam"):
        hardware = read(ROOT / f"configs/hardware/{variant}.example.json")
        robot = read(ROOT / f"configs/robots/examples/{variant}.json")
        experiment = read(ROOT / f"configs/experiments/examples/{variant}.json")
        resolved = read(FIXTURES / f"{variant}.resolved.json")
        assert hardware["defaults"]["motion"]["max_speed_mps"] == .2
        assert robot["overrides"]["motion"]["max_speed_mps"] == .18
        assert experiment["overrides"]["motion"]["max_speed_mps"] == resolved["policy"]["motion"]["max_speed_mps"] == .15
        assert resolved["compiled"] == hardware["compiled"]
        assert resolved["calibration"] == robot["calibration"]
        assert resolved["identity"] == robot["identity"]
        assert resolved["policy"]["network"] == hardware["defaults"]["network"]
    cam = read(FIXTURES / "cam.resolved.json")
    assert cam["calibration"]["sensor_roles"] == {"left": "B", "right": "A"}
    assert cam["calibration"]["sensors"][0]["base_from_sensor"]["rotation_xyzw"][2] < 0
    assert cam["calibration"]["sensors"][1]["base_from_sensor"]["rotation_xyzw"][2] > 0


def test_legacy_loader_behavior_remains_independent(tmp_path, monkeypatch):
    from rrv2.config.profiles import load_profiles
    def unexpected(*args, **kwargs):
        pytest.fail("legacy profile loading activated the new schema contract")
    monkeypatch.setattr(schema, "validate_document", unexpected)
    monkeypatch.setattr(schema, "config_hash", unexpected)
    source = tmp_path / "legacy.json"
    source.write_text(json.dumps({"robots": {"ABCDEF123456": {"name": "Legacy test", "calibrated": False, "camera_url": "http://192.0.2.1:81/stream"}}}))
    profiles = load_profiles(source)
    assert list(profiles) == ["abcdef123456"]
    assert profiles["abcdef123456"].name == "Legacy test"
    assert profiles["abcdef123456"].camera_url == "http://192.0.2.1:81/stream"
    assert profiles["abcdef123456"].calibrated is False


@pytest.mark.parametrize("key", ["000000000001", "ffffffffffff", "1000000000000", "ffffffffffffffff"])
def test_identity_matches_existing_wire_normalization(resolved, key):
    import fleet_protocol as wire
    resolved["identity"]["robot_key"] = key
    schema.validate_document(resolved)
    assert key == wire.robot_key(int(key, 16))


@pytest.mark.parametrize("key", ["000000000000", "0000000000000001", "0ffffffffffff", "ABCDEF123456", "1", "10000000000000000"])
def test_identity_rejects_noncanonical_or_out_of_range_keys(resolved, key):
    resolved["identity"]["robot_key"] = key
    with pytest.raises(schema.ConfigValidationError):
        schema.validate_document(resolved)
