#include "liveness_support.cpp"

std::vector<fleet_contract::Frame> decoded() {
  std::vector<fleet_contract::Frame> frames;
  for(size_t at=0;at<fake::outgoing.size();) {
    const auto*p=fake::outgoing.data()+at;
    assert(fake::outgoing.size()-at>=26);
    const size_t n=(p[2]==1?26:34)+fleet::get(p+4,2);
    assert(at+n<=fake::outgoing.size());
    fleet_contract::Frame f;assert(fleet_contract::decode(p,n,f,true));
    if(!frames.empty()) assert(f.seq==frames.back().seq+1);
    frames.push_back(f);at+=n;
  }
  return frames;
}
void drain() {
  fake::sendLimit=20000;
  for(int i=0;i<20 && outgoing.bytes();++i) {advance(25);poll();}
  assert(!outgoing.bytes());
}
void ready() {start();welcome();drain();fake::outgoing.clear();fake::sendLimit=0;}
void telemetry(uint8_t kind,uint32_t id,uint8_t sensor=0) {
  uint8_t bytes[200]={};bytes[0]=sensor;fleet::put(bytes+1,id,4);
  assert(queue(fleet::Type(kind),bytes,sizeof(bytes)));
}
protocol::Result stateCapture(protocol::StateSample &out) {
  static uint64_t id=0;out={};out.stamp.acquisition_id=++id;out.stamp.acquired_us=nowUs;
  out.stamp.revision.config_epoch=1;out.stamp.revision.calibration_revision=1;out.stamp.revision.active_hash.bytes[0]=1;
  return {protocol::Code::ok};
}
bool typedPolicy(protocol::SessionPolicy &p) {
  protocol::PolicyOptions options;options.mode=protocol::NegotiationMode::prefer_v2;options.supported=1;
  return p.configure(options,fake::state);
}
void typedReady() {
  protocol::FeatureHooks hooks;hooks.read_config=config;hooks.capture_state=stateCapture;
  fleetBegin(drive,stop,nullptr,nullptr,hooks,typedPolicy);poll();welcome();
  auto raw=command(6,2);fleet_contract::Offer offer;offer.min_version=offer.max_version=2;offer.supported=1;
  assert(fleet_contract::encodeOffer(offer,raw.data()+59,20));feed(raw);poll();poll();
  raw=v2(8,3);assert(fleet_contract::encodeOffer(offer,raw.data()+34,20));feed(raw);poll();poll();
  assert(sessionMode==protocol::Mode::active);drain();fake::outgoing.clear();fake::sendLimit=0;
}
int main(int argc,char**argv) {
  static_assert(RRV2_NETWORK_TX_QUEUE_VERSION==1,"actual queue contract declaration");
  static_assert(sizeof(outgoing)+sizeof(tx)<=20000,"fixed queue storage including metadata");
  static_assert(sizeof(diagnostics::Log)<=1040,"bounded replay formatter");
  assert(argc==2);const std::string mode=argv[1];
  if(mode=="typed-gaps" || mode=="metadata") typedReady(); else ready();
  if(mode=="imu-batch") {
    const auto before=fleetDeliveryStats();
    for(int i=0;i<3;++i)telemetry(fleet::IMU,i);
    assert(outgoing.records()==3 && fleetDeliveryStats().coalesced==before.coalesced);
    drain();auto frames=decoded();unsigned imu=0;
    for(auto &frame:frames)if(frame.kind==fleet::IMU)assert(fleet::get(frame.payload+1,4)==imu++);
    assert(imu==3);
  } else if(mode=="imu-pressure") {
    for(int i=0;i<100;++i){telemetry(fleet::IMU,i);assert(outgoing.bytes()<=fleet_tx::kBytes-fleet_tx::kControlBytes);}
    assert(fleetDeliveryStats().coalesced>0 && fleetDeliveryStats().capacity==0);
    feed(command(fleet::STOP,2));poll();drain();auto frames=decoded();assert(frames.front().kind==fleet::ACK);
    bool latest=false;for(auto &frame:frames)if(frame.kind==fleet::IMU&&fleet::get(frame.payload+1,4)==99)latest=true;assert(latest);
  } else if(mode=="metadata") {
    const auto before=fleetDeliveryStats();const auto events=diagnostics::snapshot().retained_events;
    fleetSetCapability(FLEET_CAP_IMU,true);
    float q[4]={},v[3]={};fleetSendImu(42,q,v,v,0);
    const auto after=fleetDeliveryStats();assert(after.invalid_metadata==before.invalid_metadata+1);
    assert(after.capacity==before.capacity && after.coalesced==before.coalesced && outgoing.records()==0);
    assert(diagnostics::snapshot().retained_events==events);
  } else if(mode=="sustained") {
    diagnostics::record(diagnostics::Detail::receive_error,3,8,ECONNRESET);
    fake::sendLimit=80;
    for(int i=0;i<160;++i) {
      for(int sensor=0;sensor<3;++sensor) telemetry(fleet::TOF,i,uint8_t(sensor));
      telemetry(fleet::IMU,i);advance(25);
      if(i%20==0) feed(command(fleet::STOP,uint32_t(i/20+2)));
      poll();assert(sock>=0 && outgoing.bytes()<=fleet_tx::kBytes && outgoing.records()<=fleet_tx::kRecords);
    }
    // Producers have not stopped: a completed LOG prefix must already exist.
    size_t logs=0,acks=0;
    for(size_t at=0;at+26<=fake::outgoing.size();) {
      const auto*p=fake::outgoing.data()+at;size_t n=26+fleet::get(p+4,2);
      if(at+n>fake::outgoing.size())break;
      if(p[3]==fleet::LOG)++logs;if(p[3]==fleet::ACK)++acks;at+=n;
    }
    assert(logs>=2 && acks>=6 && diagnosticCursor>0);drain();decoded();
  } else if(mode=="rejected-replacement") {
    telemetry(fleet::STATE,123);
    uint8_t tooLarge[fleet::MAX_PAYLOAD]={};
    assert(!queue(fleet::STATE,tooLarge,sizeof(tooLarge)));
    assert(outgoing.records()==1);drain();auto frames=decoded();
    assert(frames.front().kind==fleet::STATE && fleet::get(frames.front().payload+1,4)==123);
  } else if(mode=="control-full") {
    uint8_t ack[5]={};size_t admitted=0;
    while(sock>=0 && admitted<100) {if(queue(fleet::ACK,ack,5))++admitted;}
    assert(admitted==fleet_tx::kRecords && sock<0 && !outgoing.records() && !fake::drives);
  } else if(mode=="partial") {
    telemetry(fleet::TOF,1);fake::sendLimit=7;advance(25);poll();
    assert(outgoing.sent==7);const uint32_t sequence=txSeq;
    const size_t size=outgoing.active_size;std::vector<uint8_t> tail(outgoing.active+7,outgoing.active+size);
    fake::sendLimit=0;for(int i=2;i<20;++i) telemetry(fleet::TOF,i);
    feed(command(fleet::STOP,2));poll();
    assert(txSeq==sequence && outgoing.sent==7 && std::equal(tail.begin(),tail.end(),outgoing.active+7));
    drain();auto frames=decoded();assert(frames.size()>=3);
    assert(frames[0].kind==fleet::TOF && fleet::get(frames[0].payload+1,4)==1);
    assert(frames[1].kind==fleet::ACK && fleet::get(frames[1].payload,4)==2);
    bool latest=false;for(auto&f:frames)if(f.kind==fleet::TOF&&fleet::get(f.payload+1,4)==19)latest=true;
    assert(latest);
  } else if(mode=="pressure") {
    for(int i=0;i<100;++i) {telemetry(fleet::TOF,i,uint8_t(i));assert(outgoing.bytes()<=fleet_tx::kBytes-fleet_tx::kControlBytes);assert(outgoing.records()<=fleet_tx::kRecords-fleet_tx::kControlRecords);}
    const auto drops=fleetDroppedFrames();assert(drops>0);
    feed(command(fleet::STOP,2));poll();assert(sock>=0 && (outgoing.urgent() || outgoing.active[3]==fleet::ACK));
    drain();auto frames=decoded();assert(frames.front().kind==fleet::ACK);
    assert(fleet::get(frames.front().payload,4)==2 && fake::drives==0);
  } else if(mode=="state" || mode=="typed-gaps") {
    for(int i=0;i<10;++i) {advance(50);poll();assert(sock>=0 && outgoing.records()<=4);}
    assert(fleetDroppedFrames()>=8);drain();auto frames=decoded();
    std::vector<uint64_t> ids;
    for(auto&f:frames)if(f.kind==fleet::STATE)ids.push_back(mode=="typed-gaps"?fleet::get(f.payload,8):f.uptime_ms);
    assert(ids.size()>=2 && ids.size()<=3);
    if(mode=="typed-gaps") assert(ids.back()-ids.front()>=8);
  } else if(mode=="reconnect") {
    telemetry(fleet::TOF,123);fake::sendLimit=3;advance(25);poll();assert(outgoing.sent);
    const auto oldSession=guard.session;fleetStopSession();
    assert(outgoing.records()==0 && outgoing.bytes()==0 && txSize==0 && txSent==0);
    assert(std::all_of(tx,tx+sizeof(tx),[](uint8_t x){return !x;}));
    assert(std::all_of(outgoing.active,outgoing.active+sizeof(outgoing.active),[](uint8_t x){return !x;}));
    fake::outgoing.clear();fake::sendLimit=20000;advance(retryAt-nowMs);poll();welcome();drain();
    assert(guard.session!=oldSession && fake::drives==0);
    for(auto&f:decoded())assert(f.session_id==guard.session && f.kind!=fleet::TOF);
  } else if(mode=="valid-reserved") {
    uint8_t ack[5]={};fleet::put(ack,0x12345678,4);
    fleet_contract::Frame f;f.version=1;f.kind=fleet::ACK;f.robot_id=guard.id;
    f.session_id=guard.session;f.seq=txSeq+1;f.uptime_ms=42;f.payload=ack;f.size=5;
    std::vector<uint8_t> expected(31);size_t size=0;
    assert(fleet_contract::encode(f,expected.data(),expected.size(),size));
    assert(queueFrame(f));memset(ack,0xff,sizeof(ack));
    telemetry(fleet::TOF,999);advance(200);fake::sendLimit=3;poll();
    assert(outgoing.sent==3 && txSeq==f.seq);
    fake::sendLimit=0;advance(25);poll();assert(txSeq==f.seq);
    drain();auto frames=decoded();assert(frames.front().seq==f.seq && frames.front().uptime_ms==42);
    assert(std::equal(expected.begin(),expected.end(),fake::outgoing.begin()));
  } else if(mode=="diagnostic-bounds") {
    diagnostics::Event e={};e.identity.kind=protocol::IdentityKind::connected;
    e.identity.connected={guard.id,bootId,777};e.occurred_us=UINT64_MAX;
    e.received_ns={true,UINT64_MAX};e.utc_ns={true,UINT64_MAX};
    e.sdk_code=INT32_MIN;e.reset_reason={true,INT32_MIN};e.metric_count=16;
    for(size_t i=0;i<16;++i)e.metrics[i]={uint16_t(i+1),i%2?uint64_t(INT64_MAX):uint64_t(INT64_MIN)};
    for(size_t i=10;i<=12;++i)e.metrics[i].bits=UINT64_MAX;
    e.metrics[15].bits=e.source;
    assert(diagnostics::emit(e));
    fake::sendLimit=20000;for(int i=0;i<16;++i){advance(250);poll();}
    bool found=false;
    for(auto&f:decoded())if(f.kind==fleet::LOG) {
      assert(f.size<diagnostics::kLogBytes);
      std::string text(reinterpret_cast<const char*>(f.payload),f.size);
      if(text.find("session=777 ")==std::string::npos)continue;
      found=true;assert(text.find("1:-9223372036854775808,2:9223372036854775807")!=std::string::npos);
      assert(text.find("11:18446744073709551615,12:18446744073709551615,13:18446744073709551615")!=std::string::npos);
      assert(text.find("received_ns=18446744073709551615 utc_ns=18446744073709551615")!=std::string::npos);
      assert(text.find("code=-2147483648 reset=-2147483648")!=std::string::npos);
    }
    assert(found);
  } else if(mode=="reserved-sequence") {
    uint8_t ack[5]={};fleet_contract::Frame f;f.version=1;f.kind=fleet::ACK;f.robot_id=guard.id;f.session_id=guard.session;f.seq=txSeq+99;f.payload=ack;f.size=5;
    assert(queueFrame(f));fake::sendLimit=20000;poll();assert(sock<0 && fake::outgoing.empty());
  } else {
    const auto historical=guard.session;
    diagnostics::record(diagnostics::Detail::receive_error,3,8,ECONNRESET);
    if(mode=="overflow")for(int i=0;i<40;++i)diagnostics::record(diagnostics::Detail::socket_error,3,8,EAGAIN);
    if(mode=="replay" || mode=="overflow") {
      fleetStopSession();fake::sendLimit=20000;advance(retryAt-nowMs);poll();fake::outgoing.clear();welcome();drain();
    }
    if(mode=="slow-replay") {
      advance(250);poll();assert(outgoing.diagnostic());
      const auto before=diagnostics::snapshot();const auto drops=fleetDroppedFrames();
      for(int i=0;i<10;++i){advance(100);poll();}
      const auto after=diagnostics::snapshot();
      // STATE coalescing increments the aggregate without queue-full events; replay itself
      // never generates queue-drop events or allocates another replay record.
      assert(after.dropped-before.dropped==fleetDroppedFrames()-drops);
      assert(outgoing.records()<=3);feed(command(fleet::STOP,2));poll();drain();
      bool ack=false;for(auto&f:decoded())if(f.kind==fleet::ACK)ack=true;assert(ack);
    }
    fake::sendLimit=20000;
    for(int i=0;i<24;++i){advance(250);poll();}
    bool event=false,loss=false,original=false;
    for(auto&f:decoded())if(f.kind==fleet::LOG) {
      const std::string line(reinterpret_cast<const char*>(f.payload),f.size);
      assert(line.find(RRV2_FLEET_TOKEN)==std::string::npos);
      if(line.find("RRD1 event")==0) {event=true;assert(line.find(" source=")!=std::string::npos && line.find(" metrics=")!=std::string::npos);}
      if(line.find("RRD1 loss")==0) {loss=true;assert(line.find("session=0")!=std::string::npos);}
      if(line.find("session="+std::to_string(historical)+" ")!=std::string::npos)original=true;
    }
    assert(event);if(mode=="overflow")assert(loss);if(mode=="replay")assert(original && guard.session!=historical);
  }
}
