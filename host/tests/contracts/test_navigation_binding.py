"""Navigation uses the generic feature/session boundaries and shared goldens."""
import csv
from pathlib import Path
import shutil
import subprocess
import pytest
from rrv2.protocol import feature_wire
from rrv2.protocol.contracts import Frame, Offer, NAVIGATION_FEATURES, ContractError
from rrv2.protocol.features import FeatureReplyBuffer
from rrv2.protocol.negotiation import PolicyOptions, select_offer, feature_bit
from rrv2.protocol.session import credential_field
from rrv2.protocol.types import Identity

IDENTITY = Identity((1 << 64) - 1, (1 << 64) - 2, (1 << 32) - 1)
with Path(__file__).with_name('navigation_golden.tsv').open() as stream:
    GOLDEN = tuple(csv.DictReader(stream, delimiter='\t'))


@pytest.mark.parametrize('row', GOLDEN, ids=lambda r: r['name'])
def test_generic_dispatch(row):
    kind, raw = int(row['kind']), bytes.fromhex(row['hex'])
    frame = Frame(kind, IDENTITY.robot_id, IDENTITY.session_id, 1, 0, raw, 2, IDENTITY.boot_id)
    if row['direction'] == 'request':
        calls = []
        value = feature_wire.decode_request(frame, IDENTITY, lambda f: calls.append(f) or True)
        assert calls == [frame]
        assert feature_wire.encode_request(value) == (kind, raw)
        assert credential_field(frame) == slice(1, 33)
        with pytest.raises(ContractError):
            feature_wire.decode_request(frame, IDENTITY, lambda _: False)
    else:
        value = feature_wire.decode_event(frame, IDENTITY)
        assert value.received_ns is None
        captured = feature_wire.decode_event(frame, IDENTITY, 18446744073709551615)
        assert captured.received_ns == 18446744073709551615
        assert feature_wire.encode_event(captured) == (kind, raw)
        assert feature_wire.encode_event(value) == (kind, raw)
        assert credential_field(frame) is None
        assert FeatureReplyBuffer((value,)).used_bytes == 34 + len(raw)
    assert feature_bit(value)


def test_navigation_feature_dependencies():
    mask = NAVIGATION_FEATURES | 2063
    offered = PolicyOptions('require_v2', mask, 0)
    assert select_offer(offered, Offer(2, 2, mask, 0), 3).supported == mask
    assert select_offer(offered, Offer(2, 2, mask, 0), 0).supported & NAVIGATION_FEATURES == 0
    for missing in (0, 1, 2, 3, 11):
        with pytest.raises(ValueError):
            PolicyOptions('require_v2', mask & ~(1 << missing), 0)
    with pytest.raises(ValueError):
        PolicyOptions('require_v2', mask & ~(1 << 6), 0)


def test_native_owned_delayed_replies(tmp_path):
    source = tmp_path/'backing.cpp'
    source.write_text(r'''
#include "protocol/session.h"
#include <cassert>
#include <cstdio>
#include <string>
#include <fstream>
#include <sstream>
int main(int argc,char **argv){
 assert(argc==2);std::ifstream input(argv[1]);std::string line;std::getline(input,line);
 static protocol::OwnedReplies replies;static protocol::OwnedDisposition disposition;
 static protocol::feature_wire::Scratch scratch;
 unsigned checked=0;
 while(std::getline(input,line)){
  std::istringstream row(line);std::string name,direction,kind,hex;
  std::getline(row,name,'\t');std::getline(row,direction,'\t');std::getline(row,kind,'\t');std::getline(row,hex,'\t');
  if(direction!="event")continue;
  uint8_t raw[726];const auto length=hex.size()/2;
  for(size_t i=0;i<length;++i)raw[i]=uint8_t(std::stoul(hex.substr(i*2,2),nullptr,16));
  const protocol::Identity identity={UINT64_MAX,UINT64_MAX-1,UINT32_MAX};
  fleet_contract::Frame f;f.version=2;f.kind=uint8_t(std::stoi(kind));f.robot_id=identity.robot_id;f.boot_id=identity.boot_id;f.session_id=identity.session_id;f.payload=raw;f.size=length;
  protocol::FeatureEvent borrowed={};assert(protocol::feature_wire::decodeEvent(f,identity,scratch,borrowed)==protocol::Code::ok);
  protocol::FeatureReplyBuffer pending;assert(pending.publish(&borrowed,1));assert(replies.admit(pending));
  protocol::Disposition next;next.mode=protocol::Mode::active;next.count=1;next.used_bytes=34+length;
  next.actions[0]={protocol::ActionKind::deliver,nullptr,&replies.view().events[0]};assert(disposition.admit(next));
  scratch.nav.event={};memset(raw,0,sizeof(raw));replies.clear();
  uint8_t bytes[726],tag=0;size_t written=0;
  assert(protocol::feature_wire::encodeEvent(*disposition.view().actions[0].event,tag,bytes,sizeof(bytes),written));
  assert(tag==f.kind&&written==length);
  for(size_t i=0;i<length;++i)assert(bytes[i]==uint8_t(std::stoul(hex.substr(i*2,2),nullptr,16)));
  assert(!disposition.admit(disposition.view()));disposition.clear();++checked;
 }
 assert(checked>20);
}
''')
    root = Path(__file__).resolve().parents[3]
    binary = tmp_path/'backing'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
                             '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                             '-I', str(root/'include'), str(source), '-o', str(binary)],
                            capture_output=True, text=True, timeout=30)
    (tmp_path/'compile.stdout').write_text(result.stdout)
    (tmp_path/'compile.stderr').write_text(result.stderr)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([str(binary), str(Path(__file__).with_name('navigation_golden.tsv'))],
                            capture_output=True, text=True, timeout=5)
    (tmp_path/'backing.stdout').write_text(result.stdout)
    (tmp_path/'backing.stderr').write_text(result.stderr)
    assert result.returncode == 0, result.stderr
