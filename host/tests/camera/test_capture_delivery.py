"""Actual firmware delivery and embedded browser client; deterministic SDK/network faults."""
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASE = runpy.run_path(str(Path(__file__).with_name("test_lifecycle.py")))
HARNESS = r'''
#include "Arduino.h"
#include "esp_http_server.h"
#include "camera/camera_stream.h"
#include <iostream>
uint32_t nowMs=1000, freeHeap=200000;
uint64_t nowUsFake=1000000;
int mutexCreates=0,inits=0,deinits=0,frameGets=0,returns=0;
int starts80=0,starts81=0,errors=0,chunks=0,expectedBuffers=0,expectedGrab=CAMERA_GRAB_LATEST;
int staleGets=0,failChunk=0;
bool mutexOk=true,locked=false,psram=false,cameraOk=true,frameOk=true;
bool driverAllocated=false,frameBorrowed=false,server80Ok=true,server81Ok=true,sendOk=true;
void (*initHook)()=nullptr; void (*sendHook)()=nullptr; void (*getHook)()=nullptr;
Esp ESP;
std::map<std::string,Handler> routes;
std::map<std::string,const char*> borrowedHeaders;
std::map<std::string,std::string> headers;
std::string response,status,type;
uint8_t jpeg[camera::MAX_JPEG_PSRAM+8]={255,216,255,217};
camera_fb_t fakeFrame{jpeg,4,640,480,PIXFORMAT_JPEG,{1,0}};
#include "src/camera/camera_stream.cpp"
using protocol::Code;
void advance(uint64_t n){nowUsFake+=n; nowMs=uint32_t(nowUsFake/1000);}
void stamp(){fakeFrame.timestamp={long(nowUsFake/1000000),int(nowUsFake%1000000)};}
void fresh(){if(staleGets) --staleGets; else stamp();}
int request(const char *path="/capture:0"){
 borrowedHeaders.clear(); headers.clear(); status="200 OK"; type.clear(); response.clear();
 httpd_req_t r; return routes.at(path)(&r);
}
camera::DeliveryStats stats(){camera::DeliveryStats s{}; assert(camera::deliverySnapshot(s).ok()); return s;}
void next(){advance(uint64_t(stats().interval_ms)*1000);}
void slow(){advance(450000);}
void late(){advance(2100000);}
void pauseSend(){assert(!locked&&frameBorrowed); assert(camera::requestOff().accepted); camera::service(); assert(frameBorrowed&&driverAllocated);}
void activeSend(){
#if CAMERA_OV
 camera::DeliveryAttempt attempt{}; assert(camera::beginDelivery(attempt).code==Code::busy);
#endif
 assert(camera::configureDelivery({1,1000,true,true}).code==Code::busy); assert(stats().active); camera::service();}
int main(int argc,char **argv){
 assert(argc==3); std::string s=argv[1]; psram=std::string(argv[2])=="1";
 if(!CAMERA_OV){camera::DeliveryStats out{}; out.completed=77;
 assert(camera::configureDelivery({2,2000,false,false}).code==Code::unsupported);
 assert(camera::deliverySnapshot(out).code==Code::unsupported&&out.completed==77); return 0;}
 assert(camera::boot()); getHook=fresh;
 if(s=="page"){request("/:0"); std::cout<<response; return 0;}
 if(s=="config"){
  for(auto c:{camera::DeliveryConfig{0,2000,false,false},{3,2000,false,false},{2,499,false,false},{2,5001,false,false},{2,2000,false,true}})
   assert(camera::configureDelivery(c).code==Code::invalid);
  assert(camera::configureDelivery({1,500,false,false}).ok()); assert(stats().interval_ms==1000);
  assert(request()==ESP_OK); assert(camera::configureDelivery({2,500,false,false}).code==Code::busy);
  advance(999000); assert(request()==ESP_FAIL&&status=="429 Too Many Requests");
  advance(1000); assert(request()==ESP_OK); assert(stats().completed==2);
 }else if(s=="rate"){
  assert(request()==ESP_OK); assert(headers.size()==8&&headers.at("X-Camera-Frame-Id")=="1");
  assert(headers.at("X-Camera-Generation")=="2"&&headers.at("X-Camera-Timeout-Ms")=="2000");
  assert(std::stoull(headers.at("X-Camera-Acquired-Us"))==nowUsFake);
  assert(std::stoull(headers.at("X-Camera-Deadline-Us"))==nowUsFake+2000000);
  assert(response==std::string("\xff\xd8\xff\xd9",4));
  advance(499000); assert(request()==ESP_FAIL&&status=="429 Too Many Requests"); assert(frameGets==1);
  advance(1000); assert(request()==ESP_OK&&headers.at("X-Camera-Frame-Id")=="2");
  assert(stats().completed==2&&stats().rate_limited==1&&returns==2);
 }else if(s=="pressure"||s=="fixed-rate"){
  if(s=="fixed-rate") assert(camera::configureDelivery({1,2000,false,false}).ok());
  sendHook=slow;
  for(int i=0;i<3;++i){assert(request()==ESP_OK); next();}
  assert(stats().interval_ms==1000); sendHook=nullptr;
  for(int i=0;i<5;++i){assert(request()==ESP_OK); next();}
  assert(stats().interval_ms==(s=="fixed-rate"?1000u:500u)&&stats().completed==8);
 }else if(s=="partial"||s=="late-failure"||s=="late-success"){
  sendOk=s=="late-success"; if(s!="partial")sendHook=late;
  assert(request()==(sendOk?ESP_OK:ESP_FAIL)); assert(returns==1&&!frameBorrowed);
  assert(response.size()==(sendOk?4u:2u));
  assert(camera::framesServed()==(sendOk?1u:0u)); assert(stats().completed==(sendOk?1u:0u));
  assert(stats().failed==(sendOk?0u:1u)&&stats().late_requests==(s=="partial"?0u:1u));
  sendHook=nullptr; sendOk=true; next(); assert(request()==ESP_OK);
  assert(headers.at("X-Camera-Frame-Id")=="2"&&returns==2);
 }else if(s=="stale-next"||s=="stale-bound"||s=="aged"){
  assert(request()==ESP_OK); next();
  staleGets=s=="stale-next"?1:2;
  if(s=="aged"){getHook=nullptr; fakeFrame.timestamp={0,0};}
  assert(request()==(s=="stale-next"?ESP_OK:ESP_FAIL));
  assert(frameGets==3&&returns==3&&stats().stale_dropped==(s=="stale-next"?1u:2u));
  staleGets=0; getHook=fresh; next(); assert(request()==ESP_OK&&returns==4);
 }else if(s=="invalid"||s=="oversize"){
  if(s=="invalid")jpeg[3]=0; else fakeFrame.len=(psram?camera::MAX_JPEG_PSRAM:camera::MAX_JPEG_DRAM)+1;
  assert(request()==ESP_FAIL&&returns==1&&frameGets==1&&response.empty());
  jpeg[3]=217; fakeFrame.len=4; next(); assert(request()==ESP_OK&&returns==2);
 }else if(s=="capture-late"){
  getHook=[](){stamp();advance(2000000);}; assert(request()==ESP_FAIL&&returns==1&&response.empty());
  assert(stats().late_requests==1); getHook=fresh; next(); assert(request()==ESP_OK);
 }else if(s=="pause"){
  sendHook=pauseSend; assert(request()==ESP_OK&&!driverAllocated&&!frameBorrowed&&returns==1);
  sendHook=nullptr; next(); assert(request()==ESP_OK&&returns==2&&headers.at("X-Camera-Generation")=="3");
 }else if(s=="snapshot-busy"){
  camera::DeliveryStats out{};out.completed=999; locked=true;
  assert(camera::deliverySnapshot(out).code==Code::busy&&out.completed==999);
  assert(camera::configureDelivery({1,500,false,false}).code==Code::busy);
  locked=false; assert(stats().interval_ms==500&&stats().completed==0);
 }else if(s=="active"){
  sendHook=activeSend; assert(request()==ESP_OK&&!stats().active&&returns==1);
 }else if(s=="single"||s=="on-demand"){
  assert(camera::configureDelivery({2,2000,true,s=="on-demand"}).ok());
  expectedBuffers=1; expectedGrab=CAMERA_GRAB_WHEN_EMPTY;
  assert(request()==ESP_OK&&returns==1); assert(driverAllocated==(s=="single"));
  next(); assert(request()==ESP_OK&&returns==2);
  assert(inits==(s=="single"?2:3));
 }else if(s=="stream-deadline"||s=="stream-partial"||s=="stream-completed-late"){
  sendHook=s=="stream-deadline"?late:nullptr; failChunk=s=="stream-partial"?2:0;
  if(s=="stream-completed-late")sendHook=[](){if(chunks==3)late();};
  assert(request("/stream:0")==ESP_FAIL&&returns==1);
  assert(chunks==(s=="stream-deadline"?1:s=="stream-partial"?2:3));
  assert(camera::framesServed()==(s=="stream-completed-late"?1u:0u));
  assert(stats().late_requests==(s=="stream-partial"?0u:1u));
  sendHook=nullptr; next(); assert(request()==ESP_OK&&returns==2);
 }else if(s=="counters"){
#if CAMERA_OV
  camera::deliveryStats.completed=UINT64_MAX; assert(request()==ESP_OK); assert(stats().completed==UINT64_MAX);
  camera::deliveryStats.rate_limited=UINT64_MAX; assert(request()==ESP_FAIL); assert(stats().rate_limited==UINT64_MAX);
  next(); camera::deliveryStats.failed=UINT64_MAX;sendOk=false;assert(request()==ESP_FAIL);assert(stats().failed==UINT64_MAX);
#endif
 }else assert(false);
 assert(!locked&&!frameBorrowed&&frameGets==returns);
}
'''


