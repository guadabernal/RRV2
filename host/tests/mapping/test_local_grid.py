"""Native kernel/oracles and actual configured control/sensor/grid integration.

No hardware or physical-calibration evidence.
"""
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import struct
from types import SimpleNamespace

import pytest

from rrv2.config.schema import canonical_bytes
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.estimation.odometry import Odometry
from rrv2.mapping.geometry import Geometry, SensorGeometry, geometry_from_snapshot
from rrv2.protocol.types import Revision
import fleet_protocol

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def kernel(tmp_path_factory):
    compiler = shutil.which('clang++')
    assert compiler, 'clang++ is required for native sanitizer tests'
    binary = tmp_path_factory.mktemp('local-grid') / 'grid'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-g',
                    '-I', str(ROOT / 'include'), str(ROOT / 'src/estimation/local_grid.cpp'),
                    str(Path(__file__).with_name('grid_harness.cpp')), '-o', str(binary)],
                   check=True, capture_output=True, text=True)
    return binary


def run(kernel, case, text=''):
    return subprocess.run([str(kernel), case], input=text, text=True, capture_output=True,
                          check=True, timeout=10).stdout


@pytest.mark.parametrize('case', ['unknown', 'rays', 'roll', 'clipped', 'aging',
                                 'batch_atomic', 'fences', 'memory', 'config_reset', 'maximum', 'exhaustion',
                                 'odom_gap', 'odom_jump', 'odom_half', 'odom_history',
                                 'odom_wrap', 'odom_invalid', 'project_atomic', 'decode_bounds', 'metadata'])
def test_native_sanitized_boundaries(kernel, case):
    run(kernel, case)


@pytest.mark.parametrize('seed', range(8))
def test_native_encoder_replay_matches_actual_host_odometry(kernel, seed):
    rng = random.Random(seed)
    profile = SimpleNamespace(imu_heading=False, encoder_sign_left=1, encoder_sign_right=1,
                              wheel_diameter_left_m=1/math.pi, wheel_diameter_right_m=1/math.pi,
                              counts_per_rev_left=1000, counts_per_rev_right=1000,
                              track_width_m=.1, wheel_speed_at_full_pwm_mps=10)
    oracle = Odometry(profile)
    l = r = 0
    data, expected = [], []
    for i in range(1, 61):
        l += rng.randint(-10, 10)
        r += rng.randint(-10, 10)
        oracle.update(l, r, i*20)
        data.append(f'{i} {i*20000} {l} {r}')
        expected.append((oracle.pose.x_m, oracle.pose.y_m, oracle.pose.heading_rad))
    actual = [tuple(map(float, row.split())) for row in run(kernel, 'odom', '\n'.join(data)).splitlines()]
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got == pytest.approx(want, abs=2e-13)


@pytest.mark.parametrize('rows', [4, 8])
@pytest.mark.parametrize('axis', ['row', 'column'])
@pytest.mark.parametrize('sign', [-1, 1])
@pytest.mark.parametrize('layout', ['plus-bno085', 'cam'])
def test_native_projection_replays_actual_calibrated_host_geometry(kernel, rows, axis, sign, layout):
    doc = json.loads((ROOT / f'host/tests/fixtures/config/{layout}.resolved.json').read_text())
    for sensor in doc['calibration']['sensors']:
        if sensor['kind'] == 'tof':
            sensor['tof'].update(rows=rows, columns=rows, horizontal_axis=axis,
                                 horizontal_sign=sign, vertical_sign=-sign, exclude_bottom_rows=1)
    raw = canonical_bytes(doc)
    snapshot = ConfigSnapshot(int(doc['identity']['robot_key'], 16),
                              Revision(1, doc['calibration']['revision'], hashlib.sha256(raw).digest()),
                              raw, doc, 'active')
    geometry = geometry_from_snapshot(snapshot)
    for sensor in geometry.sensors:
        distances = [600+(i%4)*100 for i in range(rows*rows)]
        statuses = [5 if i%3 == 0 else 9 if i%3 == 1 else 0 for i in range(rows*rows)]
        frame = dict(sensor=sensor.slot, dist=distances, status=statuses)
        expected = geometry.project(frame)
        values = [rows, sensor.exclude_bottom_rows, int(axis == 'row'), sign, -sign,
                  *sensor.origin, *(x for row in sensor.rotation for x in row),
                  sensor.horizontal_fov_rad, sensor.vertical_fov_rad, sensor.min_range_m,
                  sensor.max_range_m, sensor.range_scale, sensor.range_offset_m,
                  *(x for pair in zip(distances, statuses) for x in pair)]
        result = run(kernel, 'project', ' '.join(map(str, values))).splitlines()
        assert int(result[0]) == len(expected)
        for row, ray in zip(result[1:], expected):
            assert list(map(float, row.split())) == pytest.approx(
                [*ray.origin[:2], *ray.hit[:2], ray.weight*10], abs=2e-13)


