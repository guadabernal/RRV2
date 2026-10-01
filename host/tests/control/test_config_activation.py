"""Native configuration owner tests; fake storage and motors never operate hardware."""
from pathlib import Path
import shutil
import sys
import json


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
    binary = build / 'sdk'
    sources = ['configuration.cpp', 'config_validation.cpp', 'config_storage.cpp', 'motors.cpp', 'service.cpp']
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall', '-Wextra', '-Werror', '-Wno-deprecated-declarations',
        '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-DRRV2_CONFIG_SDK_TEST',
        '-I', str(build), '-I', str(ROOT / 'include'),
        *(str(ROOT / 'src/control' / s) for s in sources),
        str(ROOT / 'host/tests/control/config_harness.cpp'), *libraries, '-o', str(binary)],
        text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


def test_actual_nvs_budget_and_durable_selector(sdk_binary):
    result = subprocess.run([str(sdk_binary), 'nvs'], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'nvs passed'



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
