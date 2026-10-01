"""Shared native fixture ports; synthetic owners are not real grid/driver proof."""
from pathlib import Path
import importlib.util
import shutil
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[3]


def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'host/tests/foundation'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


lifecycle=load('test_firmware_lifecycle_seams')
sensor=load('test_sensor_extraction')


def compile_source(tmp_path,source):
    lifecycle.grid_sdk(tmp_path)
    cpp=tmp_path/'provider.cpp';cpp.write_text(source)
    result=subprocess.run([shutil.which('clang++') or 'g++','-std=c++11','-Wall','-Wextra','-Werror',
                           '-I',str(tmp_path),'-I',str(ROOT/'include'),str(cpp),'-o',str(tmp_path/'provider')],
                          text=True,capture_output=True)
    return result,tmp_path/'provider'


def selection(name,value):
    # Mask real future declarations even for synthetic absence/zero; never select
    # actual production implementation with a synthetic feature override.
    return f'\n#undef {name}\n'+('' if value is None else f'#define {name} {value}\n')


@pytest.mark.parametrize('value,expected',[(None,0),('0',0),('1',1)])
def test_actual_grid_selector(tmp_path,value,expected):
    source='#include "estimation/service.h"\n'+selection('RRV2_LOCAL_GRID_API',value)
    result,binary=compile_source(tmp_path,source+lifecycle.GRID_SELECTOR+f'\nint main(){{return localGridVersion!={expected};}}')
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


@pytest.mark.parametrize('value',['-1','2','true','false','1u','0.0','"1"','unknown','','1+0','(1)','01','0x1'])
def test_grid_selector_rejects_malformed(tmp_path,value):
    source='#include "estimation/service.h"\n'+selection('RRV2_LOCAL_GRID_API',value)
    result,_=compile_source(tmp_path,source+lifecycle.GRID_SELECTOR+'\nint main(){}')
    assert result.returncode!=0


GRID_TYPE=r'''
#pragma once
#include "protocol/types.h"
namespace estimation {
// Explicit synthetic value shape. Concrete owner metadata remains T13a work.
struct GridSnapshot {
 int8_t *cells=nullptr; size_t capacity=0;
 protocol::BootIdentity boot={7,9};
 protocol::Optional<protocol::Stamp> stamp={};
 protocol::Revision revision={};
 uint64_t generation=3,acquisition_id=5,acquired_us=100,odom_epoch=6,grid_revision=8;
 protocol::Pose2 origin={}; double resolution_m=0.1;
 uint16_t width=0,height=0; uint8_t status=0;
};
}
'''


@pytest.mark.parametrize('defect',[None,'success','sufficient-success','metadata','backing','pointer','capacity',
                                    'heap','motor','driver','late-mutation'])
def test_actual_grid_lifecycle_helper(tmp_path,defect):
    (tmp_path/'estimation').mkdir()
    (tmp_path/'estimation/local_grid.h').write_text(GRID_TYPE)
    (tmp_path/'estimation/service.h').write_text('#pragma once\n#include "'+str(ROOT/'include/estimation/service.h')+'"\n'+
        selection('RRV2_LOCAL_GRID_API','1')+'namespace estimation { struct GridSnapshot; bool snapshot(GridSnapshot &); }\n')
    lifecycle.grid_sdk(tmp_path)
    behavior={None:'return false;', 'success':'return true;',
        'sufficient-success':'return out.capacity==65536;',
        'metadata':'++out.grid_revision;return false;',
        'backing':'if(out.capacity)out.cells[0]=0;return false;',
        'pointer':'out.cells=nullptr;return false;', 'capacity':'out.capacity=0;return false;',
        'heap':'(void)::operator new(1);return false;',
        'motor':'control::driveBoth(0,0,0);return false;',
        'driver':'driverAccess();return false;',
        'late-mutation':'if(gridClockUs>=150000)++out.odom_epoch;return false;'}[defect]
    owner='''
void driverAccess(){abort();}
namespace estimation {
void begin(){}
void service(){}
bool snapshot(GridSnapshot &out){(void)out;'''+behavior+'''}
}
namespace navigation {void begin(){} void service(){}}
'''
    result,binary=compile_source(tmp_path,lifecycle.GRID_LIFECYCLE+owner)
    assert result.returncode==0,result.stderr
    completed=subprocess.run([str(binary)],capture_output=True)
    assert (completed.returncode==0)==(defect is None)