def test_memory_accounting_includes_owner_and_both_backings(kernel):
    owner, odometry, total = map(int, run(kernel, 'maximum').split())
    print(f'grid owner={owner}, odometry history owner={odometry}, max grid+two buffers={total} bytes')
    assert total == owner + 2*256*256
    assert owner < 1024 and odometry < 2048


def ranging_body(rows=8, targets=4, tag=b'calibrated-test'):
    zones = rows*rows
    header = struct.pack('<BBIIbBBBBBBBBBBB', 1, 1, 2**32-1, 23, -128,
                         zones, targets, 0, 255, 1, 4, 1, 0, 10, 10, len(tag))
    zone_bytes = b''.join(struct.pack('<IIB', 2**32-1-z, 0x10203040+z, z % (targets+1))
                          for z in range(zones))
    target_bytes = b''.join(struct.pack('<IHhBB', 0xfedcba98-z*targets-t, 65535-z,
                                       (700+z*5 if t == 0 else -32768 if t == 1 else 32767),
                                       (5 if z % 3 == 0 else 9 if z % 3 == 1 else 0) if t == 0 else 5,
                                       (z+t)%256)
                            for z in range(zones) for t in range(targets))
    return header + tag + zone_bytes + target_bytes


def decoded(kernel, body, slot=0, rows=8, mode='decode'):
    return run(kernel, mode, f'{slot} {rows}\n'+body.hex(' ')).splitlines()


@pytest.mark.parametrize('rows', [4, 8])
@pytest.mark.parametrize('targets', [1, 2, 3, 4])
@pytest.mark.parametrize('slot', [0, 1, 2])
def test_full_native_body_matches_actual_host_decoder(kernel, rows, targets, slot):
    body = ranging_body(rows, targets, b'\xc2\xb5-case')
    expected = fleet_protocol.unpack_tof(bytes([slot])+body)
    result = decoded(kernel, body, slot, rows)
    header = list(map(int, result[0].split()))
    fields = ['seq', 'esp_millis', 'silicon_temp', 'resolution', 'targets_per_zone', 'led_state',
              'led_duty', 'led_transition', 'sharpener', 'target_order', 'ranging_mode',
              'integration_ms', 'ranging_freq']
    assert header == [slot, *(expected[k] for k in fields), len(expected['tag'].encode())]
    assert bytes.fromhex(result[1]).decode() == expected['tag']
    for z, line in enumerate(result[2:]):
        assert list(map(int, line.split())) == [expected[k][z] for k in ('amb', 'spads', 'ntgt')] + [
            expected[k][z][t] for t in range(targets) for k in ('sig', 'sigma', 'dist', 'status', 'refl')]
    sensor = SensorGeometry('A', slot, (0, 0, 0), ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
                            rows, 'column', 1, 1, .8, .4, 0, 4, 1, 0, 0)
    rays = Geometry(None, (sensor,)).project(expected)  # pure oracle, no config/readiness claim
    projected = decoded(kernel, body, slot, rows, 'decoded_project')
    assert int(projected[0]) == len(rays)
    for line, ray in zip(projected[1:], rays):
        assert list(map(float, line.split())) == pytest.approx([*ray.origin[:2], *ray.hit[:2], ray.weight*10], abs=2e-13)


