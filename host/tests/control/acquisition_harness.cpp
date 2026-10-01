// Included after the actual sensor source and the shared SDK collaborator.
int main(int argc,char **argv){
 assert(argc==2);std::string scenario=argv[1];
 if(scenario!="snapshot"&&scenario!="capacity"&&scenario!="commands"&&scenario!="queue"&&scenario!="contention"&&scenario!="ids")return legacy_main(argc,argv);
 start();uint32_t elapsed=0;::acquire(elapsed);
 using namespace sensors;
 uint8_t backing[kSnapshotCapacity]={};SensorSnapshot out;out.storage=backing;out.capacity=sizeof(backing);
 assert(snapshot(out)&&out.sample_count==3&&out.health_count==4&&out.configuration_generation);
 if(scenario=="snapshot"){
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
 }
}
