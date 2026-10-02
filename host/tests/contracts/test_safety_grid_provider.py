"""Independent compiled old/new pre-grid motion contract; no future owner import."""
import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('grid_provider_fixture',ROOT/'host/tests/mapping/test_local_grid.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)


def compile_case(tmp_path, marker, *, missing=None):
    declarations={'startLocal':'protocol::Result startLocal();',
                  'serviceLocal':'void serviceLocal();',
                  'transportRetired':'protocol::Result transportRetired();'}
    # Synthetic declarations use real protocol types without inheriting a future owner.
    source='#include "protocol/features.h"\n#undef RRV2_CONTROL_LOCAL_API\n'
    if marker is not None:source+='#define RRV2_CONTROL_LOCAL_API '+marker+'\n'
    source+='namespace control {'+''.join(v for k,v in declarations.items() if k!=missing)+'}\n'
    source+=fixture.GRID_LOCAL_SELECTION+r'''
#include <cassert>
#include <cstring>
static bool success=true,moving=false,dirty=false;static unsigned dispatches=0,steps=0,unavailable=0;
static uint32_t pwm[4]={};
static struct {bool pending=false,configured=false;}state;
namespace control {
protocol::Result dispatchFeature(const protocol::FeatureRequest&,protocol::FeatureReplyBuffer &out){
 ++dispatches;out.count=1;out.events[0]={};out.events[0].kind=protocol::FeatureKind::command;
 out.events[0].command.result=success?0:1;if(dirty)pwm[0]=1;return {protocol::Code::ok};
}
bool captureState(protocol::StateSample &out){out={};out.pwm_left=moving?1:0;return true;}
}
static void stepGrid(){++steps;}
static void unavailableGrid(){++unavailable;}
int main(int argc,char**argv){assert(argc==2);(void)stepGrid;(void)unavailableGrid;(void)state;
 const bool modern=MODERN;
 success=!modern;
 if(!strcmp(argv[1],"wrong_reply"))success=!success;
 if(!strcmp(argv[1],"moving"))moving=true;
 if(!strcmp(argv[1],"dirty"))dirty=true;
 protocol::FeatureRequest request={};protocol::FeatureReplyBuffer reply;
'''+fixture.GRID_PRE_READY_MOTION+r'''
 assert(dispatches==1 && steps==unsigned(!modern) && unavailable==unsigned(!modern));
}
'''
    source=source.replace('MODERN','true' if marker=='1' else 'false')
    path=tmp_path/'fixture.cpp';path.write_text(source);binary=tmp_path/'fixture'
    result=subprocess.run([shutil.which('clang++'),'-std=c++11','-Wall','-Wextra','-Werror',
        '-I',str(ROOT/'include'),str(path),'-o',str(binary)],capture_output=True,text=True)
    return result,binary


@pytest.mark.parametrize('marker',[None,'0','1'])
def test_actual_motion_branch_positive_and_reply_rejection(tmp_path,marker):
    result,binary=compile_case(tmp_path,marker)
    assert result.returncode==0,result.stderr
    assert subprocess.run([str(binary),'valid'],capture_output=True).returncode==0
    assert subprocess.run([str(binary),'wrong_reply'],capture_output=True).returncode!=0
    if marker=='1':
        for invalid in ('moving','dirty'):
            assert subprocess.run([str(binary),invalid],capture_output=True).returncode!=0


@pytest.mark.parametrize('marker',['','true','false','2','-1','1u','1+0','(1)','01','0x1'])
def test_strict_actual_declaration_rejects_malformed(tmp_path,marker):
    result,_=compile_case(tmp_path,marker)
    assert result.returncode!=0


@pytest.mark.parametrize('missing',['startLocal','serviceLocal','transportRetired'])
def test_partial_owner_declaration_is_rejected(tmp_path,missing):
    result,_=compile_case(tmp_path,'1',missing=missing)
    assert result.returncode!=0


@pytest.mark.parametrize('contract',['off','fast'])
def test_actual_traversal_is_independent_of_fma_contraction(tmp_path,contract):
    binary=tmp_path/'grid'
    result=subprocess.run([shutil.which('clang++'),'-std=c++11','-O2','-Wall','-Wextra','-Werror',
        '-ffp-contract='+contract,'-fsanitize=address,undefined','-I',str(ROOT/'include'),
        str(ROOT/'src/estimation/local_grid.cpp'),str(ROOT/'host/tests/mapping/grid_harness.cpp'),
        '-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    for ray in fixture.RAY_CASES:
        lines=fixture.run(binary,'trace',' '.join(map(str,(24,24,.1,*ray,1)))).splitlines()
        assert list(map(int,lines[1].split()))==fixture.ray_cell_oracle(tuple(map(float,lines[0].split())),.1,24,24,ray,1)