@pytest.mark.parametrize('change', [lambda b: b[:21], lambda b: b[:-1], lambda b: b+b'\0',
                                  lambda b: b'\2'+b[1:], lambda b: b[:1]+b'\2'+b[2:],
                                  lambda b: b[:11]+b'\x20'+b[12:], lambda b: b[:12]+b'\0'+b[13:],
                                  lambda b: b[:12]+b'\5'+b[13:], lambda b: b[:21]+b'\x21'+b[22:]])
def test_malformed_native_body_rejected_like_host_unchanged(kernel, change):
    body = change(ranging_body())
    with pytest.raises(fleet_protocol.WireError):
        fleet_protocol.unpack_tof(b'\0'+body)
    assert decoded(kernel, body) == ['invalid']


def test_native_slot_shape_and_opaque_tag_semantics(kernel):
    body = ranging_body(tag=b'\xff\x00'+b'a'*30)
    expected = fleet_protocol.unpack_tof(b'\2'+body)
    assert expected['tag'].startswith('\ufffd\x00')
    assert bytes.fromhex(decoded(kernel, body, 2)[1]) == body[22:54]
    with pytest.raises(fleet_protocol.WireError):
        fleet_protocol.unpack_tof(b'\3'+body)
    assert decoded(kernel, body, 3) == ['invalid']
    assert decoded(kernel, body, rows=4, mode='decoded_project') == ['invalid']


@pytest.fixture(scope='module')
def service_binary(tmp_path_factory):
    import importlib.util
    spec = importlib.util.spec_from_file_location('grid_application_provider', ROOT / 'host/tests/control/test_acquisition_configuration.py')
    provider = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(provider)
    projection = provider.projection_binary.__wrapped__(tmp_path_factory)
    original_module = provider.module
    def with_grid_source(name, relative):
        value = original_module(name, relative)
        if relative == 'host/tests/foundation/test_sensor_extraction.py':
            value.SPARK = value.SPARK.replace('bool getRangingData(VL53L5CX_ResultsData *) { record("read"); return readOk; }',
                'bool getRangingData(VL53L5CX_ResultsData *out) { record("read"); if(readOk) { for(unsigned z=0;z<64;++z) {out->nb_target_detected[z]=1;out->distance_mm[z]=500;out->target_status[z]=5;} } return readOk; }')
            compile_native = value.compile_native
            def compile_grid(build, name, source, actual_source, flags):
                return compile_native(build, name, source, actual_source,
                                      [*flags, str(ROOT / 'src/estimation/local_grid.cpp')])
            value.compile_native = compile_grid
        return value
    provider.module = with_grid_source
    provider.INTEGRATED_MAIN = provider.INTEGRATED_MAIN.split('int main(int argc')[0] + SERVICE_MAIN
    binary = provider.integrated_binary.__wrapped__(tmp_path_factory, projection)
    return binary, projection


GRID_LOCAL_SELECTION = r'''
#include <type_traits>
#define GRID_LOCAL_STRING_(x) #x
#define GRID_LOCAL_STRING(x) GRID_LOCAL_STRING_(x)
#ifdef RRV2_CONTROL_LOCAL_API
static_assert(sizeof(GRID_LOCAL_STRING(RRV2_CONTROL_LOCAL_API))==2 &&
 (GRID_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='0'||GRID_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='1'),
 "RRV2_CONTROL_LOCAL_API must be literal0 or1");
#endif
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
static_assert(std::is_same<decltype(&control::startLocal),protocol::Result(*)()>::value,"startLocal signature");
static_assert(std::is_same<decltype(&control::serviceLocal),void(*)()>::value,"serviceLocal signature");
static_assert(std::is_same<decltype(&control::transportRetired),protocol::Result(*)()>::value,"transportRetired signature");
#endif
'''

GRID_PRE_READY_MOTION = r'''
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
  assert(control::dispatchFeature(request,reply).ok());
  assert(reply.count && reply.events[0].kind==protocol::FeatureKind::command && reply.events[0].command.result!=0);
  protocol::StateSample rejected{};assert(control::captureState(rejected));
  assert(!rejected.pwm_left&&!rejected.pwm_right);for(auto output:pwm)assert(output==0);
#else
  assert(control::dispatchFeature(request,reply).ok()&&reply.events[0].command.result==0);
  stepGrid();assert(!state.pending&&!state.configured);unavailableGrid();
#endif
'''