def native_value_types(tmp_path):
    # Probe actual public completeness, not a version guess or unfinished owner
    # import. Snapshot may include the newly concrete projection in a later owner.
    includes='''
#include "control/configuration.h"
#include "sensors/snapshot.h"
namespace control {namespace configuration {struct LocalConfig;}}
namespace sensors {struct ConfigSnapshot;}
'''
    result,binary=compile_source(tmp_path,includes+r'''
#include <type_traits>
#include <stdio.h>
template<class T,class=void> struct Complete:std::false_type{};
template<class T> struct Complete<T,decltype(void(sizeof(T)))>:std::true_type{};
int main(){printf("%d %d",int(Complete<control::configuration::LocalConfig>::value),
 int(Complete<sensors::ConfigSnapshot>::value));}
''')
    assert result.returncode==0,result.stderr
    flags=subprocess.run([str(binary)],text=True,capture_output=True,check=True).stdout
    assert flags in ('0 0','0 1','1 0','1 1')
    local,config=flags.split()
    if local=='0':
        includes+='namespace control {namespace configuration {struct LocalConfig {uint64_t robot_id=73;};}}\n'
    if config=='0':
        includes+='namespace sensors {struct ConfigSnapshot {}; }\n'
    return includes


CONTROL_CHECK=r'''
#include "control/service.h"
#include <assert.h>
#include <string.h>
#include <type_traits>
static_assert(std::is_same<decltype(&control::readLocalConfig),protocol::Result (*)(control::configuration::LocalConfig &)>::value,"local config signature");
static_assert(std::is_same<decltype(&control::readRevision),bool (*)(protocol::Revision &)>::value,"revision signature");
static_assert(std::is_same<decltype(&control::validateReset),protocol::Result (*)(const protocol::ResetBarrier &)>::value,"validate signature");
static_assert(std::is_same<decltype(&control::finishReset),protocol::Result (*)(const protocol::ResetBarrier &,const protocol::Revision &)>::value,"finish signature");
void notReady(protocol::Result r){assert(protocol::valid(r)&&r.code==protocol::Code::not_ready);}
int main(){
 control::configuration::LocalConfig local{};local.robot_id=91;
 unsigned char localBefore[sizeof(local)];memcpy(localBefore,&local,sizeof(local));
 protocol::Revision revision{};revision.config_epoch=41;revision.calibration_revision=42;revision.active_hash.bytes[0]=43;
 protocol::ResetBarrier barrier{};barrier.id=99;barrier.old_revision=revision;
 unsigned char before[sizeof(barrier)];memcpy(before,&barrier,sizeof(barrier));
 unsigned char revBefore[sizeof(revision)];memcpy(revBefore,&revision,sizeof(revision));
 notReady(control::readLocalConfig(local));assert(memcmp(localBefore,&local,sizeof(local))==0);
 assert(!control::readRevision(revision));notReady(control::validateReset(barrier));
 notReady(control::finishReset(barrier,revision));
 assert(memcmp(before,&barrier,sizeof(barrier))==0);
 assert(memcmp(revBefore,&revision,sizeof(revision))==0);
 CHECK_EXTERNAL_CALLS
}
'''

EXTERNAL_FUNCTIONS=[
 'protocol::Result readLocalConfig(configuration::LocalConfig &){++externalCalls;return {protocol::Code::not_ready};}',
 'bool readRevision(protocol::Revision &){++externalCalls;return false;}',
 'protocol::Result validateReset(const protocol::ResetBarrier &){++externalCalls;return {protocol::Code::not_ready};}',
 'protocol::Result finishReset(const protocol::ResetBarrier &,const protocol::Revision &){++externalCalls;return {protocol::Code::not_ready};}',
]


def control_source(tmp_path,value,missing=None):
    declarations='''#include "control/service.h"
namespace control {namespace configuration {struct LocalConfig;}
protocol::Result readLocalConfig(configuration::LocalConfig &);}
'''
    source=native_value_types(tmp_path)+declarations+selection('RRV2_SENSOR_TEST_EXTERNAL_CONTROL',value)+sensor.CONTROL_UNAVAILABLE
    if value=='1':
        source+='\nint externalCalls=0;\nnamespace control {\n'
        source+='\n'.join(fn for index,fn in enumerate(EXTERNAL_FUNCTIONS) if index!=missing)+'\n}\n'
    return source+CONTROL_CHECK.replace('CHECK_EXTERNAL_CALLS','assert(externalCalls==4);' if value=='1' else '')


