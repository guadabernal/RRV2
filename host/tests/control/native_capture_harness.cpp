extern void suspendDriverPoll(),exhaustDriver(),seedWrap(),exhaustTof();
static void parkedDriver(void*){driverObservation();}
static void negotiate(){
 legacy(0,1);legacy(2,2);legacy(6,3);poll();
 auto initial=frames();fleet_contract::Offer selected;
 assert(fleet_contract::decodeOffer(initial.back().payload,initial.back().size,selected));
 uint8_t offer[20];assert(fleet_contract::encodeOffer(selected,offer,sizeof(offer)));typed(8,4,offer,sizeof(offer));
 assert(policy.version()==2&&!deferred);
}
static void activate(const std::vector<uint8_t>&doc,bool apply=true){
 protocol::Hash hash={};control::configuration::DocumentValidation validator({});assert(validator.digest(doc.data(),doc.size(),hash));
 protocol::ConfigRequest request={};request.meta={{guard.id,bootId,guard.session},0};static uint64_t transaction=0;request.transaction_id=++transaction;
 uint8_t payload[4096];size_t n;static uint32_t seq=5;
 auto sendRequest=[&](){assert(protocol::config_wire::encodeRequest(request,payload,sizeof(payload),n));memcpy(payload+9,RRV2_FLEET_TOKEN,32);typed(9,seq++,payload,n);};
 request.action=protocol::ConfigAction::begin;request.total_bytes=doc.size();request.schema_version=1;request.hash=hash;sendRequest();
 request.action=protocol::ConfigAction::chunk;request.total_bytes=request.schema_version=0;request.hash={};
 for(size_t offset=0;offset<doc.size();offset+=4051){request.offset=offset;request.data={doc.data()+offset,std::min(size_t(4051),doc.size()-offset)};sendRequest();}
 request.action=protocol::ConfigAction::commit;request.offset=0;request.data={};request.hash=hash;sendRequest();
 assert(control::activeConfiguration());if(!apply)return;
 control::configuration::LocalConfig config;assert(control::readLocalConfig(config).ok());
 protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());
 sensors::ConfigSnapshot snapshot;snapshot.local=config;
 assert(sensors::configure(snapshot,barrier).code==protocol::Code::busy);fake::step(2);
 assert(sensors::configure(snapshot,barrier).ok());assert(control::finishReset(barrier,config.revision).ok());
}
static size_t measurements(){size_t count=0;for(auto&f:frames())if(f.kind==3||f.kind==7)++count;return count;}
static void flush(){nowMs+=30;poll();}
int main(int argc,char**argv){
 assert(argc==4);std::ifstream in(argv[1],std::ios::binary);std::vector<uint8_t>doc((std::istreambuf_iterator<char>(in)),{});
 std::string scenario=argv[2];app::setup();poll();fake::step();
 uint32_t profile=0;sensors::acquire(profile);nowMs+=10;fake::step();
 if(scenario=="legacy"){
  legacy(0,1);sensors::acquire(profile);flush();assert(measurements()==3);
  for(auto&f:frames())if(f.kind==3){assert(f.version==1&&f.payload[0]<3&&f.payload[1]==1&&f.payload[2]==1);}return 0;
 }
 negotiate();
 const auto missing=fleetDeliveryStats().invalid_metadata;sensors::acquire(profile);assert(fleetDeliveryStats().invalid_metadata==missing+3);
 activate(doc);app::loop();
 assert(sensors::capture::begin().serial);
 if(scenario=="preconfiguration"){
  const auto before=measurements();sensors::acquire(profile);flush();assert(measurements()==before);
 }
 if(scenario=="wrap")seedWrap();
 nowMs+=10;driverObservation();fake::step();
 uint8_t storage[sensors::kSnapshotCapacity];sensors::SensorSnapshot snapshot;snapshot.storage=storage;snapshot.capacity=sizeof(storage);
 assert(sensors::snapshot(snapshot));assert(snapshot.sample_count==4);
 uint64_t ids[3]={},times[3]={};for(size_t i=0;i<snapshot.sample_count;++i){const auto&s=snapshot.samples[i];if(s.kind==sensors::SampleKind::tof){ids[s.sensor_id]=s.acquisition_id;times[s.sensor_id]=s.acquired_us;assert(s.ticket.serial);}}
 const size_t previous=measurements();const auto invalid=fleetDeliveryStats().invalid_metadata;
 if(scenario=="selection_failure"){
  nowMs+=51;poll();assert(!outgoing.bytes());
  sensors::pollImu();sensors::acquire(profile);
  const auto bytes=outgoing.bytes(),records=outgoing.records();const auto sequence=txSeq;
  failOnSeal=true;assert(outgoing.activateFrame(policy,sequence+1,millis())==fleet_tx::Selection::invalid);
  assert(outgoing.bytes()==bytes&&outgoing.records()==records&&!outgoing.active_size&&!outgoing.sent&&!outgoing.replay_to);
  assert(txSeq==sequence&&std::all_of(outgoing.active,outgoing.active+sizeof(outgoing.active),[](uint8_t value){return !value;}));
  failOnSeal=false;const auto before=measurements();flush();assert(measurements()==before+4);return 0;
 }
 if(scenario=="selection_retirement"){
  nowMs+=51;poll();assert(!outgoing.bytes());
  const auto oldMeasurements=measurements();const auto oldSequence=txSeq;
  const auto before=fleetDeliveryStats();
  sensors::pollImu();sensors::acquire(profile);assert(outgoing.records()==4&&!outgoing.active_size);
  retireOnSeal=true;flush();assert(!retireOnSeal);
  assert(measurements()==oldMeasurements);
  assert(!outgoing.bytes()&&!outgoing.records()&&!outgoing.active_size&&!outgoing.sent&&!outgoing.replay_to);
  assert(std::all_of(outgoing.active,outgoing.active+sizeof(outgoing.active),[](uint8_t value){return !value;}));
  assert(txSeq==oldSequence&&fleetDeliveryStats().invalid_metadata==before.invalid_metadata+4);
  assert(fleetDeliveryStats().capacity==before.capacity&&fleetDeliveryStats().coalesced==before.coalesced);
  uint8_t stop[93]={fleet::STOP};memcpy(stop+1,RRV2_FLEET_TOKEN,32);typed(fleet::COMMAND,100,stop,sizeof(stop));
  assert(sock>=0&&frames().back().kind==fleet::ACK&&frames().back().seq==retiredSequence);
  app::refreshCapture();assert(sensors::capture::begin().serial);
  nowMs+=30;driverObservation();fake::step();sensors::pollImu();sensors::acquire(profile);flush();
  assert(measurements()==oldMeasurements+4);return 0;
 }
 if(scenario=="pending_reset"){
  sensors::pollImu();sensors::acquire(profile);assert(outgoing.records()>=4);assert(!outgoing.active_size);
  protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());flush();
  assert(measurements()==previous&&fleetDeliveryStats().invalid_metadata==invalid+4);return 0;
 }
 if(scenario=="active_config"||scenario=="selected_config"||scenario=="configuration"){
  std::ifstream replacement(argv[3],std::ios::binary);std::vector<uint8_t> changed((std::istreambuf_iterator<char>(replacement)),{});
  std::vector<uint8_t> active;size_t oldBytes=output.size();
  if(scenario=="active_config"||scenario=="selected_config"){
   nowMs+=51;poll();assert(!outgoing.bytes());oldBytes=output.size();
   sensors::pollImu();sensors::acquire(profile);sendLimit=scenario=="active_config"?1:0;flush();assert(outgoing.active_size&&outgoing.sent==(scenario=="active_config"?1u:0u));
   active.assign(outgoing.active,outgoing.active+outgoing.active_size);if(outgoing.sent)active[0]=output[oldBytes];sendLimit=0;
  }else {parkedRead=true;nowMs+=10;fake::step();}
  activate(changed,false);protocol::Revision revision;assert(control::readRevision(revision)&&revision.config_epoch==2);
  app::refreshCapture();assert(!sensors::capture::begin().serial);
  if(scenario=="active_config"||scenario=="selected_config"){
   assert(outgoing.active_size==active.size()&&outgoing.sent==(scenario=="active_config"?1u:0u));sendLimit=10000;flush();
   assert(output.size()>oldBytes+active.size());assert(!memcmp(output.data()+oldBytes,active.data(),active.size()));
   auto all=frames();bool oldSeen=false,resultSeen=false;for(auto&f:all){if(f.kind==7||f.kind==3)oldSeen=true;if(f.kind==9){protocol::ConfigResult result;assert(protocol::config_wire::decodeResult(f,{guard.id,bootId,guard.session},result)==protocol::Code::ok);if(result.revision.config_epoch==2){assert(oldSeen&&result.result==0);resultSeen=true;}}}
   assert(resultSeen);assert(fleetDeliveryStats().invalid_metadata>=invalid+3);
  }else {parkedRead=false;fake::step();sensors::pollImu();sensors::acquire(profile);flush();assert(measurements()==previous&&fleetDeliveryStats().invalid_metadata>invalid);}
  return 0;
 }
 if(scenario=="parked_reconnect"){
  parkedRead=true;nowMs+=10;fake::step();const auto old=guard.session;fleetStopSession();output.clear();guard.session=old-1;forcedRandom=old;nowMs+=2000;poll();negotiate();app::refreshCapture();
  parkedRead=false;fake::step();sensors::acquire(profile);flush();assert(fleetDeliveryStats().invalid_metadata>invalid);return 0;
 }
 if(scenario=="replacement")usb::replacement=true;
 if(scenario=="exhausted"){
  sensors::pollImu();sensors::acquire(profile);flush();const size_t first=frames().size();
  exhaustTof();exhaustDriver();nowMs+=30;driverObservation();fake::step();sensors::pollImu();sensors::acquire(profile);flush();
  auto later=frames();for(size_t i=first;i<later.size();++i){assert(later[i].kind!=7);if(later[i].kind==3)assert(later[i].payload[56]!=0);}return 0;
 }
 if(scenario=="reset"||scenario=="parked"||scenario=="parked_imu"){
  if(scenario=="parked"){parkedRead=true;nowMs+=10;fake::step();}
  if(scenario=="parked_imu"){parkedImu=true;TaskHandle_t task;assert(xTaskCreatePinnedToCore(parkedDriver,"capture-test",4096,nullptr,1,&task,1)==pdPASS);fake::step();}
  protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());assert(!sensors::capture::begin().serial);
  protocol::Revision revision;assert(control::readRevision(revision));assert(control::finishReset(barrier,revision).ok());
  app::refreshCapture();assert(sensors::capture::begin().serial);
  if(scenario=="parked"){parkedRead=false;fake::step();}
  if(scenario=="parked_imu"){parkedImu=false;fake::step(2);}
  sensors::pollImu();sensors::acquire(profile);flush();
  assert(fleetDeliveryStats().invalid_metadata>invalid);
  if(scenario=="reset")assert(measurements()==previous);
  return 0;
 }
 if(scenario=="reconnect"||scenario=="disconnected"){
  driverObservation();const auto old=guard.session;fleetStopSession();
  if(scenario=="disconnected"){nowMs+=20;driverObservation();fake::step();}
  output.clear();guard.session=old-1;forcedRandom=old;nowMs+=2000;poll();
  assert(guard.session==old);negotiate();app::refreshCapture();suspendDriverPoll();if(scenario=="reconnect")fake::step();sensors::pollImu();sensors::acquire(profile);flush();
  assert(fleetDeliveryStats().invalid_metadata>invalid);return 0;
 }
 sensors::pollImu();sensors::acquire(profile);flush();assert(measurements()>=previous+4);
 bool seen[3]={},imuSeen=false;
 for(auto&f:frames())if(f.kind==3||f.kind==7){
  assert(f.version==2&&fleet::get(f.payload+16,4)==1);
  if(f.kind==3){const auto sensor=f.payload[56];assert(sensor<3);assert(fleet::get(f.payload,8)==ids[sensor]);assert(fleet::get(f.payload+8,8)==times[sensor]);seen[sensor]=true;}
  else {assert(fleet::get(f.payload,8)>0&&fleet::get(f.payload+8,8)>0);imuSeen=true;}
 }
 assert(seen[0]&&seen[1]&&seen[2]&&imuSeen);
 if(scenario=="wrap"){
  nowMs+=10;fake::step();sensors::acquire(profile);flush();bool wrapped=false;
  for(auto&f:frames())if(f.kind==3&&f.payload[56]==0&&fleet::get(f.payload,8)==ids[0]+1){assert(fleet::get(f.payload+59,4)==0);wrapped=true;}
  assert(wrapped);
 }
 const auto rejected=fleetDeliveryStats().invalid_metadata;uint8_t bytes[22]={};fleetSendTof(0,bytes,sizeof(bytes));assert(fleetDeliveryStats().invalid_metadata==rejected+1);
}