SERVICE_MAIN = GRID_LOCAL_SELECTION + r'''
#include "network/diagnostics.h"
#include "estimation/local_grid.h"
namespace diagnostics {
static protocol::IdentityValue identity={};
Health snapshot(){Health out={};out.identity=identity;return out;}
}
#include "''' + str(ROOT / 'src/estimation/service.cpp') + r'''"
static void stepGrid(unsigned dt=20){
 nowMs+=dt;sensors::serviceTofBringUp();sensors::serviceSensorPower();uint32_t elapsed=0;sensors::acquire(elapsed);fake::step();
 forbidAllocation=true;estimation::service();forbidAllocation=false;
}
static void unavailableGrid(){
 int8_t bytes[576];memset(bytes,33,sizeof(bytes));estimation::GridSnapshot out{};out.cells=bytes;out.capacity=sizeof(bytes);out.grid_revision=97;
 const auto prior=out;assert(!estimation::snapshot(out));assert(!memcmp(&out,&prior,sizeof(out)));for(auto v:bytes)assert(v==33);
}
int main(int argc,char **argv){
 assert(argc==4);(void)checkedConfigure;using namespace estimation;const std::string mode=argv[1];
 control::createMotorMutex();control::beginMotors();control::bindFeatureEmitter(nullptr);
 diagnostics::identity.kind=protocol::IdentityKind::boot;diagnostics::identity.boot={1,99};
 sensors::bind({logger,::ack,banner,usbFrame,led});sensors::begin();fake::step();estimation::begin();
 unavailableGrid();
 if(mode=="unconfigured"){for(unsigned i=0;i<10;++i)stepGrid();assert(!state.barrier.id&&!state.pending&&!state.configured);unavailableGrid();return 0;}
 activate(argv[2],1);
 if(mode=="budget"||mode=="rate"){
  for(unsigned i=0;i<5;++i)stepGrid();assert(!state.pending&&!state.configured&&!state.barrier.id&&!state.demand);unavailableGrid();return 0;
 }
 if(mode=="motion"){
  protocol::StateSample first{};assert(control::captureState(first));
  protocol::FeatureRequest request{};request.kind=protocol::RequestKind::authority;request.selected_features=15;
  const auto revision=control::activeConfiguration()->revision;
  request.authority={{{1,99,10},7},protocol::AuthorityAction::acquire,77,0,revision.config_epoch,100,revision.active_hash};
  protocol::FeatureReplyBuffer reply;assert(control::dispatchFeature(request,reply).ok());assert(reply.count==2&&reply.events[0].command.result==0);
  uint64_t authority=0;for(size_t i=0;i<reply.events[1].diagnostic.metric_count;++i)if(reply.events[1].diagnostic.metrics[i].id==12)authority=reply.events[1].diagnostic.metrics[i].bits;
  assert(authority);nowMs++;assert(control::captureState(first));
  request.kind=protocol::RequestKind::motion;
  request.motion={{{1,99,10},8},protocol::MotionOpcode::drive_speed,77,authority,revision.config_epoch,first.stamp.acquisition_id,revision.active_hash,100,100,100,false};
''' + GRID_PRE_READY_MOTION + r'''
  control::stopAllMotors();nowMs+=1001;
 }
 if(mode=="apply_fail")sensorFleetFake->sensor[0].startOk=false;
 protocol::ResetBarrier replacementBarrier{};
 integratedHold=mode=="replacement_barrier"||mode=="stop_pending"||mode=="config_pending"||mode=="timeout"||mode=="delayed";
 stepGrid();assert(state.pending);fake::step();
 if(integratedHold){
  unavailableGrid();if(mode=="replacement_barrier"){control::stopAllMotors();assert(control::beginReset(replacementBarrier).ok());}
  if(mode=="stop_pending")control::stopAllMotors();if(mode=="config_pending")activate(argv[3],2);if(mode=="timeout")nowMs+=6000;
  if(mode!="delayed"){sensors::serviceTofBringUp();estimation::service();assert(!state.ready);}
  integratedHold=false;fake::step();
 }
 for(unsigned i=0;i<15&&!state.configured;++i)stepGrid();
 if(mode=="replacement_barrier"){assert(control::validateReset(replacementBarrier).ok()&&!state.ready);return 0;}
 if(mode=="apply_fail"||mode=="stop_pending"||mode=="config_pending"||mode=="timeout"){
  assert(!state.configured);unavailableGrid();protocol::ResetBarrier b{};assert(control::beginReset(b).ok());return 0;
 }
 assert(state.configured&&!state.pending);unavailableGrid();
 for(unsigned i=0;i<25&&!state.ready;++i)stepGrid();
 int8_t bytes[576];GridSnapshot out{};out.cells=bytes;out.capacity=sizeof(bytes);
 assert(estimation::snapshot(out));assert(out.status==LocalStatus::ready&&out.boot.boot_id==99&&out.width==24&&out.height==24&&out.estimate.observation.acquisition_id);
 assert(out.estimate.observation.acquired_us>state.anchoredAfter&&out.estimate.age_us.present);
 for(unsigned i=0;i<3;++i)assert(out.observations[i].present&&out.observations[i].value.generation==out.generation);
 assert(!control::validateReset(state.barrier).ok());assert(sensors::demandWanted());
 bool occupied=false;for(auto v:bytes)if(v>0)occupied=true;assert(occupied);
 const uint64_t epoch=out.odom_epoch,revision=out.grid_revision;
 if(mode=="contention"){lock.store(1,std::memory_order_release);unavailableGrid();assert(lock.load()==1);lock.store(0,std::memory_order_release);assert(estimation::snapshot(out));}
 if(mode=="capacity"){out.capacity=575;auto before=out;assert(!estimation::snapshot(out)&&!memcmp(&out,&before,sizeof(out)));}
 if(mode=="stale"){nowMs+=201;unavailableGrid();}
 if(mode=="stale_odom"){
  for(unsigned i=0;i<11;++i){nowMs+=20;sensors::serviceTofBringUp();sensors::serviceSensorPower();uint32_t e=0;sensors::acquire(e);fake::step();}
  assert(sensorCopy());for(unsigned i=0;i<3;++i)state.slotTimes[i]=uint64_t(nowMs)*1000;
  unavailableGrid(); // Fresh ToF cannot conceal old actual STATE history.
 }
 if(mode=="alias"){
  GridSnapshot invalid=out;invalid.cells=state.cells[state.active];const auto before=invalid;
  assert(!estimation::snapshot(invalid)&&!memcmp(&before,&invalid,sizeof(invalid)));
  invalid.cells=reinterpret_cast<int8_t *>(reinterpret_cast<uintptr_t>(&state)-1);invalid.capacity=2;const auto prior=invalid;
  assert(!estimation::snapshot(invalid)&&!memcmp(&prior,&invalid,sizeof(invalid)));
 }
 if(mode=="gap"){
  nowMs+=501;stepGrid();assert(!state.configured);unavailableGrid();
  protocol::ResetBarrier other{};assert(control::beginReset(other).ok());
  for(unsigned i=0;i<70;++i)stepGrid();assert(control::validateReset(other).ok()&&!state.configured);unavailableGrid();
  assert(control::finishReset(other,other.old_revision).ok());
  for(unsigned i=0;i<100&&!state.ready;++i)stepGrid();assert(estimation::snapshot(out)&&out.odom_epoch>epoch);
  assert(out.estimate.observation.acquired_us>state.anchoredAfter);
 }
 if(mode=="recovery"){assert(sensors::requestRecovery(0).accepted);fake::step();unavailableGrid();}
 if(mode=="config_immediate"){activate(argv[3],2);unavailableGrid();return 0;}
 if(mode=="config"){activate(argv[3],2);stepGrid();unavailableGrid();assert(!state.ready);}
 if(mode=="boot"){diagnostics::identity.boot.boot_id=100;stepGrid();unavailableGrid();assert(!state.ready);}
 if(mode=="recovery"||mode=="config"||mode=="boot"){
  stepGrid();for(unsigned i=0;i<120&&!state.ready;++i)stepGrid();
  assert(estimation::snapshot(out)&&out.odom_epoch>epoch&&out.grid_revision>revision);
  if(mode=="boot")assert(out.boot.boot_id==100);
  if(mode=="config")assert(out.revision.config_epoch==2);
 }
 if(mode=="disconnect"){
  diagnostics::identity.kind=protocol::IdentityKind::connected;diagnostics::identity.connected={1,99,10};stepGrid();
  diagnostics::identity.kind=protocol::IdentityKind::boot;diagnostics::identity.boot={1,99};stepGrid();
  assert(estimation::snapshot(out)&&out.odom_epoch==epoch&&out.grid_revision>=revision);
 }
 if(mode=="clock"){nowMs=1;estimation::service();unavailableGrid();}
 if(mode=="renew"){for(unsigned i=0;i<120;++i)stepGrid();assert(sensors::demandWanted());assert(estimation::snapshot(out));}
 printf("service bytes %zu lock %zu stack reserve %zu total %zu\n",sizeof(state),sizeof(lock),stackReserve,ownerBytes);
}
'''


