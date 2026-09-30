#include "protocol/contracts.h"
#include <cassert>
#include <iostream>
#include <string>
#include <vector>

int main() {
  using namespace fleet_contract;
  // Public encode failures must not partially write caller storage.
  uint8_t out[8192]; memset(out, 0xa5, sizeof(out)); size_t written=123;
  Frame f; f.kind=1; f.robot_id=1; f.session_id=1;
  assert(!encode(f,out,25,written) && written==0 && out[0]==0xa5);
  f.size=4097; f.payload=out;
  assert(!encode(f,out,sizeof(out),written) && written==0 && out[0]==0xa5);
  f.size=1; f.payload=nullptr;
  assert(!encode(f,out,sizeof(out),written));
  f.size=0; f.version=2;
  assert(!encode(f,out,sizeof(out),written)); // zero boot
  Offer invalid; invalid.required=1;
  assert(!encodeOffer(invalid,out,sizeof(out)) && out[0]==0xa5);
  std::string line;
  while (std::getline(std::cin,line)) {
    if (line.size()<2) return 2;
    std::string hex=line.substr(2); std::vector<uint8_t> raw;
    for(size_t i=0;i<hex.size();i+=2) raw.push_back(uint8_t(std::stoul(hex.substr(i,2),nullptr,16)));
    bool ok=false; size_t n=0;
    if(line[0]=='O') {
      Offer o; o.supported=123;
      ok=decodeOffer(raw.data(),raw.size(),o);
      if(ok) {ok=encodeOffer(o,out,sizeof(out));n=OFFER_SIZE;}
      else assert(o.supported==123);
    } else {
      Frame decoded; decoded.robot_id=123;
      ok=decode(raw.data(),raw.size(),decoded,line[1]=='1');
      if(ok) ok=encode(decoded,out,sizeof(out),n);
      else assert(decoded.robot_id==123);
    }
    if(!ok) {std::cout<<"ERROR\n";continue;}
    const char *digits="0123456789abcdef";
    for(size_t i=0;i<n;++i) std::cout<<digits[out[i]>>4]<<digits[out[i]&15];
    std::cout<<'\n';
  }
}
