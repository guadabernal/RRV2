#include "protocol/navigation_wire.h"
#include <iostream>
#include <string>
#include <vector>
#include <cstdlib>

int main(int argc,char **argv) {
  if(argc!=4)return 3;
  const unsigned kind=unsigned(std::strtoul(argv[2],nullptr,10));
  const std::string text=argv[3];
  if(text.size()%2||text.size()>2*protocol::navigation::maxRequest+2)return 3;
  std::vector<uint8_t> bytes;
  for(size_t i=0;i<text.size();i+=2){
    const auto digit=[](char c)->int{return c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:-1;};
    int a=digit(text[i]),b=digit(text[i+1]);if(a<0||b<0)return 3;
    bytes.push_back(uint8_t(a*16+b));
  }
  const protocol::Identity identity={UINT64_MAX,UINT64_MAX-1,UINT32_MAX};
  const protocol::Bytes input={bytes.data(),bytes.size()};
  uint8_t output[protocol::navigation::maxRequest]{};
  size_t written=0;
  bool accepted=false;
  if(std::string(argv[1])=="request"){
    protocol::navigation::Request request,before;
    memset(&request,0xa5,sizeof(request));memcpy(&before,&request,sizeof(request));
    accepted=kind<=255&&protocol::navigation_wire::decodeRequest(uint8_t(kind),input,identity,request);
    if(!accepted)return memcmp(&before,&request,sizeof(request))?4:2;
    if(!protocol::navigation_wire::encodeRequest(request,output,sizeof(output),written))return 4;
  }else if(std::string(argv[1])=="event"){
    protocol::navigation::Event event,before;
    memset(&event,0xa5,sizeof(event));memcpy(&before,&event,sizeof(event));
    accepted=kind<=255&&protocol::navigation_wire::decodeEvent(uint8_t(kind),input,identity,event);
    if(!accepted)return memcmp(&before,&event,sizeof(event))?4:2;
    if(!protocol::navigation_wire::encodeEvent(event,output,sizeof(output),written))return 4;
  }else return 3;
  static const char hex[]="0123456789abcdef";
  for(size_t i=0;i<written;++i)std::cout<<hex[output[i]>>4]<<hex[output[i]&15];
  std::cout<<'\n';
  return 0;
}
