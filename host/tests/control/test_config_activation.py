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
