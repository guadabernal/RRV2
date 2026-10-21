"""Native configuration owner tests; fake storage and motors never operate hardware."""
from pathlib import Path
import shutil
import sys
import json
import time


import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'host'))
from rrv2.config.schema import canonical_bytes


@pytest.fixture(scope='module')
def config_binary(tmp_path_factory):
    build = tmp_path_factory.mktemp('config-native')
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    binary = build / 'configuration'
    (build / 'mbedtls').mkdir()
    (build / 'mbedtls/sha256.h').write_text('#pragma once\n#include <stddef.h>\n#include <stdint.h>\ninline int mbedtls_sha256_ret(const uint8_t*,size_t,uint8_t*,int){return -1;}\n')
    result = subprocess.run([
        compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
        '-I', str(ROOT / 'include'), '-I', str(build), str(ROOT / 'src/control/configuration.cpp'),
        str(ROOT / 'src/control/config_validation.cpp'),
        str(ROOT / 'host/tests/control/config_harness.cpp'), '-o', str(binary),
    ], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('scenario', ['retry', 'conflict', 'capacity', 'fences',
                                     'validation', 'failures', 'powerloss', 'fallback'])
def test_native_transactions(config_binary, scenario):
    result = subprocess.run([str(config_binary), scenario], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == scenario + ' passed'


def document(variant='cam'):
    value = json.loads((ROOT / f'host/tests/fixtures/config/{variant}.resolved.json').read_text())
    def evidence(v):
        if isinstance(v, dict):
            if 'status' in v and 'reference' in v:
                v['status'] = 'validated'  # synthetic test evidence, never physical proof
            for child in v.values():
                evidence(child)
        elif isinstance(v, list):
            for child in v:
                evidence(child)
    evidence(value)
    return value


def validate(binary, tmp_path, value, variant='rrv2_cam'):
    path = tmp_path / 'candidate.json'
    path.write_bytes(value if isinstance(value, bytes) else canonical_bytes(value))
    result = subprocess.run([str(binary), 'validate', str(path), variant], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return int(result.stdout)


def test_generated_schema_matches_contract():
    from rrv2.control.generate_config_schema import generate, TARGET
    assert TARGET.read_text() == generate()


@pytest.mark.parametrize('variant,build', [('cam', 'rrv2_cam'), ('cam-nocam', 'rrv2_cam_nocam'),
    ('plus-bno085', 'rrv2'), ('plus-wt901', 'rrv2_wt901')])
def test_native_validated_variants(config_binary, tmp_path, variant, build):
    assert validate(config_binary, tmp_path, document(variant), build) == 0


@pytest.mark.parametrize('change', [
    lambda d: d.pop('calibration'),
    lambda d: d['compiled'].update(camera_driver='none'),
    lambda d: d['compiled'].update(pin_map_revision='wrong'),
    lambda d: d['calibration']['sensors'].pop(),
    lambda d: d['calibration']['sensors'][0]['evidence'].update(status='unvalidated'),
    lambda d: d['calibration']['sensors'][0]['base_from_sensor'].update(rotation_xyzw=[0,0,0,0]),
    lambda d: d['calibration']['sensors'][0]['tof'].update(min_range_m=2,max_range_m=1),
    lambda d: d['calibration']['sensor_roles'].update(left='C'),
    lambda d: d['policy']['motion'].update(renewal_ms=300),
    lambda d: d['policy']['motion'].update(remote_lease_ms=1000),
    lambda d: d['policy']['controller'].update(kp=True),
    lambda d: d['policy']['camera'].update(max_jpeg_bytes=1048576),
    lambda d: d['policy']['memory'].update(internal_bytes=131072),
    lambda d: d['policy']['radio'].update(address_mode='static'),
    lambda d: d.update(secret='forbidden-extra-property'),
])
def test_native_schema_board_calibration_policy_rejection(config_binary, tmp_path, change):
    value = document()
    change(value)
    assert validate(config_binary, tmp_path, value) in (1, 2)


@pytest.mark.parametrize('mutation', [
    lambda b: b' '+b,
    lambda b: b.replace(b'"schema_version":1',b'"schema_version":1.0'),
    lambda b: b.replace(b'"schema_version":1',b'"schema_version":1,"schema_version":1'),
    lambda b: b.replace(b'"schema_version":1',b'"schema_version":true'),
    lambda b: b.replace(b'"kff":0.02',b'"kff":2e-2'),
    lambda b: b.replace(b'"kff":0.02',b'"kff":NaN'),
    lambda b: b.replace(b'"kff":0.02',b'"kff":0.020'),
    lambda b: b.replace(b'"kind":"resolved"',b'"kind":"re\\u0073olved"'),
    lambda b: b'\xef\xbb\xbf'+b,
])
def test_native_requires_exact_canonical_json(config_binary, tmp_path, mutation):
    raw = canonical_bytes(document())
    assert mutation(raw) != raw
    assert validate(config_binary, tmp_path, mutation(raw)) == 1


@pytest.mark.parametrize('name', ['turn', 'test', 't', 'n', 'r', 'f', '\\', 'é', '😀',
                                  ' ', '\t\n\r\f', '\x1c\x1f', '\u00a0', '\u3000', '\u2003', '\u2003x'])
def test_native_name_decoding_matches_host(config_binary, tmp_path, name):
    value = document()
    value['identity']['name'] = name
    assert validate(config_binary, tmp_path, value) == (1 if name.isspace() else 0)


def test_native_number_canonical_parity(config_binary, tmp_path):
    import random
    import math
    values = [1e-4, 1e-5, 1e-6, .00010000000000000002, .29999999999999993,
              .10000000000000002, .10000000000000003, math.nextafter(.1, 0),
              math.nextafter(.1, 1), math.nextafter(0., 1), 2.2250738585072014e-308,
              1.2345678901234567e-20, -0.]
    randomizer = random.Random(4104)
    values += [randomizer.random() * 10. ** randomizer.randint(-300, -1) for _ in range(80)]
    for number in values:
        value = document()
        value['policy']['controller']['kff'] = number
        assert validate(config_binary, tmp_path, value) == 0, repr(number)

SDK_NVS = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <map>
#include <vector>
#include <string>
#include <cstring>
using esp_err_t=int;
using nvs_handle_t=unsigned;
constexpr int ESP_OK=0, ESP_FAIL=-1, ESP_ERR_NVS_NOT_FOUND=1, NVS_READWRITE=1;
struct nvs_stats_t {size_t used_entries,free_entries,total_entries,namespace_count;};
extern std::map<std::string,std::vector<uint8_t>> flash;
extern size_t existingEntries;
extern bool sdkFailCommit,sdkCorruptRead;
inline size_t charged(size_t size){return (size+31)/32+4;}
inline size_t occupied(){size_t n=existingEntries+1;for(auto &p:flash)n+=charged(p.second.size());return n;}
inline int nvs_flash_init(){return ESP_OK;}
inline int nvs_open(const char *name,int mode,nvs_handle_t *h){assert(!strcmp(name,"rrv2_config")&&mode==NVS_READWRITE);*h=1;return ESP_OK;}
inline int nvs_get_stats(const char*,nvs_stats_t *s){size_t used=occupied();*s={used,630-used,630,2};return ESP_OK;}
inline int nvs_get_blob(nvs_handle_t,const char *key,void *p,size_t *n){
 auto found=flash.find(key);if(found==flash.end())return ESP_ERR_NVS_NOT_FOUND;
 if(*n<found->second.size())return ESP_FAIL;*n=found->second.size();memcpy(p,found->second.data(),*n);
 if(sdkCorruptRead&&*n)static_cast<uint8_t*>(p)[0]^=1;return ESP_OK;
}
inline int nvs_set_blob(nvs_handle_t,const char *key,const void *p,size_t n){
 // Atomic blob replacement retains the old blob until new data/index are
 // allocated, with a separate full page available to the SDK's GC.
 if(occupied()+charged(n)+126>630)return ESP_FAIL;
 auto data=static_cast<const uint8_t*>(p);flash[key]=std::vector<uint8_t>(data,data+n);return ESP_OK;
}
inline int nvs_commit(nvs_handle_t){return sdkFailCommit?ESP_FAIL:ESP_OK;}
'''
SDK_PARTITION = r'''
#pragma once
#include <stdint.h>
#include <cstring>
constexpr int ESP_PARTITION_TYPE_DATA=1,ESP_PARTITION_SUBTYPE_DATA_NVS=2,ESP_PARTITION_TYPE_ANY=-1,ESP_PARTITION_SUBTYPE_ANY=-1;
struct esp_partition_t {uint32_t address,size;};
inline const esp_partition_t *esp_partition_find_first(int,int,const char *name){
 static const char *names[]={"nvs","otadata","app0","app1","spiffs","coredump"};
 static const esp_partition_t parts[]={{0x9000,0x5000},{0xe000,0x2000},{0x10000,0x640000},{0x650000,0x640000},{0xc90000,0x360000},{0xff0000,0x10000}};
 for(int i=0;i<6;++i)if(!strcmp(name,names[i]))return &parts[i];return nullptr;
}
'''


@pytest.fixture(scope='module')
def sdk_binary(tmp_path_factory):
    import importlib.util
    spec = importlib.util.spec_from_file_location('motor_fake', ROOT / 'host/tests/foundation/test_motor_extraction.py')
    fake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fake)
    build = tmp_path_factory.mktemp('config-sdk')
    (build / 'mbedtls').mkdir()
    crypto = '''#pragma once
#include <stddef.h>
#include <stdint.h>
'''
    if sys.platform == 'darwin':
        crypto += '''#include <CommonCrypto/CommonDigest.h>
inline int mbedtls_sha256_ret(const uint8_t *p,size_t n,uint8_t *out,int mode){return !mode && CC_SHA256(p,n,out)?0:-1;}
'''
        libraries = []
    else:
        crypto += '''#include <openssl/sha.h>
inline int mbedtls_sha256_ret(const uint8_t *p,size_t n,uint8_t *out,int mode){return !mode && SHA256(p,n,out)?0:-1;}
'''
        libraries = ['-lcrypto']
    files = {'Arduino.h': fake.ARDUINO + '''
struct Esp {uint64_t getEfuseMac(){return 1;} uint32_t getFlashChipSize(){return 16777216;}
uint32_t getPsramSize(){return 0;}};
extern Esp ESP;
''', 'esp_timer.h': fake.TIMER + '\ninline int64_t esp_timer_get_time(){return 123456;}\n',
        'board_config.h': '#pragma once\n#define RRV2_HAS_MOTORS 1\n#define RRV2_HAS_ENCODERS 1\n'
                             '#define RRV2_BOARD_PLUS\n#include "boards/plus.h"\n',
        'nvs.h': '#include <assert.h>\n'+SDK_NVS,
        'nvs_flash.h': '#include "nvs.h"\n', 'esp_partition.h': SDK_PARTITION,
        'mbedtls/sha256.h': crypto}
    for name, content in files.items():
        (build / name).write_text(content)
    # Standalone control has no authenticated network; preserve both out arguments.
    network_stub = build / 'network_stub.cpp'
    network_stub.write_text('#include "protocol/types.h"\n'
        'bool fleetCurrentSession(protocol::Identity &, uint64_t &) { return false; }\n')
    binary = build / 'sdk'
    sources = ['configuration.cpp', 'config_validation.cpp', 'config_storage.cpp', 'motors.cpp', 'service.cpp', 'arbiter.cpp', 'build_facts.cpp']
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall', '-Wextra', '-Werror', '-Wno-deprecated-declarations',
        '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-DRRV2_CONFIG_SDK_TEST',
        '-I', str(build), '-I', str(ROOT / 'include'),
        *(str(ROOT / 'src/control' / s) for s in sources),
        str(ROOT / 'host/tests/control/config_harness.cpp'), str(network_stub), *libraries, '-o', str(binary)],
        text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


def test_actual_control_service_persistence_and_motor_barrier(sdk_binary, tmp_path):
    value = document('plus-bno085')
    def words_hash(words):
        result = 2166136261
        for word in words:
            for byte in int(word).to_bytes(4, 'little'):
                result = ((result ^ byte) * 16777619) & 0xffffffff
        return result
    pins = [5,6,3,4,1,43,2,44,8,7,41,42,3,9,10,13,12,11,38,39,40]
    layout = [0x9000,0x5000,0xe000,0x2000,0x10000,0x640000,0x650000,0x640000,
              0xc90000,0x360000,0xff0000,0x10000]
    value['compiled'].update(manifest_revision='rrv2-control-v1',
        pin_map_revision=f'pins-v1-{words_hash(pins):08x}',
        flash_layout_revision=f'layout-v1-{words_hash(layout):08x}')
    path = tmp_path / 'configuration.json'
    path.write_bytes(canonical_bytes(value))
    result = subprocess.run([str(sdk_binary), 'service', str(path)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'service passed'


def test_unreadable_boot_selection_remains_disarmed(sdk_binary):
    result = subprocess.run([str(sdk_binary), 'corruptboot'], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'corruptboot passed'

# Host correlation tests use only already-declared shared values. Real runtime
# selection/publication bindings deliberately wait for REQ-T04b-1/-2 merge.
import asyncio
import hashlib
import struct
from dataclasses import replace
from rrv2.control.configuration import ConfigTransactions, MAX_PEERS, FRESH_NS
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.protocol.features import ConfigResult, RequestMeta, Sample
from rrv2.protocol.types import Code, Error, Identity, Ok, Revision, Stamp


def candidate_for(robot=1):
    value = document()
    value['identity']['robot_key'] = f'{robot:012x}'
    raw = canonical_bytes(value)
    return ConfigSnapshot(robot, Revision(0, 1, hashlib.sha256(raw).digest()), raw, value, 'validated')


class HostConfigFixture:
    def __init__(self, *, timeout_s=10.):
        self.now = 1_000_000_000
        self.identity = Identity(1, 11, 22)
        self.current = {1: self.identity}
        self.publications = []
        self.requests = []
        self.publish_result = Ok(None)
        self.core = ConfigTransactions(current=lambda identity: self.current.get(identity.robot_id) == identity,
            publish=self.publish, now_ns=lambda: self.now, timeout_s=timeout_s)
        self.candidate = candidate_for()
        self.revision = replace(self.candidate.revision, config_epoch=1)
        self.sequence = 0

    def publish(self, snapshot, identity):
        if isinstance(self.publish_result, Ok):
            self.publications.append((snapshot, identity))
        return self.publish_result

    async def send(self, request):
        self.requests.append(request)
        return Ok(None)

    def sample(self, revision=None, *, identity=None, pwm=0, received=None):
        identity = identity or self.identity
        self.sequence += 1
        stamp = Stamp(identity, 'state', self.sequence, self.sequence * 1000, 0,
                      self.now if received is None else received, None, None,
                      revision or Revision(0, 0, bytes(32)))
        return Sample(stamp, 0, 'state', struct.pack('<iibbBBII', 123, 456, pwm, pwm, 216, 3, 200000, 5))

    def result(self, *, identity=None, transaction=1, revision=None, code=0):
        return ConfigResult(RequestMeta(identity or self.identity, 8), transaction, code,
                            revision or self.revision, self.candidate.revision.active_hash)

    async def begin(self, *, transaction=1, send=None):
        return await self.core.begin(self.identity, transaction, self.candidate, send or self.send)


def test_host_requires_durable_result_and_matching_fresh_state():
    async def scenario():
        f = HostConfigFixture()
        assert await f.begin() == Error(Code.NOT_READY)
        assert f.core.observe(f.sample()) == Ok(None)
        assert await f.begin() == Ok(None)
        assert [r.action for r in f.requests] == ['begin', 'chunk', 'commit']
        assert b''.join(r.data for r in f.requests if r.action == 'chunk') == f.candidate.canonical
        assert f.core.receive_result(f.result()) == Ok(None)
        assert not f.publications and not f.core.matches(f.identity, f.candidate)
        assert f.core.observe(f.sample(f.revision, pwm=20)) == Ok(None)
        assert not f.publications
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        active, identity = f.publications[0]
        assert identity == f.identity and active.readiness == 'active' and active.revision == f.revision
        assert active.canonical == f.candidate.canonical and f.core.matches(f.identity, active)
        assert f.core.receive_result(f.result()) == Ok(None)
        assert await f.begin() == Ok(active)
        assert len(f.publications) == 1
        f.now += FRESH_NS + 1
        assert not f.core.matches(f.identity, active)
    asyncio.run(scenario())


def test_host_result_and_state_can_arrive_before_commit_drain():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        async def send(request):
            f.requests.append(request)
            if request.action == 'commit':
                assert f.core.receive_result(f.result()) == Ok(None)
                f.now += 1
                assert f.core.observe(f.sample(f.revision)) == Ok(None)
                await asyncio.sleep(0)
            return Ok(None)
        result = await f.begin(send=send)
        assert isinstance(result, Ok) and result.value.readiness == 'active'
        assert len(f.publications) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize('lost', ['result', 'state'])
def test_host_lost_response_expiry_and_idempotent_commit_retry(lost):
    async def scenario():
        f = HostConfigFixture(timeout_s=.1)
        f.core.observe(f.sample())
        assert await f.begin() == Ok(None)
        if lost == 'state':
            assert f.core.receive_result(f.result()) == Ok(None)
        f.now += 100_000_001
        assert f.core.status(f.identity) == Error(Code.TIMEOUT)
        assert f.core.receive_result(f.result()) == Ok(None)
        assert f.core.status(f.identity) == Error(Code.TIMEOUT)
        assert not f.publications
        f.core.observe(f.sample())
        assert await f.begin() == Ok(None)
        assert [r.action for r in f.requests][-1] == 'commit'
        assert len([r for r in f.requests if r.action == 'begin']) == 1
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        assert not f.publications
        assert f.core.receive_result(f.result()) == Ok(None)
        assert len(f.publications) == 1
    asyncio.run(scenario())


def test_host_retry_while_drain_is_pending_is_busy_and_peer_isolated():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        waiting, release = asyncio.Event(), asyncio.Event()
        async def slow(request):
            waiting.set()
            await release.wait()
            return Ok(None)
        task = asyncio.create_task(f.begin(send=slow))
        await waiting.wait()
        assert await f.begin() == Error(Code.BUSY)
        identity = Identity(2, 33, 44)
        f.current[2] = identity
        assert f.core.observe(f.sample(identity=identity)) == Ok(None)
        assert await f.core.begin(identity, 2, candidate_for(2), f.send) == Ok(None)
        assert f.requests[0].meta.identity == identity
        release.set()
        assert await task == Ok(None)
    asyncio.run(scenario())


def test_host_replacement_fences_awaited_sends_and_stale_cleanup():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        waiting, release = asyncio.Event(), asyncio.Event()
        async def slow(request):
            waiting.set()
            await release.wait()
            return Ok(None)
        task = asyncio.create_task(f.begin(send=slow))
        await waiting.wait()
        old = f.identity
        replacement = Identity(1, 12, 23)
        f.current[1] = replacement
        assert f.core.observe(f.sample(identity=replacement)) == Ok(None)
        assert await task == Error(Code.STALE)
        f.core.retire(old)
        assert f.core.raw_state(replacement) is not None
        assert f.core.receive_result(f.result(identity=old)) == Error(Code.STALE)
        assert not f.publications
    asyncio.run(scenario())


@pytest.mark.parametrize('mutation', ['future', 'stale', 'duplicate', 'unknown_revision', 'pwm', 'flags', 'length'])
def test_host_raw_state_validation_is_typed_and_preserves_previous(mutation):
    f = HostConfigFixture()
    prior = f.sample()
    assert f.core.observe(prior) == Ok(None)
    saved = f.core.raw_state(f.identity)
    sample = f.sample()
    if mutation == 'future':
        sample = replace(sample, stamp=replace(sample.stamp, received_ns=f.now + 1))
    elif mutation == 'stale':
        sample = replace(sample, stamp=replace(sample.stamp, received_ns=f.now-FRESH_NS-1))
    elif mutation == 'duplicate':
        sample = prior
    elif mutation == 'unknown_revision':
        sample = replace(sample, stamp=replace(sample.stamp, revision=Revision(0, 1, bytes(32))))
    elif mutation == 'pwm':
        sample = replace(sample, payload=sample.payload[:8]+b'\x7f'+sample.payload[9:])
    elif mutation == 'flags':
        sample = replace(sample, payload=sample.payload[:11]+b'\xff'+sample.payload[12:])
    elif mutation == 'length':
        object.__setattr__(sample, 'payload', b'bad')  # hostile direct caller bypassing constructor
    assert isinstance(f.core.observe(sample), Error)
    assert f.core.raw_state(f.identity) == saved


def test_host_no_optimistic_or_mismatched_activation():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        assert f.core.receive_result(f.result()) == Error(Code.CONFLICT)
        assert await f.begin() == Ok(None)
        assert f.core.receive_result(f.result(transaction=2)) == Error(Code.CONFLICT)
        bad = replace(f.result(), revision=replace(f.revision, calibration_revision=2))
        assert f.core.receive_result(bad) == Error(Code.CONFLICT)
        wrong = replace(f.result(), requested_hash=bytes([1])*32,
                        revision=replace(f.revision, active_hash=bytes([1])*32))
        assert f.core.receive_result(wrong) == Error(Code.CONFLICT)
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        assert not f.publications
        assert f.core.receive_result(f.result()) == Ok(None)
        assert len(f.publications) == 1
    asyncio.run(scenario())


def test_host_publication_failure_can_retry_without_reexecuting_device():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        await f.begin()
        f.core.receive_result(f.result())
        f.publish_result = Error(Code.NOT_READY)
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        assert f.core.status(f.identity) == Error(Code.NOT_READY)
        assert not f.publications
        f.publish_result = Ok(None)
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        assert len(f.publications) == 1 and len(f.requests) == 3
    asyncio.run(scenario())


def test_host_peer_budget_and_abort_recovery():
    async def scenario():
        f = HostConfigFixture()
        for robot in range(1, MAX_PEERS + 1):
            identity = Identity(robot, 1, 1)
            f.current[robot] = identity
            assert f.core.observe(f.sample(identity=identity)) == Ok(None)
        overflow = Identity(MAX_PEERS+1, 1, 1)
        f.current[overflow.robot_id] = overflow
        assert f.core.observe(f.sample(identity=overflow)) == Error(Code.FULL)
        assert f.core.retained_charge == 4096 * MAX_PEERS
        f.identity = f.current[1]
        assert await f.begin() == Ok(None)
        assert await f.begin(transaction=2) == Error(Code.BUSY)
        assert await f.core.abort(f.identity, f.send) == Ok(None)
        assert f.requests[-1].action == 'abort'
        assert await f.begin(transaction=2) == Ok(None)
    asyncio.run(scenario())


def test_host_send_deadline_is_bounded_and_retry_not_permanently_busy():
    async def scenario():
        f = HostConfigFixture(timeout_s=.01)
        f.core.observe(f.sample())
        async def slow(request):
            await asyncio.Event().wait()
        assert await f.begin(send=slow) == Error(Code.TIMEOUT)
        assert await f.begin() == Ok(None)
        assert [r.action for r in f.requests] == ['commit']
        # Partial receive may yield INVALID; explicit abort/fresh ID recovers.
        assert f.core.receive_result(f.result(code=1)) == Ok(None)
        assert f.core.status(f.identity) == Error(Code.INVALID)
        assert await f.core.abort(f.identity, f.send) == Ok(None)
        assert await f.begin(transaction=2) == Ok(None)
    asyncio.run(scenario())


@pytest.mark.parametrize('code', range(1, 9))
def test_host_correlated_nack_is_admitted_but_operation_fails(code):
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        await f.begin()
        assert f.core.receive_result(f.result(code=code)) == Ok(None)
        assert isinstance(f.core.status(f.identity), Error)
        assert f.core.receive_result(f.result(code=code)) == Ok(None)
        assert not f.publications and not f.core.matches(f.identity, f.candidate)
    asyncio.run(scenario())


@pytest.mark.parametrize('failure', ['result', 'exception'])
def test_host_early_authoritative_completion_survives_late_drain_error(failure):
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        async def send(request):
            if request.action == 'commit':
                assert f.core.receive_result(f.result()) == Ok(None)
                assert f.core.observe(f.sample(f.revision)) == Ok(None)
                if failure == 'exception':
                    raise TimeoutError
                return Error(Code.FAILED)
            return Ok(None)
        result = await f.begin(send=send)
        assert isinstance(result, Ok) and result.value.readiness == 'active'
        assert f.core.matches(f.identity, result.value)
    asyncio.run(scenario())


def test_host_admission_budget_does_not_allocate_partial_transaction(monkeypatch):
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        monkeypatch.setattr('rrv2.control.configuration.MAX_RETAINED_CHARGE', 4096)
        assert await f.begin() == Error(Code.FULL)
        assert f.core.retained_charge == 4096
        second = Identity(2, 1, 1)
        f.current[2] = second
        assert f.core.observe(f.sample(identity=second)) == Error(Code.FULL)
        assert f.core.status(f.identity) == Error(Code.NOT_READY)
        assert not f.requests
    asyncio.run(scenario())


def test_host_rejects_unvalidated_evidence_and_oversized_device_candidate():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        value = document()
        value['calibration']['evidence']['status'] = 'unvalidated'
        raw = canonical_bytes(value)
        candidate = ConfigSnapshot(1, Revision(0,1,hashlib.sha256(raw).digest()),raw,value,'validated')
        assert await f.core.begin(f.identity,1,candidate,f.send) == Error(Code.INVALID)
        value = document('plus-bno085')
        for sensor in value['calibration']['sensors']:
            sensor['evidence']['reference'] = 'x'*64
        raw = canonical_bytes(value)
        assert len(raw) > 4608
        candidate = ConfigSnapshot(1, Revision(0,1,hashlib.sha256(raw).digest()),raw,value,'validated')
        assert await f.core.begin(f.identity,1,candidate,f.send) == Error(Code.UNSUPPORTED)
        assert not f.requests
    asyncio.run(scenario())


def test_host_publish_exception_and_awaitable_are_redacted_operation_failures():
    async def scenario():
        for mode in ('exception','awaitable','invalid'):
            f = HostConfigFixture()
            f.core.observe(f.sample())
            await f.begin()
            f.core.receive_result(f.result())
            def publish(snapshot, identity):
                if mode == 'exception':
                    raise RuntimeError('must-not-escape')
                if mode == 'awaitable':
                    async def invalid():
                        return Ok(None)
                    return invalid()
                return object()
            f.core._publish = publish
            assert f.core.observe(f.sample(f.revision)) == Ok(None)
            assert f.core.status(f.identity) == Error(Code.FAILED)
            assert not f.publications
    asyncio.run(scenario())


def test_host_delayed_aborted_reply_does_not_poison_replacement():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        await f.begin()
        await f.core.abort(f.identity, f.send)
        await f.begin(transaction=2)
        for result in (f.result(code=8), replace(f.result(code=1), requested_hash=bytes(32))):
            assert f.core.receive_result(result) == Ok(None)
        assert f.core.status(f.identity) == Ok(None)
        assert await f.begin(transaction=1) == Error(Code.CONFLICT)
        assert f.core.receive_result(f.result(transaction=2)) == Ok(None)
        assert f.core.observe(f.sample(f.revision)) == Ok(None)
        assert len(f.publications) == 1
    asyncio.run(scenario())


def test_host_non_evicting_reply_history_fails_closed():
    async def scenario():
        from rrv2.control.configuration import MAX_HISTORY
        f = HostConfigFixture()
        f.core.observe(f.sample())
        for transaction in range(1, MAX_HISTORY+1):
            assert await f.begin(transaction=transaction) == Ok(None)
            assert f.core.receive_result(f.result(transaction=transaction,code=1)) == Ok(None)
        assert await f.begin(transaction=MAX_HISTORY+1) == Error(Code.FULL)
        assert f.core.receive_result(f.result(transaction=1,code=1)) == Ok(None)
        assert await f.begin(transaction=1) == Error(Code.CONFLICT)
    asyncio.run(scenario())


def test_host_unknown_proposal_nack_is_operation_failure():
    async def scenario():
        f = HostConfigFixture()
        f.core.observe(f.sample())
        await f.begin()
        assert f.core.receive_result(replace(f.result(code=1),requested_hash=bytes(32))) == Ok(None)
        assert f.core.status(f.identity) == Error(Code.INVALID)
    asyncio.run(scenario())


# Actual runtime/transport integration; shared peer helpers contain synthetic data.
sys.path.insert(0, str(ROOT / 'host/tests/contracts'))
from test_negotiated_runtime import FleetServer, DEMO_TOKEN, PolicyOptions, connect, finish_upgrade, V, until
from rrv2.protocol import config_transaction, feature_wire
from rrv2.protocol.features import SampleStamp
from rrv2.control.mission import ServiceCommand
from rrv2.config import runtime as config_runtime


@pytest.mark.parametrize('case', ['success', 'nack', 'timeout', 'notready', 'stale_raw', 'reset'])
def test_actual_runtime_configuration_transaction(tmp_path, monkeypatch, case):
    candidate = candidate_for(1)
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda _: candidate)
    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                             protocol_options=PolicyOptions('prefer_v2', 3))
        reader, writer, connection = await connect(server)
        try:
            session = await finish_upgrade(server, reader, writer, features=3)
            core = server.control.configurations
            now = time.monotonic_ns()
            core._now = lambda: now
            seq, acquisition = 7, 0
            active_revision = Revision(1, candidate.revision.calibration_revision, candidate.revision.active_hash)
            async def state(revision=Revision(0, 0, bytes(32))):
                nonlocal seq, acquisition, now
                seq += 1; acquisition += 1
                # Transport captures the actual receipt clock; keep test core fresh.
                core._now = time.monotonic_ns
                payload = feature_wire.encode_measurement(2, bytes(20), SampleStamp(acquisition, acquisition*1000, revision))
                reader.feed_data(V.frame(2, seq, payload).encode())
                await until(lambda: writer.closed or (core.raw_state(V.identity) is not None
                            and core.raw_state(V.identity).acquisition_id == acquisition))
                assert not writer.closed
            async def result(tx=1, code=0):
                nonlocal seq
                seq += 1
                revision = active_revision if code == 0 else Revision(0, 0, bytes(32))
                value = ConfigResult(RequestMeta(V.identity, seq), tx, code, revision, candidate.revision.active_hash)
                reader.feed_data(V.frame(9, seq, config_transaction.encode_result(value)).encode())
                await until(lambda: writer.closed or (core._peers[1].transaction.result is not None))
                await asyncio.sleep(.005)
                assert not writer.closed and session.connected
            await state()
            # No legacy telemetry readiness/freshness can authorize this path.
            session.last_state_at = 0
            command = ServiceCommand(session.key, 'configure', 1, {'action': 'begin'})
            assert await server.control.service_command(command) == Ok(None)
            frames = [f for f in writer.frames if f.kind == 9]
            decoded = [config_transaction.decode_request(f, V.identity, lambda _: True) for f in frames]
            assert [r.action for r in decoded] == ['begin', 'chunk', 'commit']
            assert decoded[1].data == candidate.canonical
            assert decoded[0].hash == decoded[2].hash == candidate.revision.active_hash
            assert frames[0].payload[9:41] == DEMO_TOKEN.encode()
            assert session.config_snapshot is candidate and not session.ready
            if case == 'nack':
                await result(code=4)
                assert core.status(V.identity) == Error(Code.BUSY)
                assert session.config_snapshot is candidate
                assert await server.control.configure(session.key, session.session_id, 2) == Ok(None)
                await result(tx=2)
            elif case == 'timeout':
                now = time.monotonic_ns() + 11_000_000_000
                core._now = lambda: now
                assert core.status(V.identity) == Error(Code.TIMEOUT)
                await state()
                assert await server.control.service_command(command) == Ok(None)
                assert len([f for f in writer.frames if f.kind == 9]) == 4
                await result()
            else:
                await result()
            assert session.config_snapshot is candidate
            if case == 'notready':
                session.pending[200] = (1, time.monotonic(), 'synthetic pending')
                await state(active_revision)
                assert core.status(V.identity) == Error(Code.NOT_READY)
                assert session.config_snapshot is candidate
                session.pending.clear()
            if case == 'stale_raw':
                # A still-fresh legacy state must not override expired raw proof.
                now = time.monotonic_ns() + FRESH_NS + 1
                core._now = lambda: now
                session.last_state_at = time.monotonic()
                session.state.update(pwm_left=0, pwm_right=0)
                assert not server.control.protocol_stopped(server._control_handle(session))
                assert session.config_snapshot is candidate
            if case == 'reset':
                await server.control.reset_map(session.key)
                assert core.status(V.identity) == Error(Code.CLOSED)
                session.last_state_at = time.monotonic()
                assert not server.control.protocol_stopped(server._control_handle(session))
                await state(active_revision)
                assert session.config_snapshot is candidate
                assert await server.control.configure(session.key, session.session_id, 2) == Ok(None)
                await result(tx=2)
            await state(active_revision)
            await until(lambda: session.config_snapshot.readiness == 'active')
            snapshot = session.config_snapshot
            assert snapshot is session.estimation.config_snapshot is session.mapping.config_snapshot
            assert snapshot.revision == active_revision and snapshot.canonical == candidate.canonical
            assert core.matches(V.identity, snapshot)
            transaction = 2 if case in ('nack', 'reset') else 1
            count = len(writer.frames)
            assert await server.control.configure(session.key, session.session_id, transaction) == Ok(snapshot)
            assert len(writer.frames) == count
            assert await server.control.service_command(ServiceCommand(session.key, 'configure', transaction, {'action':'status'})) == Ok(snapshot)
            assert await server.control.service_command(ServiceCommand(session.key, 'configure', transaction+10, {'action':'abort'})) == Error(Code.CONFLICT)
            assert not session.ready and session.controller is None and not writer.closed
            from rrv2.estimation import state as estimation_module
            from peers import assert_estimation_lifecycle
            assert_estimation_lifecycle(estimation_module, session.estimation, snapshot,
                                        V.identity, acquisition, acquisition*1000)
            with pytest.raises(ValueError, match='authority support'):
                server.control._can_move(server._control_handle(session))
        finally:
            reader.feed_eof()
            await connection
            await server.close()
            assert not server.control._config_handles
    asyncio.run(scenario())


# Shared fixture selector: actual public declaration, not unfinished owner imports.
LOCAL_API_PROBE = r'''
#include "control/service.h"
#include <type_traits>
#include <cstdio>
#define TEST_LOCAL_STRING_I(x) #x
#define TEST_LOCAL_STRING(x) TEST_LOCAL_STRING_I(x)
#ifdef RRV2_CONTROL_LOCAL_API
static_assert(sizeof(TEST_LOCAL_STRING(RRV2_CONTROL_LOCAL_API))==2 &&
 (TEST_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='0'||TEST_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='1'),
 "local API must be literal 0 or 1");
#endif
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
static_assert(std::is_same<decltype(&control::startLocal),protocol::Result(*)()>::value,"startLocal signature");
static_assert(std::is_same<decltype(&control::serviceLocal),void(*)()>::value,"serviceLocal signature");
static_assert(std::is_same<decltype(&control::transportRetired),protocol::Result(*)()>::value,"transportRetired signature");
int main(){std::puts("1");}
#else
int main(){std::puts("0");}
#endif
'''


def local_api_version(build):
    probe = build / 'local-api-probe.cpp'
    binary = build / 'local-api-probe'
    probe.write_text(LOCAL_API_PROBE)
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall', '-Wextra', '-Werror', '-I', str(build), '-I', str(ROOT/'include'),
        str(probe), '-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return int(subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout)


def local_caller_sources(version):
    assert type(version) is int and version in (0, 1)
    names = ['configuration.cpp', 'config_validation.cpp', 'config_storage.cpp', 'motors.cpp', 'service.cpp', 'arbiter.cpp', 'build_facts.cpp']
    if version == 1:
        names += ['local.cpp', 'local_safety.cpp', 'explorer.cpp']
    return [str(ROOT/'src/control'/name) for name in names] + (
        [str(ROOT/'src/estimation/local_grid.cpp'),str(ROOT/'src/navigation/owner.cpp')] if version == 1 else [])


@pytest.fixture(scope='module')
def actual_configuration_caller(sdk_binary, tmp_path_factory):
    import importlib.util
    spec = importlib.util.spec_from_file_location('config_network_sdk', ROOT/'host/tests/foundation/test_native_network_binding.py')
    sdk = importlib.util.module_from_spec(spec); spec.loader.exec_module(sdk)
    build = tmp_path_factory.mktemp('config-actual-caller')
    # Only public, generated synthetic adapters are reused; no private environment.
    for name in ('Arduino.h', 'esp_timer.h', 'board_config.h', 'nvs.h', 'nvs_flash.h',
                 'esp_partition.h', 'mbedtls/sha256.h'):
        target = build/name; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((sdk_binary.parent/name).read_text())
    arduino = (build/'Arduino.h').read_text().replace('struct Esp {', 'struct Esp {uint32_t getFreeHeap(){return 200000;} uint32_t getMinFreeHeap(){return 180000;} ')
    arduino += '''\nextern uint32_t nowMs;
inline uint32_t micros(){return nowMs*1000;} inline void delay(uint32_t n){nowMs+=n;}
inline uint32_t esp_random(){static uint32_t n=100;return ++n;}
struct SerialPort {void begin(int){} void setTxTimeoutMs(int){} operator bool(){return true;}};
extern SerialPort Serial;
'''
    wifi = sdk.WIFI.replace('void persistent(bool)', '''
struct Text {const char*c_str(){return "synthetic";}};struct Ip {Text toString(){return {};}};
Text SSID(){return {};} Ip localIP(){return {};} int getTxPower(){return 44;}
void persistent(bool)''')
    files = {'Arduino.h': arduino, 'WiFi.h': wifi, 'ArduinoOTA.h': sdk.OTA, 'esp_wifi.h': sdk.ESP_WIFI,
        'fleet_config.h': sdk.CONFIG, 'lwip/sockets.h': sdk.SOCKETS,
        'esp_system.h': '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason(){return ESP_RST_POWERON;}\n',
        'freertos/FreeRTOS.h': '#pragma once\ninline bool xPortInIsrContext(){return false;}\n',
        'camera_stream.h': '#pragma once\nnamespace camera {inline bool boot(){return false;} inline const char*sensorName(){return "fake";} inline void service(){}}\n',
        'sensors/service.h': '''#pragma once
#include "protocol/features.h"
#include "sensors/imu_bno085.h"
namespace sensors {
struct Config {bool streaming=true;};inline Config& configuration(){static Config c;return c;}
struct Hooks {void(*log)(const char*,...);void(*ack)(const char*);void(*banner)();void(*usbFrame)(const uint8_t*,size_t);void(*frameLed)(uint8_t&,uint8_t&); void (*tofDelivery)(uint8_t,const uint8_t*,size_t,const capture::Observation&);void (*imuDelivery)(const imu::Sample&); Hooks(void(*l)(const char*,...),void(*a)(const char*),void(*b)(),void(*u)(const uint8_t*,size_t),void(*f)(uint8_t&,uint8_t&)):log(l),ack(a),banner(b),usbFrame(u),frameLed(f),tofDelivery(nullptr),imuDelivery(nullptr){}};
inline void bind(Hooks){} inline void begin(){} inline void serviceTofBringUp(){}
inline void retryTofIfAbsent(){} inline void serviceSensorPower(){} inline void pollImu(){}
inline void acquire(uint32_t&){} inline bool online(){return true;} inline uint32_t sequence(){return 1;}
inline bool captureConfiguration(protocol::Revision &,uint64_t &){return false;}
}
'''}
    for name, content in files.items():
        target = build/name; target.parent.mkdir(parents=True, exist_ok=True); target.write_text(content)
    source = build/'caller.cpp'; source.write_text(NATIVE_CONFIGURATION_CALLER)
    binary = build/'caller'
    version = local_api_version(build)
    (build/'local_safety_snapshots.h').write_text(LOCAL_SAFETY_SNAPSHOTS)
    sources = local_caller_sources(version)
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-O1',
        '-Wall','-Wextra','-Werror','-Wno-deprecated-declarations','-fsanitize=address,undefined',
        '-fno-omit-frame-pointer','-DRRV2_PROTOCOL_MODE=1','-DCAMERA_OV=0',
        '-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),str(source),
        *sources,str(ROOT/'src/network/diagnostics.cpp'),
        *([] if sys.platform == 'darwin' else ['-lcrypto']), '-o',str(binary)],text=True,capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


NATIVE_CONFIGURATION_CALLER = r'''
#include <cassert>
#include <algorithm>
#include <deque>
#include <fstream>
#include <vector>
#include "control/config_storage.h"
#include "control/config_validation.h"
#include "esp_timer.h"
#include "network/fleet_network.cpp"
#include "app/runtime.cpp"
uint32_t nowMs=100; Esp ESP;Wifi WiFi;Ota ArduinoOTA;SerialPort Serial;
std::map<std::string,std::vector<uint8_t>> flash;
size_t existingEntries=24;bool sdkFailCommit=false,sdkCorruptRead=false;
int motorLock=0;
SemaphoreHandle_t xSemaphoreCreateMutex(){return (void*)1;}
int xSemaphoreTake(SemaphoreHandle_t mutex,uint32_t wait){
 assert(mutex==(void*)1&&(wait==0||wait==portMAX_DELAY));
 if(!wait&&motorLock)return 0;
 assert(!motorLock);++motorLock;return 1;
}
void xSemaphoreGive(SemaphoreHandle_t){assert(motorLock);--motorLock;}
uint32_t millis(){return nowMs;}
void pinMode(int,int){}void digitalWrite(int,int){}int digitalRead(int){return 0;}
int digitalPinToInterrupt(int i){return i;}void attachInterrupt(int,void(*)(),int){}
void noInterrupts(){}void interrupts(){}void ledcSetup(int,int,int){}void ledcAttachPin(int,int){}
void ledcWrite(int,uint32_t){}
int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t*p){*p=(void*)1;return 0;}
int esp_timer_start_periodic(esp_timer_handle_t,uint64_t){return 0;}
namespace navigation {
void bindFeatureEmitter(protocol::Submit(*)(const protocol::FeatureEvent&)){}
protocol::Result dispatchFeature(const protocol::WireReservation&,protocol::FeatureReplyBuffer&){return {protocol::Code::unsupported};}
protocol::Result dispatchNavigation(const protocol::navigation::Request&,protocol::FeatureReplyBuffer&){return {protocol::Code::unsupported};}
protocol::Result transportRetired(){return control::transportRetired();}
uint64_t implementedFeatures(){return 0;}
void begin(){}void service(){}
}
namespace estimation {void begin(){}void service(){}protocol::Result requestReset(){return {protocol::Code::unsupported};}}
namespace usb {
void initializeLed(){}void pollCommands(){}void sendFrame(const uint8_t*,size_t){}
void logf(const char*,...){}void ack(const char*){}void printBanner(){}void captureFrameLed(uint8_t&,uint8_t&){}
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
static protocol::Result (*localStart)()=nullptr;
protocol::Result bindLocalControl(protocol::Result (*callback)()) {
 if(!callback)return {protocol::Code::invalid};
 if(localStart)return {protocol::Code::conflict};
 localStart=callback;return {protocol::Code::ok}; // capture only, never invoke/autostart
}
#endif
}
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
#include "local_safety_snapshots.h"
#endif
static std::deque<uint8_t> incoming;static std::vector<uint8_t> output;
extern "C" int test_socket(int,int,int){return 999;}
extern "C" int test_connect(int,const struct sockaddr*,socklen_t){return 0;}
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t){return 0;}
extern "C" int test_getsockopt(int,int,int,void*p,socklen_t*){*static_cast<int*>(p)=0;return 0;}
extern "C" ssize_t test_recv(int,void*p,size_t n,int){
 if(incoming.empty()){errno=EAGAIN;return -1;}n=std::min(n,incoming.size());auto*b=static_cast<uint8_t*>(p);
 for(size_t i=0;i<n;++i){b[i]=incoming.front();incoming.pop_front();}return n;
}
extern "C" ssize_t test_send(int,const void*p,size_t n,int){auto*b=static_cast<const uint8_t*>(p);output.insert(output.end(),b,b+n);return n;}
static void poll(){fleetPoll(0,0,0,0,true,true,1);}
static void feed(const uint8_t*p,size_t n){incoming.insert(incoming.end(),p,p+n);poll();assert(sock>=0);}
static std::vector<fleet_contract::Frame> frames(){
 std::vector<fleet_contract::Frame> out;size_t at=0;uint32_t seq=0;
 while(at<output.size()){auto*p=output.data()+at;size_t n=(p[2]==1?26:34)+fleet::get(p+4,2);
 fleet_contract::Frame f;assert(at+n<=output.size()&&fleet_contract::decode(p,n,f,true));assert(f.seq==++seq);out.push_back(f);at+=n;}return out;
}
static void legacy(uint8_t op,uint32_t seq){
 size_t n=op==6?53:fleet::commandSize(op);std::vector<uint8_t>b(26+n);
 fleet::header(b.data(),fleet::COMMAND,n,guard.id,guard.session,seq,nowMs);auto*p=b.data()+26;p[0]=op;
 memcpy(p+(op==6?1:fleet::tokenOffset(op)),RRV2_FLEET_TOKEN,32);
 if(op==6){fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=3;assert(fleet_contract::encodeOffer(o,p+33,20));}
 feed(b.data(),b.size());
}
static void typed(uint8_t kind,uint32_t seq,const uint8_t*p,size_t n){
 fleet_contract::Frame f;f.version=2;f.kind=kind;f.robot_id=guard.id;f.boot_id=bootId;f.session_id=guard.session;f.seq=seq;f.payload=p;f.size=n;
 std::vector<uint8_t>b(34+n);size_t written;assert(fleet_contract::encode(f,b.data(),b.size(),written));feed(b.data(),written);
}
int main(int argc,char**argv){
 assert(argc==2);std::ifstream in(argv[1],std::ios::binary);std::vector<uint8_t>doc((std::istreambuf_iterator<char>(in)),{});
 app::setup();poll();assert(sock>=0);legacy(0,1);legacy(2,2);legacy(6,3);poll();
 auto initial=frames();assert(initial.back().kind==8);fleet_contract::Offer selected;
 assert(fleet_contract::decodeOffer(initial.back().payload,initial.back().size,selected));assert(selected.supported==3&&selected.required==0);
 uint8_t offer[20];assert(fleet_contract::encodeOffer(selected,offer,sizeof(offer)));typed(8,4,offer,sizeof(offer));
 assert(!deferred&&policy.version()==2);nowMs+=101;poll();
 auto before=frames();bool unknown=false;
 for(auto&f:before)if(f.version==2&&f.kind==2){protocol::FeatureEvent event={};protocol::feature_wire::Scratch scratch;assert(protocol::feature_wire::decodeEvent(f,{guard.id,bootId,guard.session},scratch,event)==protocol::Code::ok);auto&sample=event.sample;unknown=sample.stamp.revision.value.config_epoch==0;}
 assert(unknown&&!control::activeConfiguration());
 protocol::Hash hash={};control::configuration::DocumentValidation validator({});assert(validator.digest(doc.data(),doc.size(),hash));
 protocol::ConfigRequest request={};request.meta={{guard.id,bootId,guard.session},0};request.transaction_id=1;
 uint8_t payload[4096];size_t n;uint32_t seq=5;
 auto sendRequest=[&](){assert(protocol::config_wire::encodeRequest(request,payload,sizeof(payload),n));memcpy(payload+9,RRV2_FLEET_TOKEN,32);typed(9,seq++,payload,n);};
 request.action=protocol::ConfigAction::begin;request.total_bytes=doc.size();request.schema_version=1;request.hash=hash;sendRequest();
 request.action=protocol::ConfigAction::chunk;request.total_bytes=request.schema_version=0;request.hash={};for(size_t offset=0;offset<doc.size();offset+=4051){request.offset=offset;request.data={doc.data()+offset,std::min(size_t(4051),doc.size()-offset)};sendRequest();}
 request.action=protocol::ConfigAction::commit;request.offset=0;request.data={};request.hash=hash;sendRequest();
 auto active=control::activeConfiguration();assert(active&&active->revision.config_epoch==1);assert(active->size==doc.size()&&!memcmp(active->canonical,doc.data(),doc.size()));
 nowMs+=101;poll();auto after=frames();bool result=false,state=false;
 for(auto&f:after){
  if(f.kind==9){protocol::ConfigResult value;assert(protocol::config_wire::decodeResult(f,{guard.id,bootId,guard.session},value)==protocol::Code::ok);assert(value.result==0&&value.revision.config_epoch==1);result=true;}
  if(f.kind==2&&f.version==2){protocol::FeatureEvent event={};protocol::feature_wire::Scratch scratch;assert(protocol::feature_wire::decodeEvent(f,{guard.id,bootId,guard.session},scratch,event)==protocol::Code::ok);auto&sample=event.sample;if(sample.stamp.revision.value.config_epoch==1){assert(!memcmp(sample.stamp.revision.value.active_hash.bytes,hash.bytes,32));state=true;}}
 }
 assert(result&&state);sendRequest();assert(control::activeConfiguration()->revision.config_epoch==1);
 control::driveBoth(40,40,100);assert(!control::motorPercent(true)&&!control::motorPercent(false));
 control::stopAllMotors();assert(control::activeConfiguration()->revision.config_epoch==1);
}
'''


def test_actual_app_network_control_configuration(actual_configuration_caller, sdk_binary, tmp_path):
    # Reuse the public synthetic compiled-manifest construction from service test.
    test_actual_control_service_persistence_and_motor_barrier(sdk_binary, tmp_path)
    result = subprocess.run([str(actual_configuration_caller), str(tmp_path/'configuration.json')],
                            text=True,capture_output=True)
    assert result.returncode == 0, result.stderr


def test_host_reset_fences_pending_send_and_preserves_acquisition_anchor():
    async def scenario():
        f = HostConfigFixture()
        old = f.sample()
        f.core.observe(old)
        entered = asyncio.Event()
        async def pending(request):
            entered.set()
            await asyncio.Event().wait()
        operation = asyncio.create_task(f.begin(send=pending))
        await entered.wait()
        f.core.invalidate(f.identity)
        assert await operation == Error(Code.STALE)
        assert f.core.status(f.identity) == Error(Code.CLOSED)
        assert f.core.has_observed(f.identity) and not f.core.stopped(f.identity)
        assert f.core.observe(old) == Error(Code.STALE)
        assert f.core.raw_state(f.identity) is None
        assert f.core.observe(f.sample()) == Ok(None)
        assert await f.begin(transaction=2) == Ok(None)
    asyncio.run(scenario())


def test_control_captured_handle_rejects_repeated_wire_identity_replacement():
    from rrv2.control.handles import ControlHandle
    from rrv2.control.mission import MissionControl
    from rrv2.control.state import ControlState
    async def scenario():
        f = HostConfigFixture()
        values = dict(key='000000000001',session_id=22,connected=True,protocol_identity=f.identity,
                      config_snapshot=f.candidate)
        async def legacy_send(*args, **kwargs):
            return None
        def handle():
            return ControlHandle(ControlState(), values.__getitem__, legacy_send, lambda _: None,
                None,None,None,None,lambda:None,lambda *args: Ok(None))
        sessions = {values['key']:handle()}
        control = MissionControl(lambda:sessions, lambda:False)
        entered = asyncio.Event()
        async def pending(request):
            entered.set(); await asyncio.Event().wait()
        control.bind_features(lambda _:pending)
        control.configurations._now = lambda:f.now
        assert await control.receive_feature(f.sample()) == Ok(None)
        task = asyncio.create_task(control.configure(values['key'],22,1))
        await entered.wait()
        old = sessions[values['key']]
        sessions[values['key']] = handle()  # deliberately reused wire Identity
        assert await control.receive_feature(f.sample()) == Ok(None)
        assert await task == Error(Code.STALE)
        await control.disconnect(old)
        assert control.configurations.raw_state(f.identity) is not None
        assert control.configurations.status(f.identity) == Error(Code.NOT_READY)
        assert await control.receive_feature(f.result()) == Error(Code.CONFLICT)
    asyncio.run(scenario())

# Public observation collaborators only. Synthetic free cells are NOT proof that
# the real estimator can cold-start a safe grid, or that physical floor is safe.
# Copied once per explicitly enabled observation; reads never refresh acquisition.
LOCAL_SAFETY_SNAPSHOTS = r'''
#pragma once
#include "sensors/snapshot.h"
#include "estimation/local_grid.h"
#include "estimation/service.h"
#include <algorithm>
#include <esp_timer.h>
#include <cmath>
#include <cstring>
namespace safety_fixture {
static bool available=false;
static control::configuration::LocalConfig config={};
static protocol::BootIdentity boot={};
static uint64_t generation=0, acquisition=0, acquired=0;
static uint8_t bodies[3][22+64*19]={};
static size_t lengths[3]={};
constexpr uint16_t side=24;
constexpr double resolution=.1;
inline bool overlap(const void *a,size_t n,const void *b,size_t m){
 const uintptr_t x=reinterpret_cast<uintptr_t>(a),y=reinterpret_cast<uintptr_t>(b);
 return n>UINTPTR_MAX-x||m>UINTPTR_MAX-y||(x<y+m&&y<x+n);
}
inline void put(uint8_t *p,uint64_t v,unsigned n){for(unsigned i=0;i<n;++i)p[i]=uint8_t(v>>(8*i));}
inline void disable(){available=false;}
inline bool enable(const control::configuration::LocalConfig &value,protocol::BootIdentity id,
                   uint64_t time,uint64_t applied,uint64_t original){
 available=false;
 if(!protocol::valid(id)||id.robot_id!=value.robot_id||!time||!applied||!original||
    !value.revision.config_epoch||!value.revision.calibration_revision||protocol::zero(value.revision.active_hash)||
    !value.tof_count||value.tof_count>3||value.local_grid_bytes<estimation::LocalGrid::requiredBytes(side,side))return false;
 unsigned slots=0;
 for(unsigned i=0;i<value.tof_count;++i){const auto &g=value.tof[i];
  if(g.sensor_id>=3||(slots&(1u<<g.sensor_id))||(g.rows!=4&&g.rows!=8)||g.columns!=g.rows||
     g.exclude_bottom_rows>g.rows||std::abs(g.horizontal_sign)!=1||std::abs(g.vertical_sign)!=1||
     !std::isfinite(g.horizontal_fov_rad)||g.horizontal_fov_rad<=0||
     !std::isfinite(g.vertical_fov_rad)||g.vertical_fov_rad<=0||
     !std::isfinite(g.min_range_m)||!std::isfinite(g.max_range_m)||g.min_range_m<0||g.max_range_m<=g.min_range_m||
     !std::isfinite(g.range_scale)||g.range_scale<=0||!std::isfinite(g.range_offset_m))return false;
  slots|=1u<<g.sensor_id;
  for(double x:g.translation_m)if(!std::isfinite(x))return false;
  double norm=0;for(double q:g.rotation_xyzw){if(!std::isfinite(q))return false;norm+=q*q;}
  if(std::abs(norm-1)>1e-6)return false;
 }
 config=value;boot=id;generation=applied;acquisition=original;acquired=time;
 for(unsigned i=0;i<config.tof_count;++i){const auto &g=config.tof[i];auto *p=bodies[i];
  std::memset(p,0,sizeof(bodies[i]));const unsigned zones=g.rows*g.columns;
  lengths[i]=22+zones*19;p[0]=p[1]=1;put(p+2,original,4);put(p+6,time/1000,4);p[11]=uint8_t(zones);p[12]=1;
  const double x=g.rotation_xyzw[0],y=g.rotation_xyzw[1],z=g.rotation_xyzw[2],w=g.rotation_xyzw[3];
  const double r20=2*(x*z-y*w),r21=2*(y*z+x*w),r22=1-2*(x*x+y*y);
  for(unsigned zone=0;zone<zones;++zone){
   const unsigned row=zone/g.rows,col=zone%g.rows;
   const unsigned h=g.horizontal_is_row?row:col,v=g.horizontal_is_row?col:row;
   const double az=(h-(g.rows-1)*.5)*g.horizontal_sign*g.horizontal_fov_rad/g.rows;
   const double el=(v-(g.rows-1)*.5)*g.vertical_sign*g.vertical_fov_rad/g.rows;
   const double dz=r20*std::cos(el)*std::cos(az)+r21*std::cos(el)*std::sin(az)+r22*std::sin(el);
   // Calibrated ray/ground intersection for downward rows; distant forward
   // observations elsewhere. This is explicit synthetic scene construction.
   double range=std::min(1.,g.max_range_m);
   if(dz<0&&g.translation_m[2]>0){const double floor=-g.translation_m[2]/dz;
    if(floor>=g.min_range_m&&floor<=g.max_range_m)range=floor;}
   const double raw=(range-g.range_offset_m)/g.range_scale*1000.;
   if(!std::isfinite(raw)||raw<1||raw>32767)return false;
   p[22+zone*9+8]=1;auto *target=p+22+zones*9+zone*10;
   put(target+6,uint16_t(std::lround(raw)),2);target[8]=5;
  }
 }
 available=true;return true;
}
}
namespace sensors {
bool snapshot(SensorSnapshot &out){
 using namespace safety_fixture;
 size_t bytes=0;for(unsigned i=0;i<config.tof_count&&i<3;++i)bytes+=lengths[i];
 if(!available||!out.storage||out.capacity<bytes||overlap(out.storage,bytes,&out,sizeof(out))||
    overlap(out.storage,bytes,bodies,sizeof(bodies)))return false;
 SensorSnapshot next={};next.storage=out.storage;next.capacity=out.capacity;
 next.configuration_generation=generation;next.revision={true,config.revision};
 next.sample_count=next.health_count=config.tof_count;size_t offset=0;
 for(unsigned i=0;i<config.tof_count;++i){const uint8_t slot=config.tof[i].sensor_id;
  auto &sample=next.samples[i];sample.kind=SampleKind::tof;sample.sensor_id=slot;
  sample.acquisition_id=acquisition;sample.acquired_us=acquired;
  sample.payload={out.storage+offset,lengths[i]};
  next.health[i].kind=SampleKind::tof;next.health[i].sensor_id=slot;next.health[i].state=SensorState::ready;
  next.health[i].last_good_us={true,acquired};
  std::memcpy(out.storage+offset,bodies[i],lengths[i]);offset+=lengths[i];
 }
 out=next;return true;
}
bool snapshotHealth(SensorSnapshot &out){
 using namespace safety_fixture;if(!available)return false;
 SensorSnapshot next={};next.storage=out.storage;next.capacity=out.capacity;
 next.configuration_generation=generation;next.revision={true,config.revision};next.health_count=config.tof_count;
 for(unsigned i=0;i<config.tof_count;++i){next.health[i].kind=SampleKind::tof;next.health[i].sensor_id=config.tof[i].sensor_id;
  next.health[i].state=SensorState::ready;next.health[i].last_good_us={true,acquired};}
 out=next;return true;
}
}
namespace estimation {
bool snapshot(GridSnapshot &out){
 using namespace safety_fixture;
 constexpr size_t cells=size_t(side)*side;
 if(!available||!out.cells||out.capacity<cells||overlap(out.cells,cells,&out,sizeof(out)))return false;
 const auto observed=esp_timer_get_time();
 if(observed<0||uint64_t(observed)<acquired)return false;
 GridSnapshot next={};next.cells=out.cells;next.capacity=out.capacity;next.boot=boot;next.revision=config.revision;
 next.grid_revision=acquisition;next.odom_epoch=1;next.generation=generation;next.acquired_us=next.oldest_us=acquired;
 next.origin={-side*resolution*.5,-side*resolution*.5,0};next.resolution_m=resolution;next.width=next.height=side;
 next.status=LocalStatus::ready;next.age_us={true,uint64_t(observed)-acquired};
 LocalObservation observation={boot,config.revision,generation,acquisition,acquired};
 for(unsigned i=0;i<config.tof_count;++i)next.observations[config.tof[i].sensor_id]={true,observation};
 next.estimate.observation=observation;next.estimate.odom_epoch=1;next.estimate.age_us=next.age_us;
 next.estimate.status=LocalStatus::ready;
 std::memset(out.cells,0,cells);out=next;return true;
}
}
'''
