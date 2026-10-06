// Included after the actual sensor source and the shared SDK collaborator.
int main(int argc,char **argv){
 assert(argc==2);std::string scenario=argv[1];
 for(const char *name:{"demand","power","busy_power","wake_failure","acquisition","partial","recovery","upload_timeout","imu"})if(scenario==name)return legacy_main(argc,argv);
 start();uint32_t elapsed=0;::acquire(elapsed);
 using namespace sensors;
 uint8_t backing[kSnapshotCapacity]={};SensorSnapshot out;out.storage=backing;out.capacity=sizeof(backing);
 assert(snapshot(out)&&out.sample_count==3&&out.health_count==4&&out.configuration_generation);
 if(scenario=="health_only"){
  static_assert(kSampleCapacity==4096,"public capacity retained");
  static_assert(sizeof(slots[0].bytes)==kFrameRawMax,"producer-sized slot");
  memset(backing,0xA5,sizeof(backing));out.capacity=1;
  assert(snapshotHealth(out)&&out.sample_count==0&&out.health_count==4&&out.configuration_generation);
  for(auto byte:backing)assert(byte==0xA5);
  nowMs+=501;assert(snapshotHealth(out)&&out.health[0].state==SensorState::stale);
  auto saved=out;publicationLock.test_and_set();assert(!snapshotHealth(out)&&memcmp(&saved,&out,sizeof(out))==0);publicationLock.clear();
  out.storage=nullptr;out.capacity=0;assert(snapshotHealth(out)&&out.sample_count==0);
 }else if(scenario=="snapshot"){
  assert(!out.revision.present);for(size_t i=0;i<out.sample_count;++i){auto &s=out.samples[i];assert(s.acquisition_id==1&&s.acquired_us==100000&&!s.stamp.present);assert(s.payload.data>=backing&&s.payload.data+s.payload.size<=backing+sizeof(backing));}
  uint8_t second[kSnapshotCapacity];SensorSnapshot other;other.storage=second;other.capacity=sizeof(second);assert(snapshot(other));
  auto saved=backing[0];second[0]^=255;assert(backing[0]==saved);nowMs+=2;::acquire(elapsed);assert(out.samples[0].acquisition_id==1);
 }else if(scenario=="capacity"){
  memset(backing,0xA5,sizeof(backing));out.capacity=1;SensorSnapshot old=out;
  assert(!snapshot(out)&&memcmp(&old,&out,sizeof(out))==0);for(auto b:backing)assert(b==0xA5);
  out.storage=nullptr;assert(!snapshot(out));
 }else if(scenario=="commands"){
  char arg[]="7";assert(submitUsbCommand("FREQ",arg).ok());arg[0]='8';
  assert(configuration().freq_hz==10);usb::SensorCommandReply reply;assert(!takeUsbReply(reply));
  ownerStep();assert(takeUsbReply(reply)&&reply.ordinal==1&&reply.success&&!strcmp(reply.text,"ACK FREQ 7"));assert(configuration().freq_hz==7);
  assert(snapshot(out)&&out.configuration_generation>1);assert(submitUsbCommand("INTEG","8").ok());ownerStep();assert(takeUsbReply(reply)&&!reply.success);
 }else if(scenario=="queue"){
  for(unsigned i=0;i<4;++i)assert(submitUsbCommand("TAG","x").ok());assert(submitUsbCommand("START",nullptr).code==protocol::Code::full);
  ownerStep();assert(submitUsbCommand("START",nullptr).code==protocol::Code::full);
  usb::SensorCommandReply r;for(unsigned i=1;i<=4;++i)assert(takeUsbReply(r)&&r.ordinal==i&&r.success);assert(!takeUsbReply(r));
 }else if(scenario=="contention"){
  SensorSnapshot old=out;auto byte=backing[0];assert(!publicationLock.test_and_set());
  assert(!snapshot(out)&&memcmp(&old,&out,sizeof(out))==0&&backing[0]==byte);publicationLock.clear();assert(snapshot(out));
 }else if(scenario=="ids"){
  acquisitionIds[0]=UINT64_MAX-1;wireSeq[0]=UINT32_MAX;nowMs+=2;::acquire(elapsed);assert(snapshot(out));
  for(size_t i=0;i<out.sample_count;++i)if(out.samples[i].sensor_id==0&&out.samples[i].kind==SampleKind::tof)assert(out.samples[i].acquisition_id==UINT64_MAX);
  nowMs+=2;::acquire(elapsed);assert(snapshot(out));assert(acquisitionIds[0]==UINT64_MAX);assert(slots[0].health.state==SensorState::failed);
 }else if(scenario=="led_boundary"){
  sensorFleetFake->sensor[0].ready=false;events.clear();capturedLedDuty=73;nowMs+=2;::acquire(elapsed);
  assert(!has("led"));assert(snapshot(out));for(auto &v:slots)if(v.size&&v.sample.sensor_id){assert(v.bytes[13]==0&&v.bytes[14]==73&&v.bytes[15]==0);}
  sensorFleetFake->sensor[0].ready=true;sensorFleetFake->sensor[0].readOk=false;events.clear();nowMs+=2;::acquire(elapsed);assert(!has("led"));
  sensorFleetFake->sensor[0].readOk=true;capturedLedDuty=99;events.clear();nowMs+=2;sensors::acquire(elapsed);ownerStep();
  assert(std::count(events.begin(),events.end(),"led")==1);assert(slots[0].bytes[13]==1&&slots[0].bytes[14]==99&&slots[0].bytes[15]==1);
  capturedLedDuty=13;sensors::acquire(elapsed);assert(samples.back()[14]==99);
 }else if(scenario=="imu_boundary"){
  imuOnline=true;imu::Sample old;old.acquisition_id=1;old.acquired_us=nowMs*1000;old.seq=1;imuSamples.push_back(old);
  assert(submitUsbCommand("TAG","boundary").ok());ownerStep();assert(slots[3].size==0);usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&reply.success);
  nowMs+=2;old.acquired_us=nowMs*1000;old.acquisition_id=2;old.seq=2;imuSamples.push_back(old);ownerStep();assert(slots[3].sample.acquisition_id==2);
  old.acquisition_id=3;imuSamples.push_back(old);assert(requestRecovery(0).accepted);nowMs+=2;ownerStep();
  // Recovery retires all prior observations; already queued or later-drained old time is not new proof.
  old.acquisition_id=4;imuSamples.push_back(old);ownerStep();assert(slots[3].size==0);
  nowMs+=2;old.acquired_us=nowMs*1000;old.acquisition_id=5;imuSamples.push_back(old);ownerStep();assert(slots[3].sample.acquisition_id==5);
 }else if(scenario=="readback"||scenario=="setter_failure"){
  const auto before=out.configuration_generation;
  if(scenario=="readback")invalidReadback=true;else failSetter=true;
  assert(submitUsbCommand("FREQ","7").ok());ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&!reply.success);
  assert(!online()&&appliedRate.load()==0);assert(snapshot(out)&&out.sample_count==0&&out.configuration_generation>before);
  assert(out.health[0].state==SensorState::failed);invalidReadback=false;failSetter=false;
  assert(requestRecovery(0).accepted);ownerStep();assert(online());nowMs+=2;::acquire(elapsed);assert(snapshot(out)&&out.sample_count==3);
 }else if(scenario=="delayed_read"){
  nowMs+=2;pauseReads=true;sensors::acquire(elapsed);fake::step();assert(fake::tasks().size()==1);
  // The real task is parked inside the fake SDK call, not destroyed/restarted.
  for(unsigned n=0;n<50;++n){uint8_t other[kSnapshotCapacity];SensorSnapshot v;v.storage=other;v.capacity=sizeof(other);assert(snapshot(v));assert(v.samples[0].acquisition_id==out.samples[0].acquisition_id);sensors::serviceSensorPower();}
  assert(submitUsbCommand("TAG","pending").ok());usb::SensorCommandReply reply;assert(!takeUsbReply(reply));
  nowMs+=30;pauseReads=false;ownerStep();assert(takeUsbReply(reply)&&reply.success);assert(fake::tasks().size()==1&&!has("delete"));
 }else if(scenario=="delayed_config"){
  // Real owner is suspended inside the SDK getter, not a publication lock.
  pauseConfig=true;assert(submitUsbCommand("FREQ","7").ok());fake::step();
  SensorSnapshot saved=out;assert(!snapshot(out)&&memcmp(&out,&saved,sizeof(out))==0);usb::SensorCommandReply reply;assert(!takeUsbReply(reply));
  pauseConfig=false;ownerStep();assert(takeUsbReply(reply)&&reply.success);assert(snapshot(out));
 }else if(scenario=="delayed_recovery"){
  pauseRecovery=true;assert(requestRecovery(0).accepted);fake::step();SensorSnapshot saved=out;auto byte=backing[0];
  assert(!snapshot(out)&&memcmp(&out,&saved,sizeof(out))==0&&byte==backing[0]);sensors::serviceSensorPower();sensors::acquire(elapsed);assert(!online());
  assert(fake::tasks().size()==1&&!has("delete"));pauseRecovery=false;ownerStep();assert(online()&&snapshot(out));
 }else if(scenario=="generation_limit"){
  generation=UINT64_MAX;auto old=slots[0].sample.acquisition_id;assert(submitUsbCommand("FREQ","7").ok());ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&!reply.success);assert(generation==UINT64_MAX&&slots[0].sample.acquisition_id==old);
  unsigned count=assignments;assert(requestRecovery(0).accepted);ownerStep();assert(assignments==count&&!online());
 }else if(scenario=="ordinal_limit"){
  nextOrdinal=UINT64_MAX;assert(submitUsbCommand("TAG","last").ok());assert(submitUsbCommand("TAG","no").code==protocol::Code::closed);ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&reply.ordinal==UINT64_MAX&&reply.success);assert(!takeUsbReply(reply));assert(submitUsbCommand("TAG","no").code==protocol::Code::closed);
 }else if(scenario=="clock"){
  uint8_t value=123;auto id=acquisitionIds[0];auto at=lastSampleUs[0];publishSample(0,&value,1,9,at-1);assert(acquisitionIds[0]==id&&slots[0].size>1);publishSample(0,&value,1,9,0);assert(acquisitionIds[0]==id);
  nowMs+=2;readDelay=7;::acquire(elapsed);assert(slots[0].sample.acquired_us==uint64_t(nowMs)*1000);assert(slots[0].sample.acquired_us>at);
 }else if(scenario=="health"){
  nowMs+=501;assert(snapshot(out)&&out.health[0].state==SensorState::stale);assert(slots[0].health.state==SensorState::ready);
  failures[0]=UINT32_MAX;losses[0]=UINT32_MAX;sensorFleetFake->sensor[0].readOk=false;::acquire(elapsed);assert(snapshot(out)&&out.health[0].failures==UINT32_MAX&&out.health[0].state==SensorState::failed);
  sensorFleetFake->sensor[0].readOk=true;nowMs+=2;::acquire(elapsed);assert(slots[0].sample.coalesced==UINT32_MAX&&slots[0].health.state==SensorState::ready);
 }else if(scenario=="ttl"){
  Serial.open=false;const uint64_t at=nowMs*1000;assert(setDemand({1,DemandKind::mapping,at+10000,10}).ok());sensors::serviceSensorPower();ownerStep();
  // No further main-loop pump is necessary for the copied finite deadline to expire.
  nowMs+=11;ownerStep();nowMs+=999;ownerStep();assert(!has("sleep:0"));++nowMs;ownerStep();assert(has("sleep:0"));
 }else if(scenario=="command_validation"){
  assert(submitUsbCommand(nullptr,nullptr).code==protocol::Code::invalid);assert(submitUsbCommand("UNKNOWN",nullptr).code==protocol::Code::unsupported);
  char longArg[98];memset(longArg,'x',97);longArg[97]=0;assert(submitUsbCommand("TAG",longArg).code==protocol::Code::invalid);
  assert(submitUsbCommand("FREQ","bad").ok());ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&!reply.success&&online());
  assert(submitUsbCommand("IMURST","LOW").ok());ownerStep();assert(takeUsbReply(reply)&&reply.success&&has("hold:0"));
 }else if(scenario=="recovery_ids"){
  uint64_t id=slots[0].sample.acquisition_id,gen=generation;assert(requestRecovery(0).accepted);assert(requestRecovery(0).accepted);ownerStep();assert(assignments==2&&generation>gen);
  nowMs+=2;::acquire(elapsed);assert(slots[0].sample.acquisition_id>id);
 }else if(scenario=="readers"){
  std::atomic<unsigned> successes(0);std::vector<std::thread> readers;
  for(unsigned r=0;r<8;++r)readers.emplace_back([&]{uint8_t data[kSnapshotCapacity];SensorSnapshot v;v.storage=data;v.capacity=sizeof(data);
   for(unsigned j=0;j<500;++j)if(snapshot(v)){assert(v.sample_count==3&&v.samples[0].acquisition_id==1);data[0]^=255;++successes;}});
  for(auto &thread:readers)thread.join();assert(successes>0);assert(snapshot(out)&&backing[0]==1);
 }else if(scenario=="idle_config"){
  Serial.open=false;::power();nowMs+=1000;::power();assert(!sensorsActive&&has("sleep:0"));events.clear();
  assert(submitUsbCommand("FREQ","7").ok());ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&reply.success);
  assert(!sensorsActive&&!ranging[0]&&has("sleep:0"));nowMs+=2;ownerStep();assert(!has("read:0"));
 }else if(scenario=="imu_rejected"||scenario=="imu_pending_boundary"){
  imuOnline=true;nowMs+=2;imu::Sample value;value.seq=101;value.acquisition_id=101;value.acquired_us=nowMs*1000;value.q[0]=0.25f;
  imuSamples.push_back(value);ownerStep();assert(imuPending.load());
  if(scenario=="imu_pending_boundary"){
   assert(submitUsbCommand("TAG","retire").ok());ownerStep();assert(!imuPending.load()&&slots[3].size==0);
   events.clear();sensors::pollImu();assert(!has("imu:101"));
  }else{
   sensors::pollImu();assert(lastImu().acquisition_id==101);const uint64_t at=value.acquired_us;
   for(unsigned kind=0;kind<4;++kind){value.seq=102;value.q[0]=99;value.acquisition_id=102;value.acquired_us=at;
    if(kind==0)value.acquired_us=0;else if(kind==1)value.acquisition_id=0;else if(kind==2)value.acquisition_id=101;else value.acquired_us=at-1;
    imuSamples.push_back(value);events.clear();::pollImu();assert(!has("imu:102")&&lastImu().q[0]==0.25f&&slots[3].sample.acquisition_id==101);
   }
  }
 }else if(scenario=="wake_rate"){
  Serial.open=false;::power();nowMs+=1000;::power();for(auto &driver:sensorFleetFake->sensor)driver.startOk=false;
  Serial.open=true;::power();assert(!online()&&appliedRate.load()==0);
  assert(setDemand({1,DemandKind::mapping,uint64_t(nowMs)*1000+100000,1}).code==protocol::Code::invalid);
 }else if(scenario=="deferred_recovery"){
  updating=true;sensors::serviceSensorPower();ownerStep();unsigned before=assignments;
  assert(requestRecovery(0).accepted);assert(requestRecovery(0).accepted);ownerStep();assert(assignments==before&&recoveryRequested.load());
  updating=false;sensors::serviceSensorPower();ownerStep();assert(assignments==before+1&&!recoveryRequested.load());ownerStep();assert(assignments==before+1);
 }else if(scenario=="tags"){
  assert(submitUsbCommand("TAG","CaseSensitive").ok());assert(submitUsbCommand("FREQ","7").ok());ownerStep();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&reply.success);assert(takeUsbReply(reply)&&reply.success);
  nowMs+=2;::acquire(elapsed);for(unsigned i=0;i<tofm::N;++i){assert(slots[i].bytes[21]==13&&!memcmp(slots[i].bytes+22,"CaseSensitive",13));assert(slots[i].bytes[20]==(i==0?7:10));}
  assert(submitUsbCommand("TAG",nullptr).ok());ownerStep();assert(takeUsbReply(reply)&&reply.success);nowMs+=2;::acquire(elapsed);for(unsigned i=0;i<tofm::N;++i)assert(slots[i].bytes[21]==0);
 }else if(scenario=="malformed_command"){
  const auto oldGeneration=generation;for(const char *args:{"a\nB","a\rB","\n","\r"})assert(submitUsbCommand("TAG",args).code==protocol::Code::invalid);
  ownerStep();usb::SensorCommandReply reply;assert(!takeUsbReply(reply)&&nextOrdinal==1&&commandCount==0&&generation==oldGeneration&&cfg.tag_len==0);
  assert(submitUsbCommand("TAG","clean").ok());ownerStep();assert(takeUsbReply(reply)&&reply.ordinal==1&&reply.success&&!strcmp(reply.text,"ACK TAG clean"));
 }else if(scenario=="applied_rates"){
  auxFrequency=7;assert(requestRecovery(0).accepted);ownerStep();assert(online()&&configuredRates[0]==10&&configuredRates[1]==7&&appliedRate.load()==7);
  const uint64_t at=uint64_t(nowMs)*1000;assert(setDemand({1,DemandKind::mapping,at+100000,8}).code==protocol::Code::invalid);assert(setDemand({1,DemandKind::mapping,at+100000,7}).ok());
  nowMs+=2;::acquire(elapsed);assert(slots[0].bytes[20]==10&&slots[1].bytes[20]==7);
 }else assert(false);
}
