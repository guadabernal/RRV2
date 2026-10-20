static std::vector<fleet_contract::Frame> stateFrames(){
 std::vector<fleet_contract::Frame> result;
 for(const auto &frame:frames())if(frame.version==2&&frame.kind==2)result.push_back(frame);
 return result;
}
static void codec(const fleet_contract::Frame &source){
 protocol::feature_wire::Scratch scratch;protocol::FeatureEvent event;
 assert(protocol::feature_wire::decodeEvent(source,identity(),scratch,event,true)==protocol::Code::ok);
 assert(event.kind==protocol::FeatureKind::pre_origin_state);
 fleet_contract::Frame refused;assert(policy.encode_event(event,refused).code==protocol::Code::unsupported);
 const auto &state=event.pre_origin_state;
 assert(state.acquisition_id==fleet::get(source.payload,8)&&state.acquired_us==fleet::get(source.payload+8,8));
 assert(state.serialized_ms==source.uptime_ms&&!state.received_ns.present&&state.payload.size==20);
 uint8_t encoded[109]={};size_t size=0;uint8_t kind=0;
 assert(protocol::feature_wire::encodeEvent(event,kind,encoded,sizeof(encoded),size)&&kind==2&&size==84);
 assert(!memcmp(encoded,source.payload,84));
 protocol::OwnedReplies owned;protocol::FeatureReplyBuffer input;
 assert(input.publish(&event,1)&&input.used_bytes==118&&owned.admit(input));
 assert(owned.view().events[0].pre_origin_state.payload.data!=state.payload.data);
 input.events[0].pre_origin_state.payload={encoded+64,20};
 assert(owned.admit(input));memset(encoded+64,0xff,20);
 assert(!memcmp(owned.view().events[0].pre_origin_state.payload.data,source.payload+64,20));
 input.events[0]=owned.view().events[0];assert(!owned.admit(input));
 assert(!memcmp(owned.view().events[0].pre_origin_state.payload.data,source.payload+64,20));
 input.events[0]=event;input.count=9;assert(!owned.admit(input));
 input.count=1;input.used_bytes=4097;assert(!owned.admit(input));
 assert(owned.view().count==1);owned.clear();assert(!owned.view().count);
 assert(!protocol::feature_wire::encodePreOriginState(state,encoded,83,size)&&size==0);
 protocol::Stamp invalid={};invalid.identity.kind=protocol::IdentityKind::connected;
 invalid.identity.connected=identity();invalid.stream={"state",5};invalid.acquisition_id=1;
 invalid.native_epoch={true,0};assert(!protocol::valid(invalid));
 protocol::SampleStamp stamp={state.acquisition_id,state.acquired_us,{},0};
 assert(!protocol::feature_wire::encodeMeasurement(2,state.payload,stamp,encoded,sizeof(encoded),size,true));
 auto frame=source;frame.payload=encoded;
 for(size_t at=16;at<64;++at){
  memcpy(encoded,source.payload,84);encoded[at]=1;
  const auto result=protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,true);
  if(at<56)assert(result==protocol::Code::invalid);
  else assert(result==protocol::Code::ok&&event.kind==protocol::FeatureKind::sample);
 }
 memcpy(encoded,source.payload,84);memset(encoded,0,8);
 assert(protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,true)==protocol::Code::invalid);
 memcpy(encoded,source.payload,84);encoded[72]=101;
 assert(protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,true)==protocol::Code::invalid);
 memcpy(encoded,source.payload,84);frame.kind=7;frame.size=109;memset(encoded+64,0,45);
 assert(protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,true)==protocol::Code::invalid);
 frame=source;frame.size=83;
 assert(protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,true)==protocol::Code::invalid);
 frame=source;
 assert(protocol::feature_wire::decodeEvent(frame,identity(),scratch,event,false)==protocol::Code::invalid);
 auto other=identity();++other.boot_id;
 assert(protocol::feature_wire::decodeEvent(source,other,scratch,event,true)==protocol::Code::invalid);
 uint8_t body[20]={};body[8]=25;body[9]=uint8_t(-30);
 protocol::PreOriginState golden={identity(),0x0807060504030201ULL,0x1817161514131211ULL,UINT32_MAX,{true,UINT64_MAX},{body,20}};
 assert(protocol::feature_wire::encodePreOriginState(golden,encoded,sizeof(encoded),size));
 for(unsigned i=0;i<8;++i){assert(encoded[i]==i+1);assert(encoded[i+8]==i+17);}
 for(unsigned i=16;i<64;++i)assert(encoded[i]==0);
 assert(!memcmp(encoded+64,body,20));
 fprintf(stdout,"golden payload=");for(size_t i=0;i<size;++i)fprintf(stdout,"%02x",encoded[i]);fprintf(stdout,"\n");
 fprintf(stdout,"sizes PreOriginState=%zu FeatureEvent=%zu FeatureReplyBuffer=%zu LifecycleHooks=%zu SessionPolicy=%zu NegotiatedState=%zu StateSample=%zu Owner=%zu\n",
  sizeof(protocol::PreOriginState),sizeof(protocol::FeatureEvent),sizeof(protocol::FeatureReplyBuffer),
  sizeof(protocol::LifecycleHooks),sizeof(protocol::SessionPolicy),sizeof(protocol::NegotiatedState),
  sizeof(protocol::StateSample),sizeof(control::lifecycle::Owner));
}
int main(int argc,char **argv){
 assert(argc==4);
 std::ifstream input(argv[1],std::ios::binary);
 const std::vector<uint8_t> doc((std::istreambuf_iterator<char>(input)),{});
 const std::string scenario=argv[2];
 if(scenario=="failed_recovery")flash["selected"]={0xff};
 app::setup();poll();fake::step();negotiate();
 step(12);flush();assert(samples()==0);
 if(scenario=="status"){
  protocol::LifecycleRequest time={};time.identity=identity();time.action=protocol::LifecycleAction::time;time.id=id(123);
  request(time);step(12);flush();assert(samples()==0);
  status(id(999));step(12);flush();assert(samples()==0);
 }
 const auto unconfigured=status();
 assert(unconfigured.current_epoch==0&&unconfigured.phase==protocol::ResetPhase::failed);
 assert(unconfigured.result.code==protocol::Code::not_ready);
 if(scenario=="failed_recovery"){
  step(12);flush();assert(samples()==0&&!control::preOriginAvailable());
  protocol::StateSample sample;assert(!control::captureState(sample));assertStopped();return 0;
 }
 step(12);flush();
 const auto initial=stateFrames();
 if(initial.empty())fprintf(stderr,"missing STATE available=%d admitted=%d broker=%u phase=%u code=%u epoch=%llu\n",
  control::preOriginAvailable(),control::lifecycle::owner().preOriginAdmitted(),sensors::capture::broker().proof(),
  unsigned(control::lifecycle::owner().phase_),unsigned(control::lifecycle::owner().current_.code),
  (unsigned long long)control::lifecycle::owner().epoch());
 assert(!initial.empty());
 uint64_t last=0;
 for(const auto &frame:initial){
  assert(frame.size==84&&fleet::get(frame.payload,8)>last);
  last=fleet::get(frame.payload,8);
  assert(fleet::get(frame.payload+8,8)>0);
  for(size_t i=16;i<64;++i)assert(frame.payload[i]==0);
  assert(frame.payload[72]==0&&frame.payload[73]==0);
 }
 assert(samples()==initial.size());
 assertStopped();
 fprintf(stdout,"pre_origin state_count=%zu last_acquisition=%llu epoch=0 payload=84\n",initial.size(),(unsigned long long)last);
 if(scenario=="codec"){codec(initial.back());return 0;}
 if(scenario=="moving"){
  control::driveBoth(25,-30,200);assert(control::motorPercent(true)==25&&control::motorPercent(false)==-30);
  nowMs+=51;app::refreshCapture();poll();flush();const auto moving=stateFrames().back();
  assert(int8_t(moving.payload[72])==25&&int8_t(moving.payload[73])==-30);
  uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);typed(5,commandSeq++,stop,sizeof(stop));
  assertStopped();nowMs+=51;app::refreshCapture();poll();flush();
  const auto stopped=stateFrames().back();assert(!stopped.payload[72]&&!stopped.payload[73]);return 0;
 }
 if(scenario=="reconnect"||scenario=="repeated_identity"){
  const auto old=identity();const auto connection=connectionGeneration;
  fleetStopSession();output.clear();
  if(scenario=="repeated_identity"){guard.session=old.session_id-1;forcedRandom=old.session_id;}
  nowMs+=2000;poll();negotiate();assert(connectionGeneration!=connection);
  if(scenario=="repeated_identity")assert(identity().session_id==old.session_id);
  step(12);flush();assert(samples()==0);status();step(12);flush();
  const auto fresh=stateFrames();assert(!fresh.empty()&&fleet::get(fresh.back().payload,8)>last);return 0;
 }
 if(scenario=="state_exhausted"||scenario=="failed_zero"||scenario=="malformed_revision"){
  const auto count=stateFrames().size();
  if(scenario=="state_exhausted")exhaustState();
  else if(scenario=="failed_zero")control::lifecycle::owner().failed();
  else control::lifecycle::owner().current_.revision.active_hash.bytes[31]=1;
  step(12);flush();assert(stateFrames().size()==count);assertStopped();return 0;
 }
 if(scenario=="queue_pressure"){
  flush();sendLimit=0;
  uint8_t ack[5]={};fleet_contract::Frame frame;
  frame.version=2;frame.kind=4;frame.robot_id=guard.id;frame.boot_id=bootId;frame.session_id=guard.session;
  frame.payload=ack;frame.size=sizeof(ack);size_t dropped=0;
  while(outgoing.push(frame,0,dropped)){}
  const auto count=stateFrames().size();step(12);
  assert(outgoing.bytes()<=fleet_tx::kBytes&&outgoing.records()<=fleet_tx::kRecords&&stateFrames().size()==count);
  uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);
  fleet_contract::Frame command=frame;command.kind=5;command.seq=commandSeq++;command.payload=stop;command.size=sizeof(stop);
  uint8_t bytes[127];size_t n;assert(fleet_contract::encode(command,bytes,sizeof(bytes),n));
  incoming.insert(incoming.end(),bytes,bytes+n);poll();assertStopped();
  assert(sock<0);return 0;
 }
 std::vector<uint8_t> selected;size_t selectedAt=0;uint64_t pendingId=0;
 if(scenario=="pending_config"||scenario=="selected_config"||scenario=="partial_config"){
  flush();nowMs+=51;app::refreshCapture();sendLimit=scenario=="partial_config"?1:0;
  if(scenario=="pending_config"){
   uint8_t ack[5]={};assert(queue(fleet::ACK,ack,sizeof(ack)));poll();
   assert(outgoing.active_size&&outgoing.active[3]==fleet::ACK);
   protocol::StateSample captured;assert(control::captureState(captured));pendingId=captured.stamp.acquisition_id;
   uint8_t body[20]={};fleet::put(body,uint32_t(captured.encoder_left),4);fleet::put(body+4,uint32_t(captured.encoder_right),4);
   body[8]=int8_t(captured.pwm_left);body[9]=int8_t(captured.pwm_right);
   measurement(fleet::STATE,body,sizeof(body),&captured.stamp,sensors::capture::begin().serial);
   assert(outgoing.records()>=2);
  }else{
   lastFlushAt=nowMs;flushNow=false;poll();
   selectedAt=output.size();nowMs+=30;poll();
   assert(outgoing.active_size&&outgoing.sent==(scenario=="partial_config"?1u:0u));
   selected.assign(outgoing.active,outgoing.active+outgoing.active_size);
   if(outgoing.sent)selected[0]=output[selectedAt];
  }
  sendLimit=0;
 }
 activate(doc);step(12);
 if(!selected.empty()){
  assert(outgoing.active_size==selected.size());
  sendLimit=10000;flush();
  assert(!memcmp(output.data()+selectedAt,selected.data(),selected.size()));
 }else if(scenario=="pending_config"){
  sendLimit=10000;flush();
  for(const auto &frame:stateFrames())assert(fleet::get(frame.payload,8)!=pendingId);
 }
 const auto configured=status();
 assert(configured.current_epoch==1&&configured.phase==protocol::ResetPhase::complete);
 app::refreshCapture();step(12);driverObservation();step(2);flush();
 bool found=false,complete=false;
 for(const auto &frame:frames()){
  if(frame.kind==14){
   protocol::LifecycleEvent evidence;
   assert(protocol::lifecycle_wire::decodeEvent({frame.payload,frame.size},identity(),evidence));
   if((evidence.kind==protocol::LifecycleKind::epoch||evidence.kind==protocol::LifecycleKind::status)&&
      evidence.current_epoch==1&&evidence.phase==protocol::ResetPhase::complete){
    assert(evidence.result.epoch==1&&evidence.result.code==protocol::Code::ok&&
      evidence.result.completed_us==configured.result.completed_us);complete=true;
   }
  }
  if(frame.version!=2||frame.kind!=2)continue;
  if(!fleet::get(frame.payload+56,8)){assert(!complete);continue;}
  found=true;assert(complete&&fleet::get(frame.payload+56,8)==1);
  assert(fleet::get(frame.payload,8)>last&&fleet::get(frame.payload+8,8)>configured.result.completed_us);
 }
 assert(found);assertStopped();
 fprintf(stdout,"configured epoch=1 complete cutoff=%llu\n",(unsigned long long)configured.result.completed_us);
 if(scenario=="pending_reset"||scenario=="failed_reset"){
  parkedRead=true;nowMs+=10;fake::step();auto operation=reset(1);request(operation);
  auto pending=latest(protocol::LifecycleKind::reset);assert(pending.result.code==protocol::Code::busy&&pending.result.epoch==2);
  const auto count=stateFrames().size();step(12);flush();assert(stateFrames().size()==count);
  if(scenario=="failed_reset"){
   uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);typed(5,commandSeq++,stop,sizeof(stop));
   parkedRead=false;step(12);const auto failed=status(operation.id);
   assert(failed.current_epoch==2&&failed.phase==protocol::ResetPhase::failed);
   step(12);flush();assert(stateFrames().size()==count);assertStopped();
  }
  parkedRead=false;
 }
 return 0;
}