@pytest.mark.parametrize('value',[None,'0','1'])
def test_actual_unavailable_control_ports_and_external_linkage(tmp_path,value):
    # This exact block is concatenated into the production shared HARNESS.
    assert sensor.CONTROL_UNAVAILABLE in sensor.HARNESS
    result,binary=compile_source(tmp_path,control_source(tmp_path,value))
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


@pytest.mark.parametrize('missing',range(4))
def test_external_control_requires_every_collaborator(tmp_path,missing):
    result,_=compile_source(tmp_path,control_source(tmp_path,'1',missing))
    assert result.returncode!=0
    assert 'Undefined symbols' in result.stderr or 'undefined reference' in result.stderr


@pytest.mark.parametrize('value',['-1','2','true','false','1u','0.0','"1"','unknown','','1+0','(1)','01','0x1'])
def test_external_control_selector_rejects_malformed(tmp_path,value):
    result,_=compile_source(tmp_path,control_source(tmp_path,value))
    assert result.returncode!=0


def test_actual_lifecycle_unavailable_ports_preserve_output(tmp_path):
    # Public declarations + exact lifecycle definitions; use a safe explicit
    # LocalConfig value while its real definition is not yet on main.
    extra=r'''
int main(){
 control::configuration::LocalConfig local{};local.robot_id=71;
 unsigned char localBefore[sizeof(local)];memcpy(localBefore,&local,sizeof(local));
 assert(control::readLocalConfig(local).code==protocol::Code::not_ready&&memcmp(localBefore,&local,sizeof(local))==0);
 protocol::Revision revision{};revision.config_epoch=31;
 assert(!control::readRevision(revision)&&revision.config_epoch==31);
 protocol::StateSample state{};unsigned char stateBefore[sizeof(state)];memcpy(stateBefore,&state,sizeof(state));
 assert(!control::captureState(state)&&memcmp(stateBefore,&state,sizeof(state))==0);
 protocol::ResetBarrier barrier{};barrier.id=13;
 assert(control::validateReset(barrier).code==protocol::Code::not_ready&&barrier.id==13);
 sensors::SensorSnapshot out{};uint8_t storage[16384];memset(storage,73,sizeof(storage));out.storage=storage;out.capacity=sizeof(storage);
 unsigned char before[sizeof(out)];memcpy(before,&out,sizeof(out));
 assert(!sensors::snapshot(out)&&memcmp(before,&out,sizeof(out))==0);
 for(auto v:storage)assert(v==73);
 assert(!protocol::valid(diagnostics::snapshot().identity));
 protocol::Identity id={1,2,3};uint64_t generation=4;
 assert(!fleetCurrentSession(id,generation)&&id.robot_id==1&&id.boot_id==2&&id.session_id==3&&generation==4);
}
'''
    result,binary=compile_source(tmp_path,native_value_types(tmp_path)+'#include <stdlib.h>\n#include <assert.h>\n#include <string.h>\n'+lifecycle.GRID_UNAVAILABLE+extra)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


@pytest.mark.parametrize('effect',[
    'control::beginReset(barrier);',
    'control::finishReset(barrier,revision);',
    'sensors::configure(config,barrier);',
    'control::driveBoth(0,0,0);',
    'control::driveSpeed(0,0,0);',
    'control::stopAllMotors();',
    'sensors::setDemand(sensors::Demand{});',
    'sensors::releaseDemand(1);',
])
def test_unconfigured_lifecycle_rejects_effects(tmp_path,effect):
    source=native_value_types(tmp_path)+'#include <stdlib.h>\n'+lifecycle.GRID_UNAVAILABLE+r'''
int main(){protocol::ResetBarrier barrier{};protocol::Revision revision{};sensors::ConfigSnapshot config{};
(void)barrier;(void)revision;(void)config;
'''+effect+'}'
    result,binary=compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    assert subprocess.run([str(binary)],capture_output=True).returncode!=0


@pytest.mark.parametrize('value',[None,'0'])
def test_actual_legacy_body_remains_inert(tmp_path,value):
    (tmp_path/'estimation').mkdir()
    (tmp_path/'estimation/service.h').write_text('#pragma once\n#include "'+str(ROOT/'include/estimation/service.h')+'"\n'+selection('RRV2_LOCAL_GRID_API',value))
    source=lifecycle.LEGACY_LIFECYCLE+r'''
#include <assert.h>
static unsigned begins=0,steps=0,navBegins=0,navSteps=0;
namespace estimation {void begin(){++begins;} void service(){++steps;}}
namespace navigation {void begin(){++navBegins;} void service(){++navSteps;}}
struct Check {~Check(){assert(begins==1&&navBegins==1&&steps==100&&navSteps==100);}} check;
'''
    result,binary=compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


