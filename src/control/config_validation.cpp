#include "control/config_validation.h"
#include "control/local_safety.h"
#include "navigation/owner.h"
#include <mbedtls/sha256.h>
#include <stdlib.h>
#include <stdio.h>
#include <limits.h>
#include <ctype.h>
#include <initializer_list>

namespace control { namespace configuration {
namespace {
enum class Kind : uint8_t { object, array, string, number, integer, boolean, enumerated };
struct Node { uint16_t start, end, next, count; Kind kind; };
struct Field { const char *name; uint16_t rule; bool required; };
struct Rule {
  Kind kind; uint16_t first, count, item, low, high;
  double minimum, maximum; bool exclusive; uint8_t pattern;
};
#include "control/config_schema.inc"
constexpr uint16_t missing = UINT16_MAX;
// Validation storage has application lifetime (not the small ESP task stack).
// The owner loop serializes use; no threads/callbacks may retain this workspace.
struct Json {
  Node nodes[1024]; uint16_t used = 0;
  const uint8_t *data = nullptr; size_t size = 0, at = 0;
  bool literal(uint16_t n, const char *s) const {
    return n != missing && nodes[n].end - nodes[n].start == strlen(s) && !memcmp(data + nodes[n].start, s, strlen(s));
  }
  bool str(uint16_t n, const char *s) const {
    return n != missing && nodes[n].kind == Kind::string && nodes[n].end - nodes[n].start == strlen(s)+2 &&
      !memcmp(data + nodes[n].start+1, s, strlen(s));
  }
  double number(uint16_t n) const {
    if (n == missing || nodes[n].kind != Kind::number) return NAN;
    char value[48] = {}; size_t count = nodes[n].end - nodes[n].start;
    if (count >= sizeof(value)) return NAN;
    memcpy(value, data + nodes[n].start, count); return strtod(value, nullptr);
  }
  uint16_t get(uint16_t n, const char *key) const {
    if (n == missing || nodes[n].kind != Kind::object) return missing;
    for (uint16_t i=n+1; i<nodes[n].next; i=nodes[i+1].next) if (str(i,key)) return i+1;
    return missing;
  }
  uint16_t index(uint16_t n, size_t offset) const {
    if (n == missing || nodes[n].kind != Kind::array) return missing;
    uint16_t i=n+1; while(offset-- && i<nodes[n].next) i=nodes[i].next;
    return i<nodes[n].next ? i : missing;
  }
  double val(uint16_t n, const char *key) const { return number(get(n,key)); }
  bool eq(uint16_t a, uint16_t b) const {
    return a!=missing && b!=missing && nodes[a].end-nodes[a].start == nodes[b].end-nodes[b].start &&
      !memcmp(data+nodes[a].start,data+nodes[b].start,nodes[a].end-nodes[a].start);
  }
  bool string(uint16_t &characters) {
    characters=0; ++at;
    while(at<size) {
      unsigned c=data[at++];
      if(c=='"') return true;
      if(c<32) return false;
      if(c=='\\') {
        if(at==size) return false;
        c=data[at++];
        if(c=='u') {
          if(size-at<4 || data[at]!='0' || data[at+1]!='0') return false;
          auto hex=[](unsigned x)->int { return x>='0'&&x<='9'?x-'0':x>='a'&&x<='f'?x-'a'+10:-1; };
          int hi=hex(data[at+2]),lo=hex(data[at+3]); if(hi<0||lo<0) return false;
          c=hi*16+lo; at+=4;
          if(c>=32 || c==8 || c==9 || c==10 || c==12 || c==13) return false;
        } else if(c!='"' && c!='\\' && c!='b' && c!='f' && c!='n' && c!='r' && c!='t') return false;
      } else if(c>=128) {
        unsigned trailing=0, minimum=0;
        if(c>=0xc2 && c<=0xdf) {trailing=1;minimum=0x80;c&=31;}
        else if(c>=0xe0 && c<=0xef) {trailing=2;minimum=0x800;c&=15;}
        else if(c>=0xf0 && c<=0xf4) {trailing=3;minimum=0x10000;c&=7;}
        else return false;
        if(size-at<trailing) return false;
        while(trailing--) {unsigned d=data[at++];if((d&0xc0)!=0x80)return false;c=(c<<6)|(d&63);}
        if(c<minimum || c>0x10ffff || (c>=0xd800 && c<=0xdfff)) return false;
      }
      ++characters;
    }
    return false;
  }
  bool numeric(uint16_t start) {
    while(at<size && (isdigit(data[at]) || data[at]=='-' || data[at]=='+' || data[at]=='.' || data[at]=='e' || data[at]=='E')) ++at;
    const size_t len=at-start; if(!len || len>=48) return false;
    char input[48]={}; memcpy(input,data+start,len);
    char *end=nullptr; const double value=strtod(input,&end);
    if(end!=input+len || !isfinite(value) || fabs(value)>9007199254740991.) return false;
    char canonical[64]={};
    if(floor(value)==value) snprintf(canonical,sizeof(canonical),"%.0f",value==0?0:value);
    else {
      char shortest[48]={};
      for(int precision=1;precision<=17;++precision) {
        snprintf(shortest,sizeof(shortest),"%.*g",precision,value);
        if(strtod(shortest,nullptr)==value) break;
      }
      char digits[32]={}; int count=0, decimal=-1, exponent=0;
      const char *p=shortest; bool negative=*p=='-'; if(negative)++p;
      for(;*p && *p!='e';++p) {if(*p=='.')decimal=count;else digits[count++]=*p;}
      if(decimal<0)decimal=count;
      if(*p=='e')exponent=atoi(p+1);
      decimal+=exponent;
      while(count>1 && digits[0]=='0') {memmove(digits,digits+1,--count);--decimal;}
      while(count>1 && digits[count-1]=='0')--count;
      char *dest=canonical; if(negative)*dest++='-';
      // Python repr uses fixed notation for decimal exponents -4..15.
      if(decimal> -4 && decimal<=16) {
        if(decimal<=0) { *dest++='0';*dest++='.';for(int i=0;i< -decimal;++i)*dest++='0';memcpy(dest,digits,count);dest+=count; }
        else {for(int i=0;i<decimal || i<count;++i){if(i==decimal)*dest++='.';*dest++=i<count?digits[i]:'0';}}
      } else {
        *dest++=digits[0]; if(count>1){*dest++='.';memcpy(dest,digits+1,count-1);dest+=count-1;}
        snprintf(dest,16,"e%+03d",decimal-1);dest+=strlen(dest);
      }
      *dest=0;
    }
    return strlen(canonical)==len && !memcmp(input,canonical,len);
  }
  bool parse(unsigned depth=0) {
    if(depth>32 || at>=size || used==1024) return false;
    uint16_t n=used++; nodes[n]={uint16_t(at),0,0,0,Kind::number};
    const unsigned c=data[at];
    if(c=='{' || c=='[') {
      bool object=c=='{';nodes[n].kind=object?Kind::object:Kind::array; ++at;
      uint16_t previous=missing;
      if(at<size && data[at]!=(object?'}':']')) for(;;) {
        if(object) {
          if(at>=size || data[at]!='"')return false;
          uint16_t key=used;if(!parse(depth+1))return false;
          // Keys are canonical ASCII and strictly increasing: duplicates reject.
          for(size_t i=nodes[key].start+1;i<nodes[key].end-1;++i)if(data[i]>=128||data[i]=='\\')return false;
          if(previous!=missing) {
            size_t a=nodes[previous].end-nodes[previous].start-2,b=nodes[key].end-nodes[key].start-2;
            int cmp=memcmp(data+nodes[previous].start+1,data+nodes[key].start+1,a<b?a:b);
            if(cmp>0 || (cmp==0 && a>=b))return false;
          }
          previous=key;if(at==size||data[at++]!=':')return false;
        }
        if(!parse(depth+1))return false;++nodes[n].count;
        if(at==size)return false;if(data[at]!=',')break;++at;
      }
      if(at==size||data[at++]!=(object?'}':']'))return false;
    } else if(c=='"') { nodes[n].kind=Kind::string;if(!string(nodes[n].count))return false; }
    else if(c=='t'||c=='f') {
      nodes[n].kind=Kind::boolean;size_t length=c=='t'?4:5;
      if(size-at<length||memcmp(data+at,c=='t'?"true":"false",length))return false;at+=length;
    } else if(!numeric(nodes[n].start))return false;
    nodes[n].end=uint16_t(at);nodes[n].next=used;return true;
  }
  bool pattern(uint16_t n, uint8_t id) const {
    const uint8_t *s=data+nodes[n].start+1;size_t len=nodes[n].end-nodes[n].start-2;
    if(!id)return true;
    auto alpha=[](unsigned c){return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9');};
    auto hex=[](unsigned c){return (c>='a'&&c<='f')||(c>='0'&&c<='9');};
    if(id==1){if(!len||len>64||!alpha(s[0]))return false;for(size_t i=1;i<len;++i)if(!alpha(s[i])&&s[i]!='_'&&s[i]!='.'&&s[i]!='-')return false;}
    if(id==2){if(len<12||len>16)return false;for(size_t i=0;i<len;++i)if(!hex(s[i]))return false;}
    if(id==3) {
      for(size_t i=0;i<len;) {
        unsigned c=s[i++];
        if(c=='\\') {
          c=s[i++];
          if(c=='u') {
            auto hex=[](unsigned x){return x<='9'?x-'0':x-'a'+10;};
            c=0;for(int k=0;k<4;++k)c=(c<<4)|hex(s[i++]);
          } else if(c=='b')c=8;else if(c=='f')c=12;else if(c=='n')c=10;else if(c=='r')c=13;else if(c=='t')c=9;
        } else if(c>=128) {
          unsigned remaining=c<0xe0?1:c<0xf0?2:3;c&=remaining==1?31:remaining==2?15:7;
          while(remaining--)c=(c<<6)|(s[i++]&63);
        }
        const bool whitespace=(c>=9&&c<=13)||(c>=28&&c<=32)||c==0x85||c==0xa0||c==0x1680||
          (c>=0x2000&&c<=0x200a)||c==0x2028||c==0x2029||c==0x202f||c==0x205f||c==0x3000;
        if(!whitespace)return true;
      }
      return false;
    }
    if(id==4){for(size_t i=0;i<len;++i)if((s[i]<'0'||s[i]>'9')&&s[i]!='.')return false;}
    if(id==5){if(len!=17)return false;for(size_t i=0;i<len;++i)if(i%3==2?s[i]!=':':!hex(s[i]))return false;}
    return true;
  }
  bool schema(uint16_t n, uint16_t rule) const {
    const Rule &r=rules[rule]; const Node &v=nodes[n];
    if(r.kind==Kind::enumerated){for(size_t i=0;i<r.count;++i)if(literal(n,alternatives[r.first+i]))return true;return false;}
    if(r.kind==Kind::integer || r.kind==Kind::number) {
      double x=number(n);return isfinite(x) && (r.kind!=Kind::integer || floor(x)==x) && x>=r.minimum && (r.exclusive?x<r.maximum:x<=r.maximum);
    }
    if(v.kind!=r.kind)return false;
    if(r.kind==Kind::object) {
      size_t count=0;
      for(size_t i=0;i<r.count;++i) {
        const Field &field=fields[r.first+i];uint16_t child=get(n,field.name);
        if(child==missing){if(field.required)return false;continue;}
        ++count;if(!schema(child,field.rule))return false;
      }
      return count==v.count;
    }
    if(r.kind==Kind::array) {
      if(v.count<r.low||v.count>r.high)return false;
      for(uint16_t i=n+1;i<v.next;i=nodes[i].next)if(!schema(i,r.item))return false;
    }
    if(r.kind==Kind::string && (v.count<r.low||v.count>r.high||!pattern(n,r.pattern)))return false;
    return true;
  }
};
static_assert(sizeof(Json) <= kValidationBudget, "validation workspace budget");
static Json workspace;
} // namespace
bool DocumentValidation::digest(const uint8_t *data, size_t size, protocol::Hash &out) {
  return mbedtls_sha256_ret(data,size,out.bytes,0)==0;
}
uint8_t DocumentValidation::validate(uint64_t robot, const uint8_t *data, size_t size, Values &out) {
  using namespace protocol::config_wire;
  if(!data || !size || size>kDocumentBytes)return invalid;
  Json &j=workspace;j.used=0;j.at=0;j.data=data;j.size=size;
  if(!j.parse()||j.at!=size||!j.schema(0,root_rule))return invalid;
  uint16_t identity=j.get(0,"identity"); char key[17]={};snprintf(key,sizeof(key),"%012llx",(unsigned long long)robot);
  if(!robot||!j.str(j.get(identity,"robot_key"),key))return unauthorized;
  uint16_t compiled=j.get(0,"compiled");
  const char *fields[]={"variant","manifest_revision","pin_map_revision","flash_layout_revision","imu_driver","camera_driver"};
  const char *values[]={build_.variant,build_.manifest,build_.pin_map,build_.flash_layout,build_.imu,build_.camera};
  for(size_t i=0;i<6;++i)if(!j.str(j.get(compiled,fields[i]),values[i]))return unsupported;
  if(j.val(compiled,"flash_bytes")!=build_.flash_bytes || j.val(compiled,"psram_bytes")!=build_.psram_bytes ||
     j.val(compiled,"internal_budget_bytes")!=build_.internal_bytes || j.val(compiled,"psram_budget_bytes")!=build_.psram_budget)return unsupported;
  Values candidate={};
  uint16_t calibration=j.get(0,"calibration"),policy=j.get(0,"policy");
  const bool cam=!strcmp(build_.camera,"ov3660"), imu=strcmp(build_.imu,"none");
  const size_t tof_count=!strncmp(build_.variant,"rrv2_cam",8)?2:3;
  uint16_t slots=j.get(compiled,"sensors"), sensors=j.get(calibration,"sensors");
  if(j.nodes[slots].count!=tof_count+cam+imu || j.nodes[sensors].count!=j.nodes[slots].count)return invalid;
  const char *ids[]={"A","B","C","IMU","CAM"};
  auto evidence=[&](uint16_t n){return j.str(j.get(j.get(n,"evidence"),"status"),"validated");};
  if(!j.str(j.get(j.get(0,"hardware_evidence"),"status"),"validated") || !evidence(calibration))return invalid;
  for(size_t i=0;i<5;++i) {
    bool expected=i<tof_count || (i==3&&imu) || (i==4&&cam);
    const char *kind=i<3?"tof":i==3?"imu":"camera";
    unsigned found_slots=0,found_sensors=0;
    for(size_t k=0;k<j.nodes[slots].count;++k) {
      uint16_t slot=j.index(slots,k);
      if(j.str(j.get(slot,"id"),ids[i]) && j.str(j.get(slot,"kind"),kind))++found_slots;
    }
    for(size_t k=0;k<j.nodes[sensors].count;++k) {
      uint16_t sensor=j.index(sensors,k);
      if(!j.str(j.get(sensor,"id"),ids[i]) || !j.str(j.get(sensor,"kind"),kind))continue;
      ++found_sensors;if(!evidence(sensor))return invalid;
      uint16_t transform=j.get(sensor,"base_from_sensor"), q=j.get(transform,"rotation_xyzw");
      double norm=0;for(size_t c=0;c<4;++c){double x=j.number(j.index(q,c));norm+=x*x;}
      if(fabs(norm-1)>1e-6)return invalid;
      uint16_t tof=j.get(sensor,"tof");
      if((tof!=missing)!=(i<3))return invalid;
      if(i<3 && (j.val(tof,"rows")!=j.val(tof,"columns") || j.val(tof,"min_range_m")>=j.val(tof,"max_range_m") ||
                 j.val(tof,"exclude_bottom_rows")>=j.val(tof,"rows")))return invalid;
    }
    if(found_slots!=unsigned(expected) || found_sensors!=unsigned(expected))return invalid;
  }
  uint16_t roles=j.get(calibration,"sensor_roles");
  for(uint16_t key=roles+1;key<j.nodes[roles].next;key=j.nodes[key+1].next) {
    bool found=false;for(size_t i=0;i<tof_count;++i)found=found||j.str(key+1,ids[i]);if(!found)return invalid;
  }
  uint16_t drive=j.get(calibration,"drive"), network=j.get(policy,"network"), motion=j.get(policy,"motion"),
    streams=j.get(policy,"streams"), camera=j.get(policy,"camera"), memory=j.get(policy,"memory"),
    controller=j.get(policy,"controller"), radio=j.get(policy,"radio");
  for(auto n : {motion,camera,memory,radio})if(!evidence(n))return invalid;
  if(j.val(network,"heartbeat_ms")>=j.val(network,"transport_idle_ms") ||
     j.val(network,"reconnect_min_ms")>j.val(network,"reconnect_max_ms") ||
     j.val(network,"reserved_control_bytes")>=j.val(network,"outgoing_queue_bytes") ||
     j.val(motion,"renewal_ms")>=j.val(motion,"remote_lease_ms") ||
     j.val(motion,"local_watchdog_ms")>j.val(motion,"remote_lease_ms") ||
     j.val(motion,"min_pwm")>j.val(motion,"max_pwm") ||
     j.val(motion,"remote_lease_ms")>350 ||
     j.val(motion,"remote_lease_ms")>=j.val(network,"transport_idle_ms") ||
     j.val(controller,"min_speed_mps")>j.val(controller,"cruise_speed_mps") ||
     j.val(controller,"cruise_speed_mps")>j.val(motion,"max_speed_mps") ||
     j.val(camera,"delivery_hz")>j.val(camera,"capture_hz") ||
     j.val(memory,"internal_bytes")>build_.internal_bytes || j.val(memory,"psram_bytes")>build_.psram_budget ||
     build_.psram_budget>build_.psram_bytes ||
     j.val(network,"outgoing_queue_bytes")+j.val(memory,"local_grid_bytes")+j.val(memory,"observation_buffer_bytes")+
       j.val(memory,"camera_copy_bytes")>j.val(memory,"internal_bytes")+j.val(memory,"psram_bytes") ||
     (!imu&&j.val(streams,"imu_hz")!=0))return invalid;
  bool enabled=j.literal(j.get(camera,"enabled"),"true");
  const char *workloads[]={"capture_hz","delivery_hz","max_jpeg_bytes","frame_buffers","max_clients"};
  for(const char *key:workloads)if(enabled?j.val(camera,key)<=0:j.val(camera,key)!=0)return invalid;
  if(enabled?(!cam || j.val(camera,"thermal_limit_c")<=0 || j.val(memory,"camera_copy_bytes")<
      j.val(camera,"max_jpeg_bytes")*(j.val(camera,"frame_buffers")+1)):j.val(memory,"camera_copy_bytes")!=0)return invalid;
  uint16_t ip=j.get(radio,"static_ipv4");
  if((ip!=missing)!=j.str(j.get(radio,"address_mode"),"static"))return invalid;
  if(ip!=missing) {
    auto address=[&](const char *key,uint32_t &value) {
      uint16_t n=j.get(ip,key);const uint8_t *p=data+j.nodes[n].start+1,*end=data+j.nodes[n].end-1;value=0;
      for(int i=0;i<4;++i){unsigned octet=0,digits=0;const uint8_t *start=p;
        while(p<end&&*p>='0'&&*p<='9'){octet=octet*10+*p++-'0';++digits;}
        if(!digits||digits>3||octet>255||(digits>1&&*start=='0'))return false;value=(value<<8)|octet;
        if(i<3&&(p==end||*p++!='.'))return false;
      }return p==end;
    };
    uint32_t a,g,m;if(!address("address",a)||!address("gateway",g)||!address("netmask",m))return invalid;
    uint32_t inv=~m;if((inv&(inv+1)) || (a&m)!=(g&m) || !(a&inv) || (a&inv)==inv || !(g&inv) || (g&inv)==inv)return invalid;
    for(unsigned i=0;i<4;++i) {
      const unsigned shift=24-8*i;
      candidate.radio.address.octets[i]=uint8_t(a>>shift);
      candidate.radio.gateway.octets[i]=uint8_t(g>>shift);
      candidate.radio.netmask.octets[i]=uint8_t(m>>shift);
    }
  }
  // Side swapping needs a future arbiter/encoder adapter; reject explicitly.
  if(j.literal(j.get(drive,"swap_sides"),"true"))return unsupported;
  for(size_t side=0;side<2;++side) {
    uint16_t wheel=j.get(drive,side?"right":"left");
    candidate.motor_sign[side]=int8_t(j.val(wheel,"motor_sign"));
    candidate.encoder_sign[side]=int8_t(j.val(wheel,"encoder_sign"));
  }
  candidate.kff=float(j.val(controller,"kff"));candidate.kp=float(j.val(controller,"kp"));candidate.ki=float(j.val(controller,"ki"));
  candidate.remote_lease_ms=uint16_t(j.val(motion,"remote_lease_ms"));
  candidate.state_freshness_ms=uint16_t(j.val(motion,"state_freshness_ms"));
  candidate.min_pwm=uint8_t(j.val(motion,"min_pwm"));
  if(candidate.kff>=1 || candidate.kp>=1 || candidate.ki>=10)return unsupported;
  candidate.calibration_revision=uint32_t(j.val(calibration,"revision"));
  candidate.connect_timeout_ms=uint32_t(j.val(j.get(policy,"network"),"connect_timeout_ms"));
  auto &requested=candidate.radio;
  requested.power_save=j.str(j.get(radio,"power_save"),"none")?protocol::RadioPowerSave::none:
    j.str(j.get(radio,"power_save"),"min_modem")?protocol::RadioPowerSave::min_modem:protocol::RadioPowerSave::max_modem;
  requested.bandwidth_mhz=uint8_t(j.val(radio,"bandwidth_mhz"));
  requested.tx_power_dbm=j.val(radio,"tx_power_dbm");
  requested.address_mode=ip==missing?protocol::RadioAddressMode::dhcp:protocol::RadioAddressMode::static_ipv4;
  requested.channel=uint8_t(j.val(radio,"channel"));
  requested.fallback=protocol::RadioFallback::dynamic_scan;
  const uint16_t bssid=j.get(radio,"bssid");
  if(bssid!=missing) {
    requested.bssid.present=true;
    const uint8_t *text=data+j.nodes[bssid].start+1;
    auto hex=[](uint8_t c){return c<='9'?c-'0':c-'a'+10;};
    for(unsigned i=0;i<6;++i)requested.bssid.value.bytes[i]=uint8_t((hex(text[i*3])<<4)|hex(text[i*3+1]));
  }
  out=candidate;return durable_active;
}
protocol::Result DocumentValidation::project(const Snapshot &snapshot,LocalConfig &out) {
  Values checked={};
  const auto result=validate(snapshot.robot_id,snapshot.canonical,snapshot.size,checked);
  if(result!=protocol::config_wire::durable_active)return {result==protocol::config_wire::unsupported?protocol::Code::unsupported:protocol::Code::invalid};
  if(!snapshot.revision.config_epoch||snapshot.revision.calibration_revision!=checked.calibration_revision)return {protocol::Code::invalid};
  protocol::Hash hash={};
  if(!digest(snapshot.canonical,snapshot.size,hash)||!protocol::equal(hash,snapshot.revision.active_hash))return {protocol::Code::invalid};
  const Json &j=workspace;LocalConfig next;
  next.robot_id=snapshot.robot_id;next.revision=snapshot.revision;
  const auto calibration=j.get(0,"calibration"),drive=j.get(calibration,"drive"),policy=j.get(0,"policy");
  for(unsigned i=0;i<2;++i){const auto wheel=j.get(drive,i?"right":"left");
    next.wheels[i].diameter_m=j.val(wheel,"diameter_m");next.wheels[i].counts_per_rev=j.val(wheel,"counts_per_rev");
    next.wheels[i].encoder_sign=int8_t(j.val(wheel,"encoder_sign"));}
  next.track_width_m=j.val(drive,"track_width_m");next.swap_sides=j.literal(j.get(drive,"swap_sides"),"true");
  next.tof_hz=j.val(j.get(policy,"streams"),"tof_hz");
  next.observation_buffer_bytes=uint32_t(j.val(j.get(policy,"memory"),"observation_buffer_bytes"));
  next.local_grid_bytes=uint32_t(j.val(j.get(policy,"memory"),"local_grid_bytes"));
  next.obstacle_freshness_ms=uint16_t(j.val(j.get(policy,"motion"),"obstacle_freshness_ms"));
  const auto sensors=j.get(calibration,"sensors");
  for(unsigned slot=0;slot<3;++slot)for(unsigned i=0;i<j.nodes[sensors].count;++i){
    const auto sensor=j.index(sensors,i);const char name[]={char('A'+slot),0};
    if(!j.str(j.get(sensor,"id"),name)||!j.str(j.get(sensor,"kind"),"tof"))continue;
    auto &t=next.tof[next.tof_count++];t.sensor_id=uint8_t(slot);t.revision=uint32_t(j.val(sensor,"revision"));
    const auto transform=j.get(sensor,"base_from_sensor"),model=j.get(sensor,"tof");
    for(unsigned k=0;k<3;++k)t.translation_m[k]=j.number(j.index(j.get(transform,"translation_m"),k));
    for(unsigned k=0;k<4;++k)t.rotation_xyzw[k]=j.number(j.index(j.get(transform,"rotation_xyzw"),k));
    t.rows=uint8_t(j.val(model,"rows"));t.columns=uint8_t(j.val(model,"columns"));
    t.exclude_bottom_rows=uint8_t(j.val(model,"exclude_bottom_rows"));t.horizontal_is_row=j.str(j.get(model,"horizontal_axis"),"row");
    t.horizontal_sign=int8_t(j.val(model,"horizontal_sign"));t.vertical_sign=int8_t(j.val(model,"vertical_sign"));
    t.horizontal_fov_rad=j.val(model,"horizontal_fov_rad");t.vertical_fov_rad=j.val(model,"vertical_fov_rad");
    t.min_range_m=j.val(model,"min_range_m");t.max_range_m=j.val(model,"max_range_m");
    t.range_scale=j.val(model,"range_scale");t.range_offset_m=j.val(model,"range_offset_m");
  }
  out=next;return {protocol::Code::ok};
}

protocol::Result DocumentValidation::projectNavigation(const Snapshot &snapshot,navigation::Policy &out) {
  Values checked={};
  if(validate(snapshot.robot_id,snapshot.canonical,snapshot.size,checked)!=protocol::config_wire::durable_active)return {protocol::Code::invalid};
  protocol::Hash hash={};
  if(!snapshot.revision.config_epoch || snapshot.revision.calibration_revision!=checked.calibration_revision ||
     !digest(snapshot.canonical,snapshot.size,hash) || !protocol::equal(hash,snapshot.revision.active_hash))return {protocol::Code::invalid};
  const Json &j=workspace;const auto policy=j.get(0,"policy"),nav=j.get(policy,"navigation");
  if(nav==missing || !j.str(j.get(j.get(nav,"evidence"),"status"),"validated"))return {protocol::Code::not_ready};
  navigation::Policy next;next.revision=snapshot.revision;next.digest=hash;
  const auto pos=j.get(nav,"position_error"),yaw=j.get(nav,"yaw_error"),wire=j.get(nav,"wire_error");
  next.position_error_m=j.number(j.index(pos,0));next.position_error_mps=j.number(j.index(pos,1));next.position_error_per_m=j.number(j.index(pos,2));
  next.yaw_error_rad=j.number(j.index(yaw,0));next.yaw_error_radps=j.number(j.index(yaw,1));next.yaw_error_per_m=j.number(j.index(yaw,2));
  next.wire_position_m=j.number(j.index(wire,0));next.wire_yaw_rad=j.number(j.index(wire,1));
  next.braking_mps2=j.val(nav,"braking_mps2");next.response_us=uint64_t(j.val(nav,"response_us"));
  next.max_anchor_us=uint64_t(j.val(nav,"anchor_us"));next.max_deviation_m=j.val(nav,"deviation_m");
  next.endpoint_yaw_rad=j.val(nav,"endpoint_yaw_rad");next.max_travel_m=j.val(nav,"travel_m");
  next.max_local_us=uint64_t(j.val(nav,"local_ms"))*1000;next.isolated_local=j.literal(j.get(nav,"isolated"),"true");
  const auto motion=j.get(policy,"motion"),drive=j.get(j.get(0,"calibration"),"drive");
  next.max_speed_mps=j.val(motion,"max_speed_mps");next.max_yaw_radps=j.val(motion,"max_yaw_rate_radps");
  next.acceleration_mps2=j.val(motion,"max_acceleration_mps2");next.track_m=j.val(drive,"track_width_m");
  next.disconnected_local=j.str(j.get(motion,"disconnected_policy"),"local_safe");
  for(const char *side:{"left","right"}){
    const auto wheel=j.get(drive,side);
    const double step=3.14159265358979323846*j.val(wheel,"diameter_m")/j.val(wheel,"counts_per_rev");
    if(step>next.encoder_quantization_m)next.encoder_quantization_m=step;
  }
  out=next;return {protocol::Code::ok};
}

protocol::Result DocumentValidation::projectSafety(const Snapshot &snapshot,SafetyConfig &out) {
  Values checked={};const auto result=validate(snapshot.robot_id,snapshot.canonical,snapshot.size,checked);
  if(result!=protocol::config_wire::durable_active)return {protocol::Code::invalid};
  protocol::Hash hash={};
  if(!snapshot.revision.config_epoch || snapshot.revision.calibration_revision!=checked.calibration_revision ||
     !digest(snapshot.canonical,snapshot.size,hash) || !protocol::equal(hash,snapshot.revision.active_hash))return {protocol::Code::invalid};
  const Json &j=workspace;SafetyConfig next;next.revision=snapshot.revision;
  const auto policy=j.get(0,"policy"),motion=j.get(policy,"motion"),controller=j.get(policy,"controller");
  next.radius_m=j.val(j.get(j.get(0,"calibration"),"footprint"),"radius_m");
  next.max_speed_mps=j.val(motion,"max_speed_mps");next.max_yaw_radps=j.val(motion,"max_yaw_rate_radps");
  next.acceleration_mps2=j.val(motion,"max_acceleration_mps2");next.margin_m=j.val(motion,"stop_margin_m");
  next.cruise_mps=j.val(controller,"cruise_speed_mps");next.stall_s=j.val(controller,"stall_timeout_s");
  next.watchdog_ms=uint16_t(j.val(motion,"local_watchdog_ms"));next.state_ms=uint16_t(j.val(motion,"state_freshness_ms"));
  next.tof_ms=uint16_t(j.val(motion,"obstacle_freshness_ms"));next.max_pwm=uint8_t(j.val(motion,"max_pwm"));
  next.disconnected_local=j.str(j.get(motion,"disconnected_policy"),"local_safe");
  out=next;return {protocol::Code::ok};
}
} }
