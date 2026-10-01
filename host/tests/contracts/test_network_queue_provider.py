"""Exercise the exact shared completion oracle without an unfinished queue owner."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / 'host/tests/foundation/native_network_binding.cpp'


def helper():
    source = FIXTURE.read_text()
    return source.split('// BEGIN queue completion expectations:', 1)[1].split(
        '// END queue completion expectations.', 1)[0].split('\n', 1)[1]


MAIN = r'''
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];
 uint8_t ack[]={10,0,0,0,0},path[]={'p','a','t','h'},state[76]={},log[]={'R','R','D','1'};
 fleet::put(state,9001,8);fleet::put(state+8,876543,8);
 fleet::put(state+16,7,4);fleet::put(state+20,8,4);
 fleet::put(state+56,101,4);fleet::put(state+60,uint32_t(-202),4);
 state[64]=25;state[65]=uint8_t(-26);state[66]=uint8_t(-40);state[67]=3;
 fleet::put(state+68,200000,4);fleet::put(state+72,999,4);
 std::string text(1024,'x');
 std::vector<fleet_contract::Frame> frames;
 auto append=[&](uint8_t kind,const uint8_t *data,size_t size){
  fleet_contract::Frame f;f.version=2;f.robot_id=123;f.boot_id=456;f.session_id=789;
  f.seq=frames.size()+1;f.kind=kind;f.payload=data;f.size=size;frames.push_back(f);
 };
 // A prior ACK with identical correlation must never satisfy the new completion.
 append(fleet::ACK,ack,sizeof(ack));append(fleet::ACK,ack,sizeof(ack));append(12,path,sizeof(path));
 if(mode!="control-only"&&mode!="legacy-mutated"){append(fleet::STATE,state,sizeof(state));append(fleet::LOG,log,sizeof(log));}
 if(mode=="missing-ack")frames.erase(frames.begin()+1);
 if(mode=="missing-result")frames.erase(frames.begin()+2);
 if(mode=="duplicate-ack")frames.insert(frames.begin()+2,frames[1]);
 if(mode=="duplicate-result")frames.insert(frames.begin()+3,frames[2]);
 if(mode=="reordered")std::swap(frames[1],frames[2]);
 if(mode=="early-telemetry")std::swap(frames[2],frames[3]);
 if(mode=="correlation")ack[0]=11;
 if(mode=="status")ack[4]=1;
 if(mode=="ack-size")frames[1].size=4;
 if(mode=="mutated"||mode=="legacy-mutated")path[0]='X';
 if(mode=="result-size")frames[2].size=3;
 if(mode=="result-kind")frames[2].kind=fleet::LOG;
 if(mode=="robot")frames[2].robot_id++;
 if(mode=="boot")frames[2].boot_id++;
 if(mode=="session")frames[2].session_id++;
 if(mode=="version")frames[2].version=1;
 if(mode=="trailing-identity")frames.back().boot_id++;
 if(mode=="unexpected-kind")frames.back().kind=fleet::COMMAND;
 if(mode=="empty-log")frames.back().size=0;
 if(mode=="oversize-log"){text+='x';frames.back().payload=reinterpret_cast<const uint8_t*>(text.data());frames.back().size=text.size();}
 if(mode=="log-boundary"){frames.back().payload=reinterpret_cast<const uint8_t*>(text.data());frames.back().size=text.size();}
 if(mode=="utf8"){log[0]=0xf0;log[1]=0x9f;log[2]=0x98;log[3]=0x80;}
 if(mode=="invalid-utf8")log[0]=0xff;
 if(mode=="truncated-utf8")log[3]=0xc2;
 if(mode=="overlong-utf8"){log[0]=0xc0;log[1]=0x80;}
 if(mode=="surrogate-utf8"){log[0]=0xed;log[1]=0xa0;log[2]=0x80;}
 if(mode=="credential"){frames.back().payload=reinterpret_cast<const uint8_t*>(RRV2_FLEET_TOKEN);frames.back().size=32;}
 if(mode=="null-log")frames.back().payload=nullptr;
 if(mode=="short-state")frames[3].size=75;
 if(mode=="stamp")state[8]^=1;
 if(mode=="state-value")state[64]^=1;
 if(mode=="hash")state[24]=1;
 // Renumber structure edits so their intended rejection cannot be masked by seq.
 for(size_t i=0;i<frames.size();++i)frames[i].seq=i+1;
 if(mode=="sequence-gap")frames[2].seq++;
 if(mode=="sequence-repeat")frames[2].seq=frames[1].seq;
 if(mode=="prefix-sequence")frames[0].seq=0;
 if(mode=="selector")assert(priorityQueue==EXPECTED_QUEUE);
 assertCompletion(frames,1,123,456,789);
}
'''


def compile_helper(tmp_path, declaration):
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler, 'native compiler required'
    prefix = '' if declaration is None else f'#define RRV2_NETWORK_TX_QUEUE_VERSION {declaration}\n'
    source = tmp_path / 'completion.cpp'
    source.write_text('#include <cassert>\n#include <string>\n#include <vector>\n#include <algorithm>\n'
                      '#include "protocol/contracts.h"\n#include "protocol/types.h"\n'
                      '#define RRV2_FLEET_TOKEN "00000000000000000000000000000000"\n' + prefix + helper() + MAIN)
    binary = tmp_path / 'completion'
    result = subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                             '-DEXPECTED_QUEUE=' + ('1' if declaration == '1' else '0'),
                             '-I', str(ROOT/'include'), str(source), '-o', str(binary)],
                            capture_output=True, text=True)
    return result, binary


@pytest.fixture(scope='module', params=[None, '0', '1'])
def completion_helper(tmp_path_factory, request):
    result, binary = compile_helper(tmp_path_factory.mktemp('completion-helper'), request.param)
    assert result.returncode == 0, result.stderr
    return request.param, binary


def run(binary, mode):
    return subprocess.run([str(binary), mode], capture_output=True, text=True, timeout=10)


def test_exact_legacy_final_position_and_priority_trailing_frames(completion_helper):
    declaration, binary = completion_helper
    assert run(binary, 'control-only').returncode == 0
    assert (run(binary, 'selector').returncode == 0) == (declaration == '1')
    assert run(binary, 'legacy-mutated').returncode != 0


@pytest.mark.parametrize('mode', [
    'missing-ack', 'missing-result', 'duplicate-ack', 'duplicate-result', 'reordered',
    'early-telemetry', 'correlation', 'status', 'ack-size', 'mutated', 'result-size',
    'result-kind', 'robot', 'boot', 'session', 'version', 'trailing-identity',
    'unexpected-kind', 'empty-log', 'oversize-log', 'null-log', 'short-state',
    'invalid-utf8', 'truncated-utf8', 'overlong-utf8', 'surrogate-utf8', 'credential',
    'stamp', 'state-value', 'hash', 'sequence-gap', 'sequence-repeat', 'prefix-sequence',
])
def test_priority_completion_rejects_corrupt_evidence(mode, priority_helper):
    assert run(priority_helper, mode).returncode != 0


@pytest.fixture(scope='module')
def priority_helper(tmp_path_factory):
    result, binary = compile_helper(tmp_path_factory.mktemp('priority-helper'), '1')
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('declaration', ['true', 'false', '2', '-1', '1U', '0U', '1.0', '01', 'unknown', '', '(1)', '1+0'])
def test_queue_selector_rejects_malformed_and_unsupported(tmp_path, declaration):
    result, _ = compile_helper(tmp_path, declaration)
    assert result.returncode != 0
    assert 'unsupported network TX queue version' in result.stderr


@pytest.mark.parametrize('mode', ['log-boundary', 'utf8'])
def test_priority_completion_accepts_valid_bounded_log(priority_helper, mode):
    assert run(priority_helper, mode).returncode == 0
