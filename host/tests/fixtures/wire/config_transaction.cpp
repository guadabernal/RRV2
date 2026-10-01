// Native conformance driver; fixtures and credentials are synthetic only.
#include "protocol/config_transaction.h"
#include "protocol/session.h"
#include <assert.h>
#include <iostream>
#include <string>
#include <vector>
namespace cw = protocol::config_wire;
using protocol::Code;
const protocol::Identity current = {0x123456789abcULL, 0x1020304050607080ULL, 0x12345678};
bool authenticate(const fleet_contract::Frame &frame) {
  protocol::Optional<size_t> field = {};
  if (!protocol::credentialField(frame, field) || !field.present) return false;
  for (size_t i = 0; i < 32; ++i) if (frame.payload[field.value+i] != '0') return false;
  return true;
}
const char *name(Code code) {
  switch (code) {
    case Code::invalid: return "invalid"; case Code::unsupported: return "unsupported";
    case Code::stale: return "stale"; case Code::unauthorized: return "unauthorized";
    default: assert(false); return "unexpected";
  }
}
int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    assert(line.size() >= 1 && (line.size()-1)%2 == 0);
    char mode=line[0]; std::vector<uint8_t> bytes;
    for (size_t i=1; i<line.size(); i+=2) bytes.push_back(uint8_t(std::stoul(line.substr(i,2), nullptr, 16)));
    fleet_contract::Frame frame;
    if (!fleet_contract::decode(bytes.data(), bytes.size(), frame, true)) { std::cout << "invalid\n"; continue; }
    uint8_t payload[4096]; memset(payload, 0xa5, sizeof(payload)); size_t written=99;
    if (mode == 'L') {
      assert(frame.version==1 && frame.kind==fleet::COMMAND && frame.size==fleet::CONFIG_SIZE);
      fleet::SpeedConfig cfg; assert(fleet::decodeConfig(frame.payload, cfg));
      assert(cfg.motorSign[0]==-1 && cfg.motorSign[1]==1 && cfg.encSign[0]==1 && cfg.encSign[1]==-1);
      assert(cfg.kff==.02f && cfg.kp==.01f && cfg.ki==.05f && cfg.minPwm==20);
      fleet::CommandGuard guard; guard.id=frame.robot_id; guard.session=frame.session_id; guard.welcomed=true;
      assert(guard.check(bytes.data(), frame.payload, frame.size, frame.uptime_ms, "00000000000000000000000000000000", true)==fleet::OK);
      std::cout << "legacy\n"; continue;
    }
    if (mode == 'Q') {
      protocol::ConfigRequest request={}; request.transaction_id=999;
      protocol::ConfigRequest before=request;
      Code status=cw::decodeRequest(frame,current,authenticate,request);
      if (status!=Code::ok) { assert(memcmp(&before,&request,sizeof(request))==0); std::cout<<name(status)<<'\n'; continue; }
      assert(cw::encodeRequest(request,payload,sizeof(payload),written));
      // Codec emits zero credentials; the existing private sealing callback owns filling them.
      for (size_t i=9;i<41;++i) assert(payload[i]==0);
      memset(payload+9,'0',32);
      if (request.action==protocol::ConfigAction::chunk) assert(request.data.data==frame.payload+45);
      uint8_t sentinel[4096]; memset(sentinel,0xa5,sizeof(sentinel)); size_t failed=1;
      assert(!cw::encodeRequest(request,sentinel,written-1,failed) && failed==0);
      for (auto b:sentinel) assert(b==0xa5);
      request.transaction_id=0; failed=1;
      assert(!cw::encodeRequest(request,sentinel,sizeof(sentinel),failed) && failed==0);
      for (auto b:sentinel) assert(b==0xa5);
    } else {
      assert(mode=='R'); protocol::ConfigResult result={}; result.transaction_id=999;
      protocol::ConfigResult before=result;
      Code status=cw::decodeResult(frame,current,result);
      if (status!=Code::ok) { assert(memcmp(&before,&result,sizeof(result))==0); std::cout<<name(status)<<'\n'; continue; }
      assert(cw::encodeResult(result,payload,sizeof(payload),written));
      uint8_t sentinel[82]; memset(sentinel,0xa5,sizeof(sentinel)); size_t failed=1;
      assert(!cw::encodeResult(result,sentinel,81,failed) && failed==0);
      for (auto b:sentinel) assert(b==0xa5);
      result.result=9; failed=1;
      assert(!cw::encodeResult(result,sentinel,sizeof(sentinel),failed) && failed==0);
      for (auto b:sentinel) assert(b==0xa5);
    }
    assert(written==frame.size && memcmp(payload,frame.payload,written)==0);
    frame.payload=payload; frame.size=written;
    uint8_t output[4130]; assert(fleet_contract::encode(frame,output,sizeof(output),written));
    const char *hex="0123456789abcdef";
    for (size_t i=0;i<written;++i) std::cout<<hex[output[i]>>4]<<hex[output[i]&15];
    std::cout<<'\n';
  }
}
