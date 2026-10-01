#include "protocol/session.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
using namespace protocol;
static uint8_t input[4130], output[4130];
static feature_wire::Scratch scratch;
static bool authorized=true;
bool auth(const fleet_contract::Frame&){return authorized;}
int main(int argc,char**argv){
  if(argc!=3)return 2;
  const size_t length=strlen(argv[2])/2;if(length>sizeof(input)||strlen(argv[2])%2)return 2;
  for(size_t i=0;i<length;++i){unsigned n=0;if(sscanf(argv[2]+i*2,"%2x",&n)!=1)return 2;input[i]=n;}
  fleet_contract::Frame f;Identity id={1,99,10};
  if(!fleet_contract::decode(input,length,f,true)){puts("error");return 0;}
  size_t n=0;uint8_t kind=0;bool ok=false;
  if(!strcmp(argv[1],"request")||!strcmp(argv[1],"unauthorized")){
    authorized=strcmp(argv[1],"unauthorized")!=0;FeatureRequest r={};
    ok=feature_wire::decodeRequest(f,id,auth,scratch,r)==Code::ok&&feature_wire::encodeRequest(r,kind,output,sizeof(output),n);
  }else{FeatureEvent e={};ok=feature_wire::decodeEvent(f,id,scratch,e)==Code::ok&&feature_wire::encodeEvent(e,kind,output,sizeof(output),n);}
  if(!ok){puts("error");return 0;}
  printf("%u ",unsigned(kind));for(size_t i=0;i<n;++i)printf("%02x",output[i]);puts("");return 0;
}
