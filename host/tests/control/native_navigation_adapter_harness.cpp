#include "navigation/owner.h"
#include "protocol/navigation_wire.h"
#include "SparkFun_VL53L5CX_Library.h"
#include <mbedtls/sha256.h>
extern void holdEstimator(bool);
extern void navigationEncoders(int32_t);
extern bool navigationTargets();
static unsigned scene=0;
void navigationFrame(unsigned,VL53L5CX_ResultsData *out){
 for(unsigned z=0;z<64;++z){const double el=(double(z%8)-3.5)*.7853981633974483/8;
  double range=el<0?.045/-sin(el):1.;if(range>1.2)range=1.;
  out->nb_target_detected[z]=1;out->distance_mm[z]=int16_t(lround(range*1000));out->target_status[z]=scene==1?0:5;
  if(scene==2&&el>=0)out->distance_mm[z]=120;
 }
}
namespace nav=protocol::navigation;
static uint32_t sequence=5;
static protocol::Identity identity(){return {guard.id,bootId,guard.session};}
static protocol::RequestId id(uint64_t n){protocol::RequestId value={};fleet::put(value.bytes,n,8);value.bytes[15]=42;return value;}
static void negotiate(){
 legacy(0,1);legacy(2,2);legacy(6,3);poll();fleet_contract::Offer selected;
 const auto sent=frames();assert(fleet_contract::decodeOffer(sent.back().payload,sent.back().size,selected));
 assert((selected.supported&fleet_contract::NAVIGATION_FEATURES)==fleet_contract::NAVIGATION_FEATURES);
 uint8_t payload[20];assert(fleet_contract::encodeOffer(selected,payload,sizeof(payload)));typed(8,4,payload,sizeof(payload));
 assert(policy.version()==2&&!deferred);
}
static void activate(const std::vector<uint8_t>&doc,uint8_t expected=protocol::config_wire::durable_active){
 protocol::Hash hash={};control::configuration::DocumentValidation validator({});assert(validator.digest(doc.data(),doc.size(),hash));
 protocol::ConfigRequest value={};value.meta={identity(),0};static uint64_t transaction=0;value.transaction_id=++transaction;uint8_t payload[4096];size_t n;
 auto submitConfig=[&](){assert(protocol::config_wire::encodeRequest(value,payload,sizeof(payload),n));memcpy(payload+9,RRV2_FLEET_TOKEN,32);typed(9,sequence++,payload,n);};
 value.action=protocol::ConfigAction::begin;value.total_bytes=doc.size();value.schema_version=1;value.hash=hash;submitConfig();
 value.action=protocol::ConfigAction::chunk;value.total_bytes=value.schema_version=0;value.hash={};
 for(size_t offset=0;offset<doc.size();offset+=4051){value.offset=offset;value.data={doc.data()+offset,std::min(size_t(4051),doc.size()-offset)};submitConfig();}
 value.action=protocol::ConfigAction::commit;value.offset=0;value.data={};value.hash=hash;submitConfig();assert(control::activeConfiguration());
 bool found=false;nowMs+=1;poll();
 for(const auto &f:frames())if(f.kind==9){protocol::ConfigResult result={};assert(protocol::config_wire::decodeResult(f,identity(),result)==protocol::Code::ok);
  if(result.transaction_id==value.transaction_id){assert(result.result==expected&&protocol::equal(result.requested_hash,hash));found=true;}}
 assert(found);
}
static void step(unsigned count=1){for(unsigned i=0;i<count;++i){nowMs+=10;fake::step(2);app::loop();assert(navigationTimer);navigationTimer(nullptr);}}
static void submitNavigation(const nav::Request &r){uint8_t payload[nav::maxRequest];size_t n;assert(protocol::navigation_wire::encodeRequest(r,payload,sizeof(payload),n));memcpy(payload+1,RRV2_FLEET_TOKEN,32);typed(r.kind,sequence++,payload,n);}
static nav::Event latest(protocol::RequestId query){
 nowMs+=1;poll();nav::Event result={};bool found=false;
 for(const auto &f:frames())if(f.kind>=15){nav::Event value={};assert(protocol::navigation_wire::decodeEvent(f.kind,{f.payload,f.size},identity(),value));if(protocol::equal(value.header.id,query)){result=value;found=true;}}
 assert(found);return result;
}
static nav::Request request(uint8_t kind,uint8_t subtype,uint64_t query,uint64_t link){nav::Request r={};r.kind=kind;r.subtype=subtype;r.header={identity(),id(query),id(700),link};return r;}
static protocol::Hash hash(uint8_t byte){protocol::Hash h={};memset(h.bytes,byte,sizeof(h.bytes));return h;}
static nav::Status status(const nav::Key &key,uint64_t link){static uint64_t query=1000;auto r=request(15,3,++query,link);r.key=key;submitNavigation(r);const auto e=latest(r.header.id);assert(e.code==protocol::Code::ok);return e.status;}
static void assertStopped(){assert(!control::motorPercent(true)&&!control::motorPercent(false)&&!navigationTargets());}
static unsigned retainedMatches=0;
static protocol::StateSample retainedExpected;
static protocol::Submit retainedState(const protocol::FeatureEvent &event){
 if(event.kind==protocol::FeatureKind::replay_observation){const auto &r=event.replay_observation;
  if(r.source.kind==2&&r.acquisition_id==retainedExpected.stamp.acquisition_id){
   assert(r.acquired_us==retainedExpected.stamp.acquired_us&&r.body.size==20&&!memcmp(r.body.data,retainedExpected.body,20));
   assert(nav::same(r.source.revision,retainedExpected.stamp.revision)&&r.source.native_epoch==retainedExpected.stamp.native_epoch);++retainedMatches;
  }
 }
 protocol::Submit result={};result.accepted=true;return result;
}
static void assertRetained(const protocol::StateSample &sample,uint64_t connection){
 retainedExpected=sample;retainedMatches=0;
 auto &owner=sensors::retention::owner();unsigned i=0;
 for(;i<256&&owner.offer(identity(),connection,retainedState);++i){}
 assert(i<256&&retainedMatches==1);
}
static void assertStateBody(const protocol::StateSample &sample){
 const auto &aux=sensors::retention::stateAux();
 assert(fleet::get(sample.body,4)==uint32_t(sample.encoder_left)&&fleet::get(sample.body+4,4)==uint32_t(sample.encoder_right));
 assert(sample.body[8]==uint8_t(sample.pwm_left)&&sample.body[9]==uint8_t(sample.pwm_right));
 assert(sample.body[10]==uint8_t(aux.rssi)&&sample.body[11]==aux.flags&&fleet::get(sample.body+12,4)==aux.heap&&fleet::get(sample.body+16,4)==aux.sequence);
}
static void motorRecovery(){
 auto &retention=sensors::retention::owner();assert(retention.enabled()&&sensors::retention::stateAux().ready);
 nowMs+=1;estimation::NavigationState before;assert(estimation::captureNavigationAnchor(before).ok());
 const auto bytes=retention.retained();auto unchanged=before;nowMs+=1;const auto at=nowMs;
 assert(xSemaphoreTake((void*)1,0));
 assert(estimation::captureNavigationAnchor(unchanged).code==protocol::Code::not_ready);
 assert(lastMotorWait==0&&motorLock==1&&nowMs==at&&retention.retained()==bytes);
 assert(!memcmp(&unchanged.sample,&before.sample,sizeof(before.sample))&&unchanged.pose.x_m==before.pose.x_m&&unchanged.pose.y_m==before.pose.y_m&&unchanged.pose.yaw_rad==before.pose.yaw_rad);
 xSemaphoreGive((void*)1);
 auto ticket=sensors::retention::begin(0);assert(ticket.serial);sensors::retention::cancel(0,ticket);
 estimation::NavigationState canonical;assert(estimation::navigationState(canonical));
 assert(canonical.sample.stamp.acquisition_id==before.sample.stamp.acquisition_id&&canonical.sample.stamp.acquired_us==before.sample.stamp.acquired_us&&!memcmp(canonical.sample.body,before.sample.body,20));
 protocol::StateSample rejected=before.sample;nowMs=uint32_t(before.sample.stamp.acquired_us/1000)-1;
 assert(!control::tryCaptureAnchorState(rejected));
 assert(lastMotorWait==0&&!motorLock&&retention.retained()==bytes&&!memcmp(&rejected,&before.sample,sizeof(rejected)));
 ticket=sensors::retention::begin(0);assert(ticket.serial);sensors::retention::cancel(0,ticket);
 nowMs=at+1;estimation::NavigationState recovered;assert(estimation::captureNavigationAnchor(recovered).ok());
 assert(lastMotorWait==0&&!motorLock&&recovered.sample.stamp.acquisition_id==before.sample.stamp.acquisition_id+1&&recovered.sample.stamp.acquired_us==uint64_t(nowMs)*1000);
 assert(recovered.pose.x_m==before.pose.x_m&&recovered.pose.y_m==before.pose.y_m&&recovered.pose.yaw_rad==before.pose.yaw_rad);
 assertStateBody(recovered.sample);assertRetained(recovered.sample,9001);
 assert(estimation::navigationState(canonical)&&canonical.sample.stamp.acquisition_id==recovered.sample.stamp.acquisition_id);
 navigation::Observation proof={};proof.revision=recovered.sample.stamp.revision;proof.reset=recovered.sample.stamp.native_epoch;
 assert(control::readNavigationControl(proof).ok()&&!motorLock);
 nowMs+=1;protocol::StateSample ordinary;assert(control::captureState(ordinary));
 assert(lastMotorWait==portMAX_DELAY&&!motorLock&&ordinary.stamp.acquisition_id==recovered.sample.stamp.acquisition_id+1&&ordinary.stamp.acquired_us==uint64_t(nowMs)*1000);
 assertStateBody(ordinary);assertRetained(ordinary,9002);assertStopped();
}
static nav::Scope scope(const nav::Request &bind,const nav::Bound &bound,const nav::Anchored &anchor){
 nav::Scope s={};s.operation=bound.key.operation;s.revision=bind.bind.revision;s.reset=bound.reset;s.odom=bound.odom;s.sensor=bound.sensor;
 s.host_origin=bind.bind.host_origin;s.host_odom=bind.bind.host_odom;s.controller=bound.key.controller;s.token=bound.key.token;
 s.owner=bind.bind.owner;s.authority=bound.authority;s.policy=bind.bind.policy;s.anchor=anchor.id;s.workspace=hash(1);s.map=1;
 s.selection=hash(2);s.manifest=hash(3);s.transform=hash(4);s.coordinator=bind.bind.coordinator;s.coordinator_epoch=bind.bind.coordinator_epoch;return s;
}
static void advanced(const std::string &scenario,const nav::Request &bind,const nav::Bound &bound,const nav::Anchored &anchor,const char *replacement){
 const auto link=bind.header.link;
 if(scenario.find("local_")==0){
  auto start=request(16,0,20,link);start.local={bound.key,bind.bind.revision,bound.reset,bound.sensor,50,60,99,bound.authority,uint64_t(nowMs+400)*1000,{}};
  submitNavigation(start);assert(latest(start.header.id).code==protocol::Code::ok);step(4);
  assert(navigationTargets()&&control::motorPercent(true)>0&&control::motorPercent(false)>0);
  assert(status(bound.key,link).phase==nav::Phase::local);
  submitNavigation(start);assert(latest(start.header.id).code==protocol::Code::ok);
  if(scenario=="local_conflict"){++start.local.deadline;submitNavigation(start);assert(latest(start.header.id).code==protocol::Code::conflict);--start.local.deadline;}
  if(scenario=="local_outage"||scenario=="local_reconnect"){
   disconnect(diagnostics::Detail::disconnected,0,5,0,true);assert(sock<0);step(2);assert(navigationTargets());
   if(scenario=="local_reconnect"){output.clear();retryAt=nowMs;poll();negotiate();step(2);assertStopped();return;}
  }
  nowMs=uint32_t(start.local.deadline/1000);navigationTimer(nullptr);assertStopped();step(2);assertStopped();
  std::printf("local deadline %llu stopped\n",(unsigned long long)start.local.deadline);return;
 }
 auto segment=request(15,2,21,link);segment.segment.scope=scope(bind,bound,anchor);segment.segment.grant=id(200);
 segment.segment.index=0;segment.segment.deadline=uint64_t(nowMs+300)*1000;segment.segment.count=1;
 segment.segment.vertices[0]={{anchor.pose.x_m+.04,anchor.pose.y_m,anchor.pose.yaw_rad},.05f,.005f};
 if(scenario=="path_complete")segment.segment.vertices[0].pose.x_m=anchor.pose.x_m+.001;
 if(scenario=="moving_complete")segment.segment.vertices[0].pose.x_m=anchor.pose.x_m+.012;
 uint8_t body[nav::maxRequest];size_t length=0;protocol::Hash digest={};
 assert(protocol::navigation_wire::digestBody(segment,body,sizeof(body),length));assert(!mbedtls_sha256_ret(body,length,digest.bytes,0));
 auto grant=request(17,0,22,link);grant.grant.scope=segment.segment.scope;grant.grant.id=segment.segment.grant;grant.grant.digest=digest;grant.grant.expires=segment.segment.deadline;
 submitNavigation(grant);auto installed=latest(grant.header.id);assert(installed.code==protocol::Code::ok&&protocol::equal(installed.status.grant,grant.grant.id));
 auto lookup=request(17,1,23,link);lookup.grant_key={bound.key,grant.grant.id};submitNavigation(lookup);assert(latest(lookup.header.id).code==protocol::Code::ok);
 if(scenario=="grant_status"){
  lookup.header.id=id(24);lookup.grant_key.grant=id(201);submitNavigation(lookup);assert(latest(lookup.header.id).code==protocol::Code::stale);
  lookup.grant_key.grant=grant.grant.id;lookup.header.runtime=id(701);submitNavigation(lookup);assert(latest(lookup.header.id).code==protocol::Code::stale);
  lookup.header.runtime=bind.header.runtime;nowMs=uint32_t(grant.grant.expires/1000);submitNavigation(lookup);assert(latest(lookup.header.id).code==protocol::Code::stale);assertStopped();return;
 }
 if(scenario=="grant_release"){
  auto release=request(17,2,24,link);release.grant_key=lookup.grant_key;submitNavigation(release);assert(latest(release.header.id).code==protocol::Code::ok);
  submitNavigation(segment);assert(latest(segment.header.id).code!=protocol::Code::ok);assertStopped();return;
 }
 if(scenario=="grant_mismatch"){
  segment.segment.vertices[0].pose.x_m+=.01;submitNavigation(segment);assert(latest(segment.header.id).code==protocol::Code::not_ready);assertStopped();return;
 }
 submitNavigation(segment);assert(latest(segment.header.id).code==protocol::Code::ok);
 if(scenario=="front_coverage"){step(4);assertStopped();const auto held=status(bound.key,link);assert(held.phase==nav::Phase::held&&held.reason==nav::Reason::local_blocked);return;}
 if(scenario=="path_complete"){step(4);const auto complete=status(bound.key,link);assert(complete.phase==nav::Phase::complete&&complete.state_id>anchor.state_id&&complete.acquired_us>anchor.acquired_us);assertStopped();return;}
 if(scenario=="coverage"||scenario=="obstacle"){scene=scenario=="coverage"?1:2;step(4);assertStopped();assert(status(bound.key,link).phase==nav::Phase::held);return;}
 step(4);const auto running=status(bound.key,link);
 if(running.phase!=nav::Phase::tracking)std::fprintf(stderr,"path phase=%u reason=%u pwm=%ld/%ld targets=%d\n",unsigned(running.phase),unsigned(running.reason),long(control::motorPercent(true)),long(control::motorPercent(false)),navigationTargets());
 assert(running.phase==nav::Phase::tracking&&navigationTargets()&&control::motorPercent(true)>0&&control::motorPercent(false)>0);
 std::printf("path tracking pwm=%ld/%ld targets=%d\n",long(control::motorPercent(true)),long(control::motorPercent(false)),navigationTargets());
 if(scenario=="moving_complete"){
  const uint64_t deadline=segment.segment.deadline;assert(running.deadline==deadline);
  control::configuration::LocalConfig config;assert(control::readLocalConfig(config).ok());
  assert(config.wheels[0].diameter_m==config.wheels[1].diameter_m&&config.wheels[0].counts_per_rev==config.wheels[1].counts_per_rev);
  assert(config.wheels[0].encoder_sign==1&&config.wheels[1].encoder_sign==1);
  const int32_t origin=control::encoderCount(true);assert(origin==control::encoderCount(false));
  const double metresPerCount=3.14159265358979323846*config.wheels[0].diameter_m/config.wheels[0].counts_per_rev;
  for(unsigned i=1;i<=20;++i){navigationEncoders(origin+int32_t(lround(.0006*i/metresPerCount)));step();}
  step(2);const auto complete=status(bound.key,link);assertStopped();
  assert(complete.phase==nav::Phase::complete&&complete.deadline==deadline&&uint64_t(nowMs)*1000<deadline);
  assert(complete.state_id>running.state_id&&complete.acquired_us>running.acquired_us&&complete.acquired_us>anchor.acquired_us);
  assert(complete.pose.x_m>anchor.pose.x_m+.006&&std::abs(complete.pose.x_m-segment.segment.vertices[0].pose.x_m)<.005);
  estimation::NavigationState fresh;assert(estimation::navigationState(fresh));
  assert(fresh.sample.stamp.acquisition_id>=complete.state_id&&fresh.sample.stamp.acquired_us>=complete.acquired_us);
  assert(!fresh.sample.pwm_left&&!fresh.sample.pwm_right);return;
 }
 if(scenario=="path_reconnect"){
  const auto previousIdentity=identity();disconnect(diagnostics::Detail::disconnected,0,5,0,true);assert(sock<0);assertStopped();step(2);assertStopped();
  output.clear();retryAt=nowMs;poll();negotiate();step(2);assertStopped();
  assert(identity().session_id!=previousIdentity.session_id);
  auto inspect=request(15,5,40,0);submitNavigation(inspect);const auto current=latest(inspect.header.id);
  assert(current.code==protocol::Code::ok&&current.header.link!=link&&current.controller!=bound.key.controller);
  auto oldSegment=segment;oldSegment.header.identity=identity();oldSegment.header.id=id(41);submitNavigation(oldSegment);
  assert(latest(oldSegment.header.id).code!=protocol::Code::ok);assertStopped();
  auto oldGrant=grant;oldGrant.header.identity=identity();oldGrant.header.id=id(42);submitNavigation(oldGrant);
  assert(latest(oldGrant.header.id).code!=protocol::Code::ok);assertStopped();
  oldSegment.header.link=current.header.link;oldSegment.header.id=id(43);submitNavigation(oldSegment);
  assert(latest(oldSegment.header.id).code!=protocol::Code::ok);step(4);assertStopped();return;
 }
 if(scenario=="config_replace"){
  assert(replacement);std::ifstream input(replacement,std::ios::binary);assert(input);std::vector<uint8_t> changed((std::istreambuf_iterator<char>(input)),{});
  const auto original=control::activeConfiguration()->revision;
  activate(changed,protocol::config_wire::busy_moving);assert(nav::same(control::activeConfiguration()->revision,original));
  assert(status(bound.key,link).phase==nav::Phase::tracking&&navigationTargets());
  uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);typed(fleet::COMMAND,sequence++,stop,sizeof(stop));assertStopped();
  activate(changed);const auto installed=control::activeConfiguration()->revision;
  assert(installed.config_epoch==original.config_epoch+1&&installed.calibration_revision==original.calibration_revision+1&&!protocol::equal(installed.active_hash,original.active_hash));
  step(120);assertStopped();const auto held=status(bound.key,link);assert(held.phase==nav::Phase::held);
  submitNavigation(segment);assert(latest(segment.header.id).code!=protocol::Code::ok);assertStopped();
  submitNavigation(grant);assert(latest(grant.header.id).code!=protocol::Code::ok);assertStopped();
  auto staleAnchor=request(15,1,44,link);staleAnchor.anchor={bound.key,bind.bind.revision,bind.bind.reset,50,60};submitNavigation(staleAnchor);
  assert(latest(staleAnchor.header.id).code!=protocol::Code::ok);step(2);assertStopped();return;
 }
 if(scenario=="path_outage"){disconnect(diagnostics::Detail::disconnected,0,5,0,true);assertStopped();step(2);assertStopped();return;}
 if(scenario=="takeover"){
  uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);typed(fleet::COMMAND,sequence++,stop,sizeof(stop));assertStopped();
  auto successor=bind;successor.header.id=id(30);successor.bind.operation=id(101);successor.bind.expected_controller=bound.key.controller;
  submitNavigation(successor);assert(latest(successor.header.id).code==protocol::Code::stale);assertStopped();
  auto inspect=request(15,5,33,link);submitNavigation(inspect);const auto inspected=latest(inspect.header.id);
  assert(inspected.code==protocol::Code::ok&&inspected.controller!=bound.key.controller);
  successor.header.id=id(34);successor.bind.expected_controller=inspected.controller;
  submitNavigation(successor);const auto next=latest(successor.header.id);assert(next.code==protocol::Code::ok&&next.bound.key.token!=bound.key.token);
  auto cancel=request(15,4,31,link);cancel.key=bound.key;submitNavigation(cancel);assert(latest(cancel.header.id).code==protocol::Code::stale);
  auto release=request(17,2,32,link);release.grant_key=lookup.grant_key;submitNavigation(release);assert(latest(release.header.id).code==protocol::Code::stale);
  assert(status(next.bound.key,link).phase==nav::Phase::bound);assertStopped();return;
 }
 if(scenario=="sensor_change"){
  assert(sensors::submitUsbCommand("TAG","Changed").ok());fake::step();step(2);assertStopped();assert(status(bound.key,link).phase==nav::Phase::held);return;
 }
 if(scenario=="reset"){
  control::stopAllMotors();assert(estimation::requestReset().ok());step(8);assertStopped();assert(status(bound.key,link).phase==nav::Phase::held);return;
 }
 submitNavigation(segment);assert(latest(segment.header.id).code==protocol::Code::ok);
 nowMs=uint32_t(segment.segment.deadline/1000);navigationTimer(nullptr);assertStopped();step(2);assertStopped();
 assert(status(bound.key,link).phase==nav::Phase::held);std::printf("path deadline %llu stopped\n",(unsigned long long)segment.segment.deadline);
}
int main(int argc,char **argv){
 assert(argc==3||argc==4);std::ifstream input(argv[1],std::ios::binary);std::vector<uint8_t> doc((std::istreambuf_iterator<char>(input)),{});
 const std::string scenario=argv[2];app::setup();poll();fake::step();negotiate();activate(doc);step(6);app::refreshCapture();step(2);driverObservation();step(2);
 const bool extended=scenario!="anchor"&&scenario!="missing_policy"&&scenario!="guard"&&scenario!="duplicate_time"&&scenario!="delayed"&&scenario!="selected"&&scenario!="motor_lock"&&scenario!="motor_recovery";
 if(extended){for(int i=1;i<=20;++i){navigationEncoders(i*50);step(5);}step(2);}
 assert(!control::motorPercent(true)&&!control::motorPercent(false));
 auto inspect=request(15,5,10,0);submitNavigation(inspect);const auto inspected=latest(inspect.header.id);assert(inspected.code==protocol::Code::ok&&inspected.header.link);
 navigation::Policy policyValue;const auto policyResult=control::readNavigationPolicy(policyValue);
 assert(scenario=="missing_policy"?policyResult.code==protocol::Code::not_ready:policyResult.ok());
 estimation::NavigationState observed;assert(estimation::navigationState(observed));
 auto bind=request(15,0,11,inspected.header.link);bind.bind.operation=id(100);bind.bind.revision=observed.sample.stamp.revision;
 bind.bind.reset=observed.sample.stamp.native_epoch;bind.bind.host_origin=50;bind.bind.host_odom=60;bind.bind.expected_controller=inspected.controller;
 bind.bind.owner=99;bind.bind.policy=bind.bind.revision.active_hash;bind.bind.coordinator=id(80);bind.bind.coordinator_epoch=90;bind.bind.mode=nav::Mode::path;
 if(scenario.find("local_")==0){bind.bind.mode=nav::Mode::isolated_local;bind.bind.policy={};bind.bind.coordinator={};bind.bind.coordinator_epoch=0;}
 submitNavigation(bind);const auto bound=latest(bind.header.id);
 if(scenario=="missing_policy"){assert(bound.code==protocol::Code::not_ready);assert(!control::motorPercent(true)&&!control::motorPercent(false));return 0;}
 assert(bound.code==protocol::Code::ok);
 auto anchor=request(15,1,12,inspected.header.link);anchor.anchor={bound.bound.key,bind.bind.revision,bind.bind.reset,50,60};
 if(scenario=="motor_recovery"){motorRecovery();return 0;}
 if(scenario=="motor_lock"){
  estimation::NavigationState unchanged=observed;nowMs+=1;const auto at=nowMs;assert(xSemaphoreTake((void*)1,0));
  const auto refused=estimation::captureNavigationAnchor(unchanged);assert(motorLock==1);xSemaphoreGive((void*)1);
  assert(refused.code==protocol::Code::busy||refused.code==protocol::Code::not_ready);assert(nowMs==at);
  assert(unchanged.sample.stamp.acquisition_id==observed.sample.stamp.acquisition_id&&unchanged.sample.stamp.acquired_us==observed.sample.stamp.acquired_us&&!memcmp(unchanged.sample.body,observed.sample.body,20));
  estimation::NavigationState canonical;assert(estimation::navigationState(canonical));
  assert(canonical.sample.stamp.acquisition_id==observed.sample.stamp.acquisition_id&&canonical.sample.stamp.acquired_us==observed.sample.stamp.acquired_us&&!memcmp(canonical.sample.body,observed.sample.body,20));
  assertStopped();return 0;
 }
 if(scenario=="guard"){
  holdEstimator(true);estimation::NavigationState unchanged=observed;assert(estimation::captureNavigationAnchor(unchanged).code==protocol::Code::busy);
  assert(unchanged.sample.stamp.acquisition_id==observed.sample.stamp.acquisition_id);holdEstimator(false);nowMs+=1;
 }
 if(scenario=="duplicate_time"){
  estimation::NavigationState first;assert(estimation::captureNavigationAnchor(first).ok());auto second=first;
  assert(estimation::captureNavigationAnchor(second).code==protocol::Code::not_ready);
  assert(second.sample.stamp.acquisition_id==first.sample.stamp.acquisition_id&&second.sample.stamp.acquired_us==first.sample.stamp.acquired_us&&!memcmp(second.sample.body,first.sample.body,20));nowMs+=1;
 }
 const auto before=observed.sample.stamp.acquisition_id;nowMs+=1;
 if(scenario=="delayed")sendLimit=0;
 const size_t selectedAt=output.size();if(scenario=="selected")sendLimit=1;
 submitNavigation(anchor);
 if(scenario=="selected"){
  assert(outgoing.active_size&&outgoing.sent==1);std::vector<uint8_t> selected(outgoing.active,outgoing.active+outgoing.active_size);
  selected[0]=output[selectedAt];
  sendLimit=0;sensors::capture::retire();protocol::FeatureReplyBuffer ignored;auto another=request(15,5,13,0);
  assert(navigation::dispatchNavigation(another,ignored).ok());nowMs+=20;estimation::service();
  assert(outgoing.active_size==selected.size()&&outgoing.sent==1&&!memcmp(outgoing.active+1,selected.data()+1,selected.size()-1));
  sendLimit=10000;
  for(unsigned i=0;i<4&&output.size()<selectedAt+selected.size();++i){nowMs+=25;poll();}
  assert(output.size()>=selectedAt+selected.size()&&!memcmp(output.data()+selectedAt,selected.data(),selected.size()));
  std::printf("selected frame preserved %zu bytes after retirement\n",selected.size());
  const auto held=latest(anchor.header.id);assert(held.code==protocol::Code::ok&&held.anchor.state_id>before);assertStopped();return 0;
 }
 if(scenario=="delayed"){
  auto status=request(15,3,13,inspected.header.link);status.key=bound.bound.key;submitNavigation(status);
  nowMs+=20;estimation::service();sendLimit=10000;
 }
 const auto anchored=latest(anchor.header.id);assert(anchored.code==protocol::Code::ok);
 assert(anchored.anchor.state_id>before&&anchored.anchor.acquired_us<=uint64_t(nowMs)*1000);
 assert(anchored.anchor.host_origin==50&&anchored.anchor.host_odom==60);
 assert(!control::motorPercent(true)&&!control::motorPercent(false));
 if(scenario!="delayed"){
  estimation::NavigationState exact;assert(estimation::navigationState(exact));assert(exact.sample.stamp.acquisition_id==anchored.anchor.state_id);
  assert(exact.sample.stamp.acquired_us==anchored.anchor.acquired_us&&!memcmp(exact.sample.body,anchored.anchor.state,20));
  assert(exact.pose.x_m==anchored.anchor.pose.x_m&&exact.pose.y_m==anchored.anchor.pose.y_m&&exact.pose.yaw_rad==anchored.anchor.pose.yaw_rad);
 }
 submitNavigation(anchor);const auto duplicate=latest(anchor.header.id);assert(duplicate.code==protocol::Code::ok);
 assert(duplicate.anchor.state_id==anchored.anchor.state_id&&duplicate.anchor.acquired_us==anchored.anchor.acquired_us&&!memcmp(duplicate.anchor.state,anchored.anchor.state,20));
 if(extended)advanced(scenario,bind,bound.bound,anchored.anchor,argc==4?argv[3]:nullptr);
}
