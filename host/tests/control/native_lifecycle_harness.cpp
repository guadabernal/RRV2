extern void exhaustState();
static uint32_t commandSeq=5;
static protocol::Identity identity(){return {guard.id,bootId,guard.session};}
static protocol::RequestId id(uint64_t n){protocol::RequestId value={};fleet::put(value.bytes,n,8);value.bytes[15]=42;return value;}
static void negotiate(){
 legacy(0,1);legacy(2,2);legacy(6,3);poll();
 const auto initial=frames();fleet_contract::Offer selected;
 assert(fleet_contract::decodeOffer(initial.back().payload,initial.back().size,selected));
 assert(selected.supported==(15|fleet_contract::LIFECYCLE_FEATURE));
 uint8_t offer[20];assert(fleet_contract::encodeOffer(selected,offer,sizeof(offer)));typed(8,4,offer,sizeof(offer));
 commandSeq=5;assert(policy.version()==2&&!deferred);
}
static void activate(const std::vector<uint8_t>&doc){
 protocol::Hash hash={};control::configuration::DocumentValidation validator({});assert(validator.digest(doc.data(),doc.size(),hash));
 protocol::ConfigRequest request={};request.meta={identity(),0};static uint64_t transaction=0;request.transaction_id=++transaction;
 uint8_t payload[4096];size_t n;
 auto sendRequest=[&](){assert(protocol::config_wire::encodeRequest(request,payload,sizeof(payload),n));memcpy(payload+9,RRV2_FLEET_TOKEN,32);typed(9,commandSeq++,payload,n);};
 request.action=protocol::ConfigAction::begin;request.total_bytes=doc.size();request.schema_version=1;request.hash=hash;sendRequest();
 request.action=protocol::ConfigAction::chunk;request.total_bytes=request.schema_version=0;request.hash={};
 for(size_t offset=0;offset<doc.size();offset+=4051){request.offset=offset;request.data={doc.data()+offset,std::min(size_t(4051),doc.size()-offset)};sendRequest();}
 request.action=protocol::ConfigAction::commit;request.offset=0;request.data={};request.hash=hash;sendRequest();
 assert(control::activeConfiguration());
}
static void step(unsigned n=1){
 for(unsigned i=0;i<n;++i){nowMs+=10;fake::step(2);app::loop();}
}
static void flush(){nowMs+=30;poll();}
static void request(const protocol::LifecycleRequest &value){
 uint8_t bytes[97];size_t n;assert(protocol::lifecycle_wire::encodeRequest(value,bytes,sizeof(bytes),n));
 memcpy(bytes+1,RRV2_FLEET_TOKEN,32);typed(14,commandSeq++,bytes,n);
}
static protocol::LifecycleEvent latest(protocol::LifecycleKind kind){
 flush();protocol::LifecycleEvent value={};bool found=false;
 for(const auto &f:frames())if(f.kind==14&&f.payload[0]==uint8_t(kind)){
  assert(protocol::lifecycle_wire::decodeEvent({f.payload,f.size},identity(),value));found=true;
 }
 assert(found);return value;
}
static protocol::LifecycleEvent status(protocol::RequestId lookup={}){
 static uint64_t query=10000;protocol::LifecycleRequest value={};
 value.identity=identity();value.action=protocol::LifecycleAction::status;value.id=id(++query);value.lookup=lookup;
 request(value);return latest(protocol::LifecycleKind::status);
}
static protocol::LifecycleRequest reset(uint64_t n){
 const auto observed=status();protocol::LifecycleRequest value={};
 value.identity=identity();value.action=protocol::LifecycleAction::reset;value.id=id(n);
 value.expected_epoch=observed.current_epoch;value.revision=observed.result.revision;return value;
}
static size_t samples(){size_t n=0;for(const auto &f:frames())if(f.version==2&&(f.kind==2||f.kind==3||f.kind==7))++n;return n;}
static void assertStopped(){assert(!control::motorPercent(true)&&!control::motorPercent(false));}
int main(int argc,char **argv){
 assert(argc==4);std::ifstream input(argv[1],std::ios::binary);std::vector<uint8_t> doc((std::istreambuf_iterator<char>(input)),{});
 const std::string scenario=argv[2];app::setup();poll();fake::step();negotiate();
 protocol::LifecycleRequest time={};time.identity=identity();time.action=protocol::LifecycleAction::time;time.id=id(900);
 const uint64_t before=uint64_t(nowMs)*1000;request(time);const auto timed=latest(protocol::LifecycleKind::time);
 assert(timed.received_us>=before&&timed.admitted_us>=timed.received_us&&timed.admitted_us<=uint64_t(nowMs)*1000);
 assert(samples()==0);activate(doc);step(6);flush();assert(samples()==0);
 auto initial=status();assert(initial.phase==protocol::ResetPhase::complete&&initial.current_epoch==1&&initial.result.completed_us);
 assert(initial.result.revision.config_epoch==1);assertStopped();
 app::refreshCapture();step(2);driverObservation();step(1);flush();
 assert(samples()>0);const auto oldEpoch=initial.current_epoch;
 auto operation=reset(1);
 if(scenario=="bad_token"||scenario=="malformed"||scenario=="aliased_status"||scenario=="reserved"){
  uint8_t bytes[97];size_t n;
  auto invalid=operation;
  if(scenario=="aliased_status"){invalid.action=protocol::LifecycleAction::status;invalid.expected_epoch=0;invalid.revision={};}
  assert(protocol::lifecycle_wire::encodeRequest(invalid,bytes,sizeof(bytes),n));
  memcpy(bytes+1,RRV2_FLEET_TOKEN,32);
  if(scenario=="bad_token")bytes[1]^=1;
  else if(scenario=="malformed")memset(bytes+33,0,16);
  else if(scenario=="aliased_status")memcpy(bytes+49,bytes+33,16);
  const auto rejectedSequence=commandSeq;
  if(scenario=="bad_token"){
   fleet_contract::Frame frame;frame.version=2;frame.kind=14;frame.robot_id=guard.id;frame.boot_id=bootId;frame.session_id=guard.session;
   frame.seq=commandSeq++;frame.payload=bytes;frame.size=n;
   uint8_t wire[131];size_t written;assert(fleet_contract::encode(frame,wire,sizeof(wire),written));
   incoming.insert(incoming.end(),wire,wire+written);poll();
  }else typed(scenario=="reserved"?13:14,commandSeq++,bytes,n);
  flush();assertStopped();
  if(scenario=="bad_token"){
   assert(sock<0);output.clear();nowMs+=2000;poll();negotiate();
  }else {
   assert(sock>=0);bool rejected=false;
   for(const auto &frame:frames())if(frame.kind==4&&fleet::get(frame.payload,4)==rejectedSequence){
    assert(frame.payload[4]==fleet::INVALID);rejected=true;
   }
   assert(rejected);
  }
  const auto unchanged=status();
  assert(unchanged.current_epoch==oldEpoch&&unchanged.phase==protocol::ResetPhase::complete);
  assert(status(operation.id).result.code==protocol::Code::not_ready);return 0;
 }
 if(scenario=="epoch_exhausted"){
  control::lifecycle::owner().current_.epoch=UINT64_MAX;operation.expected_epoch=UINT64_MAX;
  request(operation);assert(latest(protocol::LifecycleKind::reset).result.code==protocol::Code::full);
  assert(status().current_epoch==UINT64_MAX);assertStopped();return 0;
 }
 if(scenario=="state_exhausted"){
  exhaustState();const auto count=frames().size();step(8);flush();const auto after=frames();
  for(size_t i=count;i<after.size();++i)assert(after[i].kind!=2);assertStopped();return 0;
 }
 if(scenario=="time_held"){
  time.id=id(901);sendLimit=0;const uint64_t admitted=uint64_t(nowMs)*1000;request(time);
  nowMs+=150;sendLimit=10000;auto reply=latest(protocol::LifecycleKind::time);
  assert(reply.admitted_us==admitted&&reply.admitted_us<uint64_t(nowMs)*1000);return 0;
 }
 if(scenario=="local"){
  assert(estimation::requestReset().ok());step(6);
  const auto current=status();assert(current.phase==protocol::ResetPhase::complete&&current.current_epoch==oldEpoch+1);
  const auto unknown=status(id(1));assert(unknown.result.code==protocol::Code::not_ready&&!unknown.result.epoch);return 0;
 }
 if(scenario=="configuration"){
  std::ifstream replacement(argv[3],std::ios::binary);std::vector<uint8_t> changed((std::istreambuf_iterator<char>(replacement)),{});
  activate(changed);step(120);const auto current=status();
  assert(current.phase==protocol::ResetPhase::complete&&current.current_epoch==oldEpoch+1&&current.result.revision.config_epoch==2);
  request(operation);assert(latest(protocol::LifecycleKind::reset).result.code==protocol::Code::stale);return 0;
 }
 if(scenario=="configuration_pending"){
  request(operation);
  std::ifstream replacement(argv[3],std::ios::binary);std::vector<uint8_t> changed((std::istreambuf_iterator<char>(replacement)),{});
  activate(changed);step(120);
  const auto retained=status(operation.id);const auto current=status();
  assert(retained.result.code==protocol::Code::stale&&!retained.result.completed_us);
  assert(current.phase==protocol::ResetPhase::complete&&current.current_epoch==oldEpoch+2&&current.result.revision.config_epoch==2);
  assertStopped();return 0;
 }
 if(scenario=="cleanup"){
  protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());assert(control::finishReset(barrier,barrier.old_revision).ok());
  step(2);auto current=status();assert(current.phase==protocol::ResetPhase::failed&&!current.result.completed_us);
  const auto count=samples();step(5);flush();assert(samples()==count);return 0;
 }
 if(scenario=="queue_full"){
  request(operation);step(1);flush();sendLimit=0;uint8_t ack[5]={};fleet_contract::Frame f;f.version=2;f.kind=4;f.robot_id=guard.id;f.boot_id=bootId;f.session_id=guard.session;f.payload=ack;f.size=5;
  size_t dropped=0;while(outgoing.push(f,0,dropped)){}
  const auto count=output.size();step(6);
  assert(sock<0&&output.size()==count);assertStopped();
  sendLimit=10000;output.clear();nowMs+=2000;poll();negotiate();
  const auto retained=status(operation.id);assert(retained.result.code==protocol::Code::ok&&retained.result.completed_us);
  return 0;
 }
 if(scenario=="pending_tof")parkedRead=true;
 if(scenario=="pending_imu")parkedImu=true;
 if(scenario=="pending_tof"){nowMs+=10;fake::step();}
 if(scenario=="pending_imu"){
  TaskHandle_t task;auto observe=[](void*){driverObservation();};assert(xTaskCreatePinnedToCore(observe,"capture-test",4096,nullptr,1,&task,1)==pdPASS);fake::step();
 }
 std::vector<uint8_t> selected;size_t selectedAt=0;
 if(scenario=="partial"){
  nowMs+=51;poll();app::refreshCapture();nowMs+=10;fake::step();driverObservation();
  uint32_t elapsed=0;sensors::pollImu();sensors::acquire(elapsed);
  sendLimit=1;selectedAt=output.size();flush();assert(outgoing.active_size&&outgoing.sent==1);
  selected.assign(outgoing.active,outgoing.active+outgoing.active_size);selected[0]=output[selectedAt];sendLimit=0;
 }
 request(operation);
 if(scenario!="partial"){
  const auto pending=latest(protocol::LifecycleKind::reset);assert(pending.result.code==protocol::Code::busy&&pending.result.epoch==oldEpoch+1&&!pending.result.completed_us);
 }
 if(scenario=="failure"){
  protocol::FeatureRequest stop={};stop.kind=protocol::RequestKind::motion;
  stop.motion.meta={identity(),commandSeq};stop.motion.opcode=protocol::MotionOpcode::stop;
  uint8_t bytes[93],kind=0;size_t n;assert(protocol::feature_wire::encodeRequest(stop,kind,bytes,sizeof(bytes),n));
  memcpy(bytes+1,RRV2_FLEET_TOKEN,32);typed(kind,commandSeq++,bytes,n);step(6);
  auto failed=status(operation.id);assert(failed.result.code==protocol::Code::failed&&!failed.result.completed_us);assertStopped();return 0;
 }
 parkedRead=parkedImu=false;step(6);
 if(scenario=="partial"){
  assert(outgoing.active_size==selected.size()&&outgoing.sent==1);
  sendLimit=10000;flush();assert(output.size()>=selectedAt+selected.size());
  assert(!memcmp(output.data()+selectedAt,selected.data(),selected.size()));
 }
 auto complete=status(operation.id);
 assert(complete.result.code==protocol::Code::ok&&complete.result.epoch==oldEpoch+1&&complete.phase==protocol::ResetPhase::complete);
 assert(complete.result.began_us&&complete.result.completed_us>=complete.result.began_us);assertStopped();
 const auto cutoff=complete.result.completed_us;
 app::refreshCapture();step(2);driverObservation();step(2);flush();
 bool completion=false,newState=false,newTof=false,newImu=false;
 for(const auto &f:frames()){
  if(f.kind==14&&f.payload[0]==131&&fleet::get(f.payload+1,8)==oldEpoch+1&&f.payload[9]==1)completion=true;
  if(f.version==2&&(f.kind==2||f.kind==3||f.kind==7)){
   const auto epoch=fleet::get(f.payload+56,8);
   if(completion){assert(epoch==oldEpoch+1&&fleet::get(f.payload+8,8)>cutoff);newState|=f.kind==2;newTof|=f.kind==3;newImu|=f.kind==7;}
  }
 }
 assert(completion&&newState&&newTof&&newImu);
 if(scenario=="duplicate"||scenario=="conflict"){
  if(scenario=="conflict")++operation.expected_epoch;
  request(operation);const auto repeat=latest(protocol::LifecycleKind::reset);
  assert(repeat.result.code==(scenario=="duplicate"?protocol::Code::ok:protocol::Code::conflict));
  assert(status().current_epoch==oldEpoch+1);
 }
 if(scenario=="eviction"){
  for(uint64_t i=2;i<=10;++i){auto next=reset(i);request(next);step(6);assert(status(next.id).result.code==protocol::Code::ok);}
  assert(status(operation.id).result.code==protocol::Code::not_ready);
  request(operation);assert(latest(protocol::LifecycleKind::reset).result.code==protocol::Code::stale);
 }
 if(scenario=="reconnect"||scenario=="repeated_identity"){
  const auto oldSession=guard.session;const auto oldConnection=connectionGeneration;
  fleetStopSession();output.clear();
  if(scenario=="repeated_identity"){guard.session=oldSession-1;forcedRandom=oldSession;}
  nowMs+=2000;poll();negotiate();
  assert(connectionGeneration!=oldConnection);
  if(scenario=="repeated_identity")assert(guard.session==oldSession);
  step(2);flush();assert(samples()==0);
  complete=status(operation.id);assert(complete.result.code==protocol::Code::ok&&complete.result.epoch==oldEpoch+1);
  app::refreshCapture();step(6);flush();assert(samples()>0);assertStopped();
 }
}