@pytest.mark.parametrize('real',[False,True])
def test_demand_sdk_matches_public_signature(tmp_path,real):
    header=str(ROOT/'include/sensors/demand.h') if real else 'sensors/demand.h'
    source=f'#include "{header}"\n'+r'''
#include <type_traits>
static_assert(std::is_same<decltype(&sensors::setDemand),protocol::Result (*)(const sensors::Demand &)>::value,"demand signature");
static_assert(std::is_same<decltype(&sensors::releaseDemand),void (*)(uint64_t)>::value,"release signature");
static_assert(std::is_same<decltype(sensors::Demand{}.consumer_id),uint64_t>::value,"consumer");
static_assert(std::is_same<decltype(sensors::Demand{}.expires_us),uint64_t>::value,"expiry");
static_assert(std::is_same<decltype(sensors::Demand{}.min_rate_hz),uint16_t>::value,"rate");
static_assert(int(sensors::DemandKind::safety)==0&&int(sensors::DemandKind::mapping)==1&&
 int(sensors::DemandKind::recording)==2&&int(sensors::DemandKind::calibration)==3&&int(sensors::DemandKind::viewer)==4,"kinds");
int main(){}
'''
    result,binary=compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


def test_boot_local_evidence_does_not_create_wire_stamp(tmp_path):
    # Actual shared protocol validator stays strict; this provider only documents
    # the mapping-owned local value, and does not change shared Stamp semantics.
    source=r'''
#include "protocol/types.h"
#include <assert.h>
int main(){
 protocol::BootIdentity boot={7,9};assert(protocol::valid(boot));
 protocol::Stamp stamp{};stamp.identity.kind=protocol::IdentityKind::boot;stamp.identity.boot=boot;
 stamp.stream={"tof:0",5};stamp.acquisition_id=1;stamp.acquired_us={true,100};
 assert(!protocol::valid(stamp));
}
'''
    result,binary=compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)


def test_demand_sdk_has_actual_public_layout(tmp_path):
    layouts=[]
    for header in ('sensors/demand.h',str(ROOT/'include/sensors/demand.h')):
        source=f'#include "{header}"\n'+r'''
#include <stdio.h>
#include <stddef.h>
#include <type_traits>
static_assert(std::is_same<decltype(sensors::Demand{}.kind),sensors::DemandKind>::value,"kind member");
static_assert(std::is_same<std::underlying_type<sensors::DemandKind>::type,uint8_t>::value,"kind width");
int main(){using D=sensors::Demand;printf("%zu:%zu:%zu:%zu:%zu:%zu",sizeof(D),alignof(D),
 offsetof(D,consumer_id),offsetof(D,kind),offsetof(D,expires_us),offsetof(D,min_rate_hz));}
'''
        result,binary=compile_source(tmp_path,source)
        assert result.returncode==0,result.stderr
        layouts.append(subprocess.run([str(binary)],text=True,capture_output=True,check=True).stdout)
    assert layouts[0]==layouts[1]


@pytest.mark.parametrize('complete',[False,True])
def test_safe_value_completion_uses_public_header_evidence(tmp_path,complete):
    # Explicit synthetic public headers prove future concrete types never receive
    # a duplicate fallback definition. No unmerged owner implementation imported.
    (tmp_path/'control').mkdir();(tmp_path/'sensors').mkdir()
    local='struct LocalConfig {uint64_t robot_id=17;};' if complete else 'struct LocalConfig;'
    config='struct ConfigSnapshot {uint64_t sentinel=19;};' if complete else 'struct ConfigSnapshot;'
    (tmp_path/'control/configuration.h').write_text('#pragma once\n#include <stdint.h>\nnamespace control {namespace configuration {'+local+'}}')
    (tmp_path/'sensors/snapshot.h').write_text('#pragma once\n#include <stdint.h>\nnamespace sensors {'+config+'}')
    source=native_value_types(tmp_path)+'\nint main(){control::configuration::LocalConfig local{};sensors::ConfigSnapshot config{};(void)local;(void)config;}'
    if complete:assert 'robot_id=73' not in source and 'struct ConfigSnapshot {}' not in source
    else:assert 'robot_id=73' in source and 'struct ConfigSnapshot {}' in source
    result,binary=compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True)