def build_binary(build, enabled=1):
    arduino = BASE["ARDUINO"].replace("extern uint32_t nowMs, freeHeap;", "extern uint32_t nowMs, freeHeap; extern uint64_t nowUsFake;")
    arduino = arduino.replace("nowMs += ms;", "nowMs += ms; nowUsFake += uint64_t(ms)*1000;")
    camera = BASE["CAMERA"].replace("extern int inits, deinits, frameGets, returns;", "extern int inits, deinits, frameGets, returns, expectedBuffers, expectedGrab;")
    camera = camera.replace("c->fb_count == (psram ? 2 : 1)", "c->fb_count == (expectedBuffers ? expectedBuffers : (psram ? 2 : 1))")
    camera = camera.replace("++inits; driverAllocated", "assert(c->grab_mode==expectedGrab); ++inits; driverAllocated")
    a=camera.index("inline camera_fb_t *esp_camera_fb_get()")
    b=camera.index("inline void esp_camera_fb_return",a)
    camera=camera[:a]+r'''
extern camera_fb_t fakeFrame; extern void (*getHook)();
inline camera_fb_t *esp_camera_fb_get(){
 assert(locked&&driverAllocated&&!frameBorrowed); ++frameGets; if(!frameOk)return nullptr;
 frameBorrowed=true; if(getHook)getHook(); return &fakeFrame;
}
'''+camera[b:]
    http=BASE["HTTP"].replace("extern std::string response;", "extern std::string response,status,type; extern std::map<std::string,const char*> borrowedHeaders; extern std::map<std::string,std::string> headers; extern int failChunk;")
    http=http.replace("bool ok;", "assert(c->send_wait_timeout==2); bool ok;")
    http=http.replace('httpd_resp_set_status(httpd_req_t *, const char *) { assert(!locked); return ESP_OK; }', 'httpd_resp_set_status(httpd_req_t *, const char *s) { assert(!locked); status=s; return ESP_OK; }')
    http=http.replace('httpd_resp_set_type(httpd_req_t *, const char *) { assert(!locked); }', 'httpd_resp_set_type(httpd_req_t *, const char *s) { assert(!locked); type=s; }')
    http=http.replace('httpd_resp_set_hdr(httpd_req_t *, const char *, const char *) { assert(!locked); }', 'httpd_resp_set_hdr(httpd_req_t *, const char *k, const char *v) { assert(!locked); borrowedHeaders[k]=v; assert(borrowedHeaders.size()<=8); }')
    http=http.replace('assert(!locked); response.assign', 'assert(!locked); for(auto &h:borrowedHeaders)headers[h.first]=h.second; response.assign')
    http=http.replace("if (sendHook) sendHook();", "if (sendHook) sendHook(); if(!sendOk)response.resize(response.size()/2);")
    http=http.replace('++chunks; return httpd_resp_send(r, b, n);', '++chunks; if(chunks==failChunk)return ESP_FAIL; return httpd_resp_send(r, b, n);')
    for name,contents in {"Arduino.h":arduino,"esp_camera.h":camera,"esp_http_server.h":http,"esp_timer.h":'#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowUsFake);}',"delivery.cpp":HARNESS}.items():
        (build/name).write_text(contents)
    (build/"board_config.h").write_text("\n".join(f"#define CAM_{pin}_PIN {i}" for i,pin in enumerate("Y2 Y3 Y4 Y5 Y6 Y7 Y8 Y9 XCLK PCLK VSYNC HREF SIOD SIOC".split())))
    compiler=shutil.which("clang++") or shutil.which("g++")
    assert compiler
    out=build/"delivery"
    result=subprocess.run([compiler,"-std=c++11","-Wall","-Wextra","-Werror","-fsanitize=address,undefined","-fno-omit-frame-pointer",f"-DCAMERA_OV={enabled}","-I",str(build),"-I",str(ROOT/"include"),"-I",str(ROOT),str(build/"delivery.cpp"),"-o",str(out)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return out


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_binary(tmp_path_factory.mktemp("capture-delivery"))


@pytest.mark.parametrize("psram",[0,1],ids=["dram","psram"])
@pytest.mark.parametrize("scenario",["config","rate","pressure","fixed-rate","partial","late-failure","late-success","stale-next","stale-bound","aged","invalid","oversize","capture-late","pause","snapshot-busy","active","single","on-demand","stream-deadline","stream-partial","stream-completed-late","counters"])
def test_delivery(binary,psram,scenario):
    result=subprocess.run([str(binary),scenario,str(psram)],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr


def test_disabled_delivery(tmp_path):
    result=subprocess.run([str(build_binary(tmp_path,0)),"disabled","0"],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr

BROWSER = r'''
const vm=require('vm'), fs=require('fs'), assert=require('assert');
const scenario=process.argv[3], script=fs.readFileSync(process.argv[2],'utf8');
let now=0, serial=0, calls=0, decodes=0, revoked=[], urls=[], timers=new Map(), answers=[];
let rejectDecode=false, holdDecode=false, finishDecode=null, lastSignal=null, readCancel=0, readers=0, maxReaders=0;
const elements={v:{src:''},st:{textContent:''},play:{},pause:{}};
const context={document:{getElementById:id=>elements[id]},performance:{now:()=>now},
 window:{addEventListener:()=>{}},navigator:{sendBeacon:()=>{}},AbortController,Uint8Array,Blob,BigInt,
 URL:{createObjectURL:()=>{const u='blob:'+urls.length;urls.push(u);return u;},revokeObjectURL:u=>revoked.push(u)},
 Image:class{decode(){++decodes;if(holdDecode)return new Promise(r=>finishDecode=r);if(scenario==='decode-late'&&decodes===2)now+=500;return rejectDecode?Promise.reject(Error('decode')):Promise.resolve();}},
 setTimeout:(fn,ms)=>{const id=++serial;timers.set(id,{fn,at:now+ms,ms});return id;},clearTimeout:id=>timers.delete(id),
 fetch:(url,options)=>{if(url==='/off')return Promise.resolve({});++calls;lastSignal=options.signal;
  const answer=answers.shift();assert(answer,'unexpected request');return answer();}};
vm.createContext(context);vm.runInContext(script,context);
const flush=async()=>{for(let i=0;i<40;++i)await Promise.resolve();};
function response(id='1',opts={}){
 let count=0; const metadata={'Content-Type':'image/jpeg','Content-Length':'4','X-Camera-Frame-Id':id,'X-Camera-Generation':'2',
 'X-Camera-Acquired-Us':id,'X-Camera-Deadline-Us':'18446744073709551615','X-Camera-Interval-Ms':'500','X-Camera-Timeout-Ms':'500',...opts.headers};
 return {ok:true,status:200,headers:{get:k=>metadata[k]??null},body:{getReader:()=>{let open=true;const signal=lastSignal;++readers;maxReaders=Math.max(maxReaders,readers);return {
 read:()=>{if(opts.hang)return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted')),{once:true}));if(count++===0)return Promise.resolve({done:false,value:new Uint8Array(opts.bytes||[255,216,255,217])});
  return opts.interrupt?Promise.reject(Error('disconnect')):Promise.resolve({done:true});},
 cancel:()=>{++readCancel;if(open){open=false;--readers;}return Promise.resolve();}};}}};
}
function reply(id,opts){answers.push(()=>Promise.resolve(response(id,opts)));}
async function fire(){assert(timers.size);const [id,t]=[...timers].sort((a,b)=>a[1].at-b[1].at)[0];timers.delete(id);now=t.at;t.fn();await flush();}
function value(expression){return vm.runInContext(expression,context);}
(async()=>{
 if(scenario==='cooldown-rate-bound'){
  for(let i=0;i<5;++i)answers.push(()=>Promise.reject(Error('offline')));
  elements.play.onclick();await flush();for(let i=0;i<4;++i){assert.equal([...timers.values()][0].ms,[1000,2000,4000,4000][i]);await fire();}
  assert.equal(calls,5);assert.equal(timers.size,1);assert.equal(value('running'),true);assert.equal(urls.length,0);
  for(let i=0;i<64;++i){answers.push(()=>Promise.reject(Error('offline')));
   assert.equal([...timers.values()][0].ms,30000);await fire();assert.equal(value('failures'),5);assert.equal(timers.size,1);}
  assert.equal(calls,69);
 }else if(scenario==='cooldown-30s'||scenario==='cooldown-5min'||scenario==='cooldown-pause'){
  const readyAt=scenario==='cooldown-30s'?30000:300000;
  reply('1');elements.play.onclick();await flush();assert.equal(elements.v.src,'blob:0');
  let outageCalls=0;
  while(now<readyAt){
   answers.push(()=>{++outageCalls;return Promise.resolve(now>=readyAt?response('2'):{ok:false,status:500});});
   await fire();assert.equal(timers.size,1);assert.equal(value('running'),true);
   if(now<readyAt){assert.equal(elements.v.src,'blob:0');assert(value('failures')<=5);}
   if(value('failures')===5){assert.equal([...timers.values()][0].ms,30000);
    if(scenario==='cooldown-pause'){elements.pause.onclick();await flush();assert.equal(timers.size,0);return;}}
   assert(outageCalls<20);
  }
  assert(now<readyAt+30000);assert.equal(elements.v.src,'blob:1');assert.equal(value('failures'),0);
  assert.deepEqual(revoked,['blob:0']);assert.equal([...timers.values()][0].ms,500);
 }else if(scenario==='deadline'){
  reply('1',{hang:true});reply('2');elements.play.onclick();await flush();await fire();
  assert(lastSignal.aborted);assert.equal(elements.v.src,'');await fire();assert.equal(elements.v.src,'blob:0');
 }else if(scenario==='pause-decode'){
  holdDecode=true;reply('1');elements.play.onclick();await flush();assert(finishDecode);
  elements.pause.onclick();await flush();finishDecode();await flush();
  assert.equal(elements.v.src,'');assert.deepEqual(revoked,['blob:0']);assert.equal(timers.size,0);
 }else if(scenario==='latest'||scenario==='latest-one'){
  const config=scenario==='latest-one'?{headers:{'X-Camera-Interval-Ms':'1000'}}:{};
  reply('9007199254740993',config);reply('9007199254740994',config);elements.play.onclick();await flush();
  assert.equal(elements.v.src,'blob:0');assert.equal([...timers.values()][0].ms,scenario==='latest-one'?1000:500);
  await fire();assert.equal(elements.v.src,'blob:1');assert.deepEqual(revoked,['blob:0']);assert.equal(calls,2);
 }else{
  reply('1');elements.play.onclick();await flush();assert.equal(elements.v.src,'blob:0');
  const bad=scenario==='interrupted'?{interrupt:true}:scenario==='oversize'?{bytes:[255,216,0,255,217]}:
   scenario==='invalid'?{bytes:[0,216,255,217]}:scenario==='length'?{headers:{'Content-Length':'262145'}}:
   scenario==='stale'?{}:scenario==='metadata'?{headers:{'X-Camera-Frame-Id':'bad'}}:{};
  if(scenario==='decode')rejectDecode=true;
  reply(scenario==='stale'?'1':'2',bad);await fire();
  assert.equal(elements.v.src,'blob:0');assert.equal(value('failures'),1);
  rejectDecode=false;reply('3');await fire();assert.equal(value('failures'),0);assert.notEqual(elements.v.src,'blob:0');
  assert(revoked.includes('blob:0'));assert.equal(calls,3);
 }
 elements.pause.onclick();await flush();
 assert.equal(value('running'),false);assert.equal(timers.size,0);assert.equal(readers,0);assert(maxReaders<=1);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''


@pytest.mark.parametrize("scenario",["cooldown-rate-bound","cooldown-30s","cooldown-5min","cooldown-pause","deadline","pause-decode","latest","latest-one","interrupted","oversize","invalid","length","stale","metadata","decode","decode-late"])
def test_browser_complete_frame_recovery(binary,tmp_path,scenario):
    page=subprocess.run([str(binary),"page","0"],capture_output=True,text=True,timeout=10,check=True).stdout
    script=page.split("<script>")[1].split("</script>")[0]
    source=tmp_path/"client.js"
    source.write_text(script)
    harness=tmp_path/"browser.cjs"
    harness.write_text(BROWSER)
    node=shutil.which("node")
    assert node,"Node.js is required to exercise the shipped browser JavaScript"
    result=subprocess.run([node,str(harness),str(source),scenario],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