@pytest.mark.parametrize('scenario', ['positive', 'unconfigured', 'delayed', 'stop_pending', 'config_pending',
                                     'timeout', 'contention', 'capacity', 'stale', 'recovery', 'config', 'boot',
                                     'disconnect', 'clock', 'renew', 'budget', 'rate', 'stale_odom', 'alias', 'gap', 'motion', 'quaternion', 'replacement_barrier', 'apply_fail', 'config_immediate'])
def test_actual_grid_control_sensor_service(service_binary, tmp_path, scenario):
    binary, projection = service_binary
    _, baseline_binary, baseline = projection
    baseline.test_actual_control_service_persistence_and_motor_barrier(baseline_binary, tmp_path)
    path = tmp_path / 'configuration.json'
    if scenario in ('budget', 'rate'):
        doc = json.loads(path.read_bytes())
        if scenario == 'budget':
            doc['policy']['memory']['local_grid_bytes'] = 16384
        else:
            doc['policy']['streams']['tof_hz'] = 0
        path.write_bytes(baseline.canonical_bytes(doc))
    if scenario == 'quaternion':
        doc = json.loads(path.read_bytes())
        for sensor in doc['calibration']['sensors']:
            if sensor['kind'] == 'tof':
                sensor['base_from_sensor']['rotation_xyzw'] = [0, math.sqrt((1+5e-7)/2), math.sqrt((1+5e-7)/2), 0]
        path.write_bytes(baseline.canonical_bytes(doc))
    changed = json.loads(path.read_bytes()); changed['policy']['streams']['tof_hz'] = 6
    replacement = tmp_path / 'replacement.json'; replacement.write_bytes(baseline.canonical_bytes(changed))
    result = subprocess.run([str(binary), scenario, str(path), str(replacement)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    if scenario == "positive":
        print(result.stdout.strip())


def test_validated_quaternion_boundary_matches_host_geometry(kernel):
    doc = json.loads((ROOT / 'host/tests/fixtures/config/plus-bno085.resolved.json').read_text())
    for item in doc['calibration']['sensors']:
        if item['kind'] == 'tof':
            item['base_from_sensor']['rotation_xyzw'] = [0, math.sqrt((1+5e-7)/2), math.sqrt((1+5e-7)/2), 0]
    raw = canonical_bytes(doc)
    geometry = geometry_from_snapshot(ConfigSnapshot(int(doc['identity']['robot_key'], 16), Revision(1, doc['calibration']['revision'], hashlib.sha256(raw).digest()), raw, doc, 'active'))
    sensor = geometry.sensors[0]
    distances, statuses = [500]*64, [5]*64
    expected = geometry.project(dict(sensor=sensor.slot, dist=distances, status=statuses))
    values = [8, sensor.exclude_bottom_rows, 1, 1, 1, *sensor.origin,
              *(x for row in sensor.rotation for x in row), sensor.horizontal_fov_rad,
              sensor.vertical_fov_rad, sensor.min_range_m, sensor.max_range_m,
              sensor.range_scale, sensor.range_offset_m,
              *(x for pair in zip(distances, statuses) for x in pair)]
    result = run(kernel, 'project', ' '.join(map(str, values))).splitlines()
    assert int(result[0]) == len(expected)
    for row, ray in zip(result[1:], expected):
        assert list(map(float, row.split())) == pytest.approx([*ray.origin[:2], *ray.hit[:2], ray.weight*10], abs=2e-13)


def ray_cell_oracle(origin, scale, width, height, ray, repeats):
    """Independent per-cell rational slab intersection, no grid walking/DDA."""
    from fractions import Fraction as F
    x0, y0, x1, y1 = map(F, ray)
    dx, dy = x1-x0, y1-y0
    expected = []
    for row in range(height):
        for col in range(width):
            left, right = (F(origin[0]+i*scale) for i in (col, col+1))
            bottom, top = (F(origin[1]+i*scale) for i in (row, row+1))
            if left <= x1 < right and bottom <= y1 < top:
                expected.append(min(100, 50+10*repeats)); continue
            lo, hi = F(0), F(1)
            for position, delta, lower, upper in ((x0, dx, left, right), (y0, dy, bottom, top)):
                if not delta:
                    if not lower <= position < upper: hi = lo
                else:
                    a, b = (lower-position)/delta, (upper-position)/delta
                    lo, hi = max(lo, min(a,b)), min(hi, max(a,b))
            expected.append(max(0, 50-5*repeats) if lo < hi and (dx or dy) else -1)
    return expected


RAY_CASES = [
    (0,0,.4,-.396), (.03,.02,.4,-.396), (0,0,.4,0), (0,0,0,-.4),
    (-1e-200,-1e-200,2e-200,1e-200),
    (0,0,0,0), (.125,.125,-.375,-.375), (.125,.125,-.375,-.375+1e-12),
    (-1e6,0,1e6,0), (0,-1e6,0,1e6), (-1e6,-1e6,1e6,1e6),
    (100,100,101,101), (1.5,-2,1.5,2), (-2,1.5,2,1.5),
    (-2,-1,0,-1), (-2,-2,-1.5,-1.5),
]
RAY_CASES += [(a*x,b*y,a*hx,b*hy) for a in (-1,1) for b in (-1,1)
              for x,y,hx,hy in [(0,0,.4,.396),(.013,.027,.7,.21),(.013,.027,.21,.7)]]
RAY_CASES += [(c,d,a,b) for a,b,c,d in RAY_CASES[:9]]
for _seed in range(24):
    _rng = random.Random(_seed)
    RAY_CASES.append(tuple(_rng.uniform(-2,2) for _ in range(4)))


@pytest.mark.parametrize('scale', [.1, .125])
@pytest.mark.parametrize('ray', RAY_CASES)
def test_continuous_ray_cells_match_independent_intersections(kernel, ray, scale):
    text = ' '.join(map(str, (24,24,scale,*ray,1)))
    lines = run(kernel, 'trace', text).splitlines()
    origin = tuple(map(float, lines[0].split()))
    actual = list(map(int, lines[1].split()))
    assert actual == ray_cell_oracle(origin, scale, 24, 24, ray, 1)


@pytest.mark.parametrize('repeats', [1, 40])
def test_concrete_missing_cell_and_saturation(kernel, repeats):
    ray = (0,0,.4,-.396)
    lines = run(kernel, 'trace', ' '.join(map(str,(24,24,.1,*ray,repeats)))).splitlines()
    actual = list(map(int,lines[1].split()))
    assert actual[11*24+12] == max(0,50-5*repeats)
    assert actual == ray_cell_oracle(tuple(map(float,lines[0].split())),.1,24,24,ray,repeats)


@pytest.mark.parametrize('ray', [(-1e6,-999999,1e6,999999),(-1e6,1e6,1e6,-1e6),(-.1279,-.1278,.1278,.1279)])
def test_maximum_ray_grid_bounded_and_exact(kernel, ray):
    lines = run(kernel,'trace',' '.join(map(str,(256,256,.001,*ray,1)))).splitlines()
    actual = list(map(int,lines[1].split()))
    assert sum(x!=-1 for x in actual) <= 511
    assert actual == ray_cell_oracle(tuple(map(float,lines[0].split())),.001,256,256,ray,1)
