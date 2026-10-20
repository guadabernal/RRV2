"""Detached requested radio settings; fake SDK tests never exercise a real radio."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[3]


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


baseline=load('radio_configuration_baseline','host/tests/control/test_config_activation.py')
sdk=load('radio_network_sdk','host/tests/foundation/test_native_network_binding.py')


HARNESS=r'''
#include "config_support.h"
#include "src/control/service.cpp"
#include <iomanip>
#include <type_traits>
static_assert(std::is_standard_layout<PolicyConfig>::value&&std::is_trivially_copyable<PolicyConfig>::value,"detached policy");
static_assert(std::is_standard_layout<RadioConfig>::value&&std::is_trivially_copyable<RadioConfig>::value,"detached radio");
struct Commands {
 FeatureRequest request{};FeatureReplyBuffer out;
 Commands(){request.kind=RequestKind::config;request.config.meta={{1,99,10},1};}
 int send(ConfigAction action){request.config.action=action;assert(control::dispatchFeature(request,out).ok());return out.count?int(out.events[0].config.result):-1;}
 void stage(const std::string &raw,uint64_t id){auto &r=request.config;r.transaction_id=id;r.schema_version=1;r.total_bytes=raw.size();
  DocumentValidation digest({});assert(digest.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),r.hash));Hash hash=r.hash;
  assert(send(ConfigAction::begin)==-1);r.schema_version=r.total_bytes=0;r.hash={};
  for(size_t at=0;at<raw.size();){size_t n=std::min(size_t(4051),raw.size()-at);r.offset=at;r.data={reinterpret_cast<const uint8_t*>(raw.data()+at),n};assert(send(ConfigAction::chunk)==-1);at+=n;}
  r.offset=0;r.data={};r.hash=hash;
 }
};
void print(const char *tag,const PolicyConfig &p){
 assert(protocol::valid(p)&&p.radio.present);const auto &r=p.radio.value;assert(protocol::valid(r));
 std::cout<<tag<<" "<<p.robot_id<<" "<<p.revision.config_epoch<<" "<<p.revision.calibration_revision<<" ";
 for(auto b:p.revision.active_hash.bytes)std::cout<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(b);
 std::cout<<std::dec<<" "<<unsigned(p.readiness)<<" "<<p.connect_timeout_ms<<" "<<unsigned(r.power_save)<<" "<<unsigned(r.bandwidth_mhz)<<" "<<std::setprecision(17)<<r.tx_power_dbm<<" "<<unsigned(r.address_mode);
 for(auto ip:{r.address,r.gateway,r.netmask})for(auto octet:ip.octets)std::cout<<" "<<unsigned(octet);
 std::cout<<" "<<unsigned(r.channel)<<" "<<r.bssid.present;for(auto b:r.bssid.value.bytes)std::cout<<" "<<unsigned(b);
 std::cout<<" "<<unsigned(r.fallback)<<"\n";
}
PolicyConfig read(){PolicyConfig p{};assert(control::readPolicyConfig(p));return p;}
Revision revision(const std::string &raw,uint32_t epoch){DocumentValidation v(control::configuration::buildFacts());Values values{};Hash hash{};
 assert(v.validate(1,reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),values)==durable_active);
 assert(v.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),hash));return {epoch,values.calibration_revision,hash};}
int main(int argc,char **argv){
 assert(argc==5);std::string mode=argv[1];std::string raw[3];for(int i=0;i<3;++i){std::ifstream f(argv[i+2]);raw[i]=std::string((std::istreambuf_iterator<char>(f)),{});}
 PolicyConfig empty{};assert(empty.robot_id==0&&empty.connect_timeout_ms==0&&!empty.radio.present);
 PolicyConfig legacy={1,{},ConfigReadiness::unconfigured,1000};assert(valid(legacy)&&!legacy.radio.present);
 if(mode=="validate"){
  DocumentValidation validator(control::configuration::buildFacts());Values values{};values.min_pwm=99;
  unsigned char before[sizeof(values)];memcpy(before,&values,sizeof(values));
  const auto result=validator.validate(1,reinterpret_cast<const uint8_t*>(raw[0].data()),raw[0].size(),values);std::cout<<unsigned(result)<<"\n";
  if(result!=durable_active)assert(!memcmp(before,&values,sizeof(values)));
  else print("validated",{1,revision(raw[0],1),ConfigReadiness::active,values.connect_timeout_ms,{true,values.radio}});
  return 0;
 }
 PolicyConfig sentinel={88,{},ConfigReadiness::failed,99};unsigned char before[sizeof(sentinel)];memcpy(before,&sentinel,sizeof(sentinel));
 assert(!control::readPolicyConfig(sentinel)&&!memcmp(before,&sentinel,sizeof(sentinel)));
 control::createMotorMutex();control::beginMotors();
 if(mode=="recovery"||mode=="fallback"||mode=="corrupt"){
  NvsStorage seed;assert(seed.begin());assert(seed.write(0,reinterpret_cast<const uint8_t*>(raw[0].data()),raw[0].size()));
  Selection selected={{true,0,revision(raw[0],1)},{}};
  if(mode=="fallback"){assert(seed.write(1,reinterpret_cast<const uint8_t*>(raw[1].data()),raw[1].size()));selected={{true,1,revision(raw[1],2)},selected.current};}
  assert(seed.select(selected));if(mode=="fallback")flash["document1"][0]^=1;if(mode=="corrupt")flash["selected"][0]^=1;
  control::bindFeatureEmitter(nullptr);
  if(mode=="corrupt"){assert(!control::readPolicyConfig(sentinel)&&!memcmp(before,&sentinel,sizeof(sentinel)));return 0;}
  print(mode.c_str(),read());return 0;
 }
 control::bindFeatureEmitter(nullptr);assert(!control::readPolicyConfig(sentinel)&&!memcmp(before,&sentinel,sizeof(sentinel)));
 Commands c;c.stage(raw[0],1);assert(c.send(ConfigAction::commit)==durable_active);const auto detached=read();print("active0",detached);
 c.stage(raw[1],2);print("staged",read());c.request.config.hash={};assert(c.send(ConfigAction::abort)==aborted);
 c.stage(raw[2],3);assert(c.send(ConfigAction::commit)==invalid);print("rejected",read());
 c.stage(raw[1],4);assert(c.send(ConfigAction::commit)==durable_active);print("active1",read());print("retained",detached);
}
'''


def document():
    value=baseline.document('plus-bno085')
    value['identity']['name']='r'  # Keep rich static+hints document within the unchanged 4608-byte admission cap.
    def word_hash(words):
        result=2166136261
        for word in words:
            for byte in word.to_bytes(4,'little'):result=((result^byte)*16777619)&0xffffffff
        return result
    pins=[5,6,3,4,1,43,2,44,8,7,41,42,3,9,10,13,12,11,38,39,40]
    layout=[0x9000,0x5000,0xe000,0x2000,0x10000,0x640000,0x650000,0x640000,0xc90000,0x360000,0xff0000,0x10000]
    value['compiled'].update(manifest_revision='rrv2-control-v1',pin_map_revision=f'pins-v1-{word_hash(pins):08x}',flash_layout_revision=f'layout-v1-{word_hash(layout):08x}')
    return value


@pytest.fixture(scope='module')
def radio_binary(tmp_path_factory):
    build=baseline.sdk_binary.__wrapped__(tmp_path_factory).parent
    (build/'config_support.h').write_text((ROOT/'host/tests/control/config_harness.cpp').read_text().split('int main(int argc, char **argv)')[0])
    source=build/'radio.cpp';source.write_text(HARNESS)
    binary=build/'radio'
    args=[shutil.which('clang++') or 'g++','-std=c++11','-Wall','-Wextra','-Werror','-Wmissing-field-initializers',
          '-Wno-deprecated-declarations','-fsanitize=address,undefined','-fno-omit-frame-pointer','-DRRV2_CONFIG_SDK_TEST',
          '-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT),str(source),str(build/'network_stub.cpp'),
          *(str(ROOT/'src/control'/p) for p in ['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','arbiter.cpp', 'build_facts.cpp'])]
    if baseline.sys.platform!='darwin':args.append('-lcrypto')
    result=subprocess.run([*args,'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return binary


def invoke(binary,tmp_path,mode,*values):
    paths=[]
    for i in range(3):
        path=tmp_path/f'candidate{i}.json';value=values[min(i,len(values)-1)]
        path.write_bytes(value if isinstance(value,bytes) else baseline.canonical_bytes(value));paths.append(str(path))
    result=subprocess.run([str(binary),mode,*paths],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stdout+result.stderr
    return [line.split() for line in result.stdout.splitlines()]


def expected(value,epoch):
    radio=value['policy']['radio'];static=radio.get('static_ipv4',{})
    ip=[int(v) for name in ('address','gateway','netmask') for v in static.get(name,'0.0.0.0').split('.')]
    bssid=[int(v,16) for v in radio.get('bssid','00:00:00:00:00:00').split(':')]
    return [str(1),str(epoch),str(value['calibration']['revision']),hashlib.sha256(baseline.canonical_bytes(value)).hexdigest(),str(3),
            str(value['policy']['network']['connect_timeout_ms']),str(['none','min_modem','max_modem'].index(radio['power_save'])),str(20),
            float(radio['tx_power_dbm']),str(int(radio['address_mode']=='static')), *map(str,ip),str(radio['channel']),str(int('bssid' in radio)),*map(str,bssid),'0']


def assert_projection(row,value,epoch):
    actual=row[1:];actual[8]=float(actual[8]);assert actual==expected(value,epoch)


@pytest.mark.parametrize('ps,power,static,hints',[('none',0,False,False),('min_modem',20,False,True),('max_modem',19.75,True,True),('max_modem',0.10000000000000003,True,False)])
def test_canonical_radio_field_parity(radio_binary,tmp_path,ps,power,static,hints):
    value=document();radio=value['policy']['radio'];radio.update(power_save=ps,tx_power_dbm=power,address_mode='static' if static else 'dhcp',channel=14 if hints else 0)
    if static:radio['static_ipv4']={'address':'192.0.2.10','gateway':'192.0.2.1','netmask':'255.255.255.0'}
    if hints:radio['bssid']='02:ab:cd:ef:12:34'
    rows=invoke(radio_binary,tmp_path,'validate',value);assert rows[0]==['0'];assert_projection(rows[1],value,1)


@pytest.mark.parametrize('change',[
    lambda r:r.update(power_save='other'),lambda r:r.update(bandwidth_mhz=40),lambda r:r.update(tx_power_dbm=-1),
    lambda r:r.update(tx_power_dbm=20.25),lambda r:r.update(channel=15),lambda r:r.update(bssid='aa:bb:cc:dd:ee:GG'),
    lambda r:r.update(address_mode='static'),lambda r:r.update(fallback='none'),
    lambda r:r.update(static_ipv4={'address':'192.0.2.0','gateway':'192.0.2.1','netmask':'255.255.255.0'}),
    lambda r:r.pop('power_save'),lambda r:r.update(evidence={'status':'unvalidated','reference':'synthetic'}),
])
def test_rejected_canonical_radio_does_not_publish_values(radio_binary,tmp_path,change):
    value=document();change(value['policy']['radio']);assert invoke(radio_binary,tmp_path,'validate',value)[0]!=['0']


@pytest.mark.parametrize('mode',['commit','recovery','fallback','corrupt'])
def test_actual_active_staging_rejection_recovery(radio_binary,tmp_path,mode):
    first=document();second=document();second['policy']['radio'].update(power_save='max_modem',tx_power_dbm=19.75,channel=7,bssid='02:01:02:03:04:05',address_mode='static',static_ipv4={'address':'192.0.2.10','gateway':'192.0.2.1','netmask':'255.255.255.0'})
    if mode=='recovery':first=second
    if mode=='fallback':first,second=second,first
    rejected=json.loads(json.dumps(second));rejected['policy']['radio']['channel']=15
    rows=invoke(radio_binary,tmp_path,mode,first,second,rejected)
    if mode=='corrupt':assert rows==[]
    elif mode!='commit':assert len(rows)==1;assert_projection(rows[0],first,1)
    else:
        assert [r[0] for r in rows]==['active0','staged','rejected','active1','retained']
        for index,row in enumerate(rows):assert_projection(row,second if index==3 else first,2 if index==3 else 1)


@pytest.mark.parametrize('change',[
    'r.power_save=RadioPowerSave(3);','r.bandwidth_mhz=40;','r.tx_power_dbm=NAN;',
    'r.tx_power_dbm=INFINITY;','r.tx_power_dbm=-0.1;','r.tx_power_dbm=20.1;',
    'r.address_mode=RadioAddressMode(2);','r.channel=15;','r.fallback=RadioFallback(1);',
    'r.bssid.value.bytes[5]=1;', 'r.address.octets[0]=1;','r.gateway.octets[0]=1;', 'r.netmask.octets[0]=1;',
    'r.address_mode=RadioAddressMode::static_ipv4;',
    'r.address_mode=RadioAddressMode::static_ipv4;r.address={{192,0,2,0}};r.gateway={{192,0,2,1}};r.netmask={{255,255,255,0}};',
    'r.address_mode=RadioAddressMode::static_ipv4;r.address={{192,0,2,255}};r.gateway={{192,0,2,1}};r.netmask={{255,255,255,0}};',
    'r.address_mode=RadioAddressMode::static_ipv4;r.address={{192,0,2,3}};r.gateway={{192,0,3,1}};r.netmask={{255,255,255,0}};',
    'r.address_mode=RadioAddressMode::static_ipv4;r.address={{192,0,2,3}};r.gateway={{192,0,2,1}};r.netmask={{255,0,255,0}};',
])
def test_public_radio_rejection_and_old_brace_compatibility(tmp_path,change):
    source=r'''
#include "protocol/features.h"
#include <cassert>
#include <type_traits>
using namespace protocol;
int main(){
 PolicyConfig zero={};assert(!zero.radio.present&&zero.robot_id==0&&zero.connect_timeout_ms==0);
 PolicyConfig old={1,{},ConfigReadiness::unconfigured,5000};assert(valid(old)&&!old.radio.present);
 RadioConfig r={};r.bandwidth_mhz=20;r.tx_power_dbm=19.75;assert(valid(r));
 r.power_save=RadioPowerSave::max_modem;r.channel=14;r.bssid={true,{{0,1,2,3,4,5}}};assert(valid(r));
 r.bssid={};assert(valid(r));
 MUTATE
 assert(!valid(r));old.radio={true,r};assert(!valid(old));old.radio.present=false;assert(valid(old));
}
'''.replace('MUTATE',change)
    cpp=tmp_path/'types.cpp';cpp.write_text(source);binary=tmp_path/'types'
    result=subprocess.run([shutil.which('clang++') or 'g++','-std=c++11','-Wall','-Wextra','-Werror','-Wmissing-field-initializers',
        '-I',str(ROOT/'include'),str(cpp),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,timeout=5)


def test_exact_sdk_signatures_delegation_copy_and_failures(tmp_path):
    # Match the existing control caller's NVS-before-network header order too.
    # Shared old begin text stays intact so owner-local instrumentation replaces it.
    old='void begin(const char*,const char*) {}'
    assert old in sdk.WIFI
    (tmp_path/'WiFi.h').write_text('extern unsigned legacyBegins;\n'+sdk.WIFI.replace(old,'void begin(const char*,const char*) {++legacyBegins;}'))
    (tmp_path/'esp_wifi.h').write_text(sdk.ESP_WIFI)
    (tmp_path/'nvs.h').write_text('#include <cassert>\n'+baseline.SDK_NVS)
    cpp=tmp_path/'sdk.cpp';cpp.write_text(r'''
#include "nvs.h"
#include "esp_wifi.h"
#include <cassert>
#include <type_traits>
static_assert(std::is_same<decltype(&esp_wifi_set_ps),esp_err_t(*)(wifi_ps_type_t)>::value,"set ps");
static_assert(std::is_same<decltype(&esp_wifi_get_ps),esp_err_t(*)(wifi_ps_type_t*)>::value,"get ps");
static_assert(std::is_same<decltype(&esp_wifi_set_bandwidth),esp_err_t(*)(wifi_interface_t,wifi_bandwidth_t)>::value,"set bw");
static_assert(std::is_same<decltype(&esp_wifi_get_bandwidth),esp_err_t(*)(wifi_interface_t,wifi_bandwidth_t*)>::value,"get bw");
static_assert(std::is_same<decltype(&esp_wifi_set_max_tx_power),esp_err_t(*)(int8_t)>::value,"set tx");
static_assert(std::is_same<decltype(&esp_wifi_get_max_tx_power),esp_err_t(*)(int8_t*)>::value,"get tx");
using Begin=wl_status_t(Wifi::*)(const char*,const char*,int32_t,const uint8_t*,bool);
using Configure=bool(Wifi::*)(IPAddress,IPAddress,IPAddress,IPAddress,IPAddress);
Begin beginFive=static_cast<Begin>(&Wifi::begin);Configure configure=&Wifi::config;
unsigned legacyBegins=0;Wifi WiFi;
int main(){
 assert(WIFI_PS_NONE==0&&WIFI_PS_MIN_MODEM==1&&WIFI_PS_MAX_MODEM==2&&WIFI_IF_STA==0&&WIFI_BW_HT20==1);
 WiFi.begin("synthetic","non-operational");assert(legacyBegins==1);
 uint8_t bssid[]={2,1,2,3,4,5};assert((WiFi.*beginFive)("synthetic","non-operational",7,bssid,true)==WL_CONNECTED);
 assert(legacyBegins==2&&WiFi.beginChannel==7&&WiFi.beginConnect&&WiFi.beginHasBssid);
 bssid[0]=9;assert(WiFi.beginBssid[0]==2);WiFi.beginResult=WL_CONNECT_FAILED;
 assert(WiFi.begin("synthetic","non-operational",0,nullptr,false)==WL_CONNECT_FAILED&&legacyBegins==3&&!WiFi.beginHasBssid&&!WiFi.beginConnect);
 for(auto v:WiFi.beginBssid)assert(!v);
 IPAddress ip(192,0,2,10),gateway(192,0,2,1),mask(255,255,255,0);
 assert(WiFi.config(ip,gateway,mask));assert(WiFi.configuredAddress[3]==10&&WiFi.configuredGateway[3]==1&&WiFi.configuredNetmask[2]==255);
 ip.octets[3]=99;assert(WiFi.configuredAddress[3]==10);WiFi.configResult=false;
 assert(!(WiFi.*configure)(ip,gateway,mask,IPAddress(),IPAddress())&&WiFi.configuredAddress[3]==10);
 auto &s=fakeWifi::radio();wifi_ps_type_t ps=WIFI_PS_NONE;wifi_bandwidth_t bw=WIFI_BW_HT40;int8_t tx=0;
 assert(esp_wifi_set_ps(WIFI_PS_MAX_MODEM)==ESP_OK&&esp_wifi_get_ps(&ps)==ESP_OK&&ps==WIFI_PS_MAX_MODEM);
 assert(esp_wifi_set_bandwidth(WIFI_IF_STA,WIFI_BW_HT20)==ESP_OK&&esp_wifi_get_bandwidth(WIFI_IF_STA,&bw)==ESP_OK&&bw==WIFI_BW_HT20);
 assert(esp_wifi_set_max_tx_power(79)==ESP_OK&&esp_wifi_get_max_tx_power(&tx)==ESP_OK&&tx==79);
 s.setPsResult=ESP_ERR_WIFI_NOT_INIT;s.setBandwidthResult=ESP_ERR_WIFI_NOT_STARTED;s.setTxResult=ESP_FAIL;
 assert(esp_wifi_set_ps(WIFI_PS_NONE)==ESP_ERR_WIFI_NOT_INIT&&s.ps==WIFI_PS_MAX_MODEM);
 assert(esp_wifi_set_bandwidth(WIFI_IF_STA,WIFI_BW_HT40)==ESP_ERR_WIFI_NOT_STARTED&&s.bandwidth==WIFI_BW_HT20);
 assert(esp_wifi_set_max_tx_power(0)==ESP_FAIL&&s.txPower==79);
 s.getPsResult=s.getBandwidthResult=s.getTxResult=ESP_FAIL;ps=WIFI_PS_MIN_MODEM;bw=WIFI_BW_HT40;tx=-9;
 assert(esp_wifi_get_ps(&ps)==ESP_FAIL&&ps==WIFI_PS_MIN_MODEM);
 assert(esp_wifi_get_bandwidth(WIFI_IF_STA,&bw)==ESP_FAIL&&bw==WIFI_BW_HT40);
 assert(esp_wifi_get_max_tx_power(&tx)==ESP_FAIL&&tx==-9);
 s.getPsResult=s.getBandwidthResult=s.getTxResult=ESP_OK;s.ps=WIFI_PS_NONE;s.bandwidth=WIFI_BW_HT40;s.txPower=44;
 assert(esp_wifi_get_ps(&ps)==ESP_OK&&ps==WIFI_PS_NONE);assert(esp_wifi_get_bandwidth(WIFI_IF_STA,&bw)==ESP_OK&&bw==WIFI_BW_HT40);
 assert(esp_wifi_get_max_tx_power(&tx)==ESP_OK&&tx==44);
 assert(esp_wifi_get_ps(nullptr)==ESP_ERR_INVALID_ARG&&esp_wifi_get_bandwidth(WIFI_IF_AP,&bw)==ESP_ERR_INVALID_ARG&&esp_wifi_get_max_tx_power(nullptr)==ESP_ERR_INVALID_ARG);
}
''')
    binary=tmp_path/'sdk'
    result=subprocess.run([shutil.which('clang++') or 'g++','-std=c++11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
        '-I',str(tmp_path),str(cpp),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,timeout=5)


@pytest.mark.parametrize('address,gateway,netmask',[
    ('192.0.2.0','192.0.2.1','255.255.255.0'),('192.0.2.255','192.0.2.1','255.255.255.0'),
    ('192.0.2.10','192.0.3.1','255.255.255.0'),('192.0.2.10','192.0.2.1','255.0.255.0'),
    ('192.0.2.010','192.0.2.1','255.255.255.0'),('256.0.2.10','192.0.2.1','255.255.255.0'),
])
def test_actual_canonical_static_subnet_rejection(radio_binary,tmp_path,address,gateway,netmask):
    value=document();value['policy']['radio'].update(address_mode='static',static_ipv4={'address':address,'gateway':gateway,'netmask':netmask})
    assert invoke(radio_binary,tmp_path,'validate',value)[0]==['1']


@pytest.mark.parametrize('number',[b'NaN',b'Infinity',b'1e999',b'10.0'])
def test_actual_radio_nonfinite_and_noncanonical_rejection(radio_binary,tmp_path,number):
    raw=baseline.canonical_bytes(document());needle=b'"tx_power_dbm":10';assert needle in raw
    assert invoke(radio_binary,tmp_path,'validate',raw.replace(needle,b'"tx_power_dbm":'+number))[0]==['1']


def test_missing_canonical_radio_is_not_fabricated(radio_binary,tmp_path):
    value=document();value['policy'].pop('radio')
    assert invoke(radio_binary,tmp_path,'validate',value)[0]==['1']
