#ifdef RRV2_AUTHORITY_IN_MAIN
  auto makeRequest=[&](const protocol::FeatureRequest &value) {
    uint8_t kind;size_t written;
    assert(protocol::feature_wire::encodeRequest(value,kind,payload,sizeof(payload),written));
    memcpy(payload+1,RRV2_FLEET_TOKEN,32);typed(kind,seq++,payload,written);
    for(unsigned i=0;i<8 && actionsPending;++i)poll();
  };
  if(std::string(argv[2])=="pregrant" || std::string(argv[2])=="subset3") {
    protocol::FeatureRequest stop={};stop.kind=protocol::RequestKind::motion;
    stop.motion.meta={{guard.id,bootId,guard.session},0};stop.motion.opcode=protocol::MotionOpcode::stop;
    const auto before=frames().size();const auto command=seq;makeRequest(stop);
    auto sent=frames();assert(sock>=0&&sent.size()==before+((testedFeatures&8)?2:1));
    assert(sent[before].kind==4&&fleet::get(sent[before].payload,4)==command&&sent[before].payload[4]==0);
    if(testedFeatures&8){assert(sent[before+1].kind==11&&sent[before+1].payload[1]==2);assert(fleet::get(sent[before+1].payload+61,8)==command);}
    assert(!control::motorPercent(true)&&!control::motorPercent(false));
    protocol::ResetBarrier barrier={};assert(control::beginReset(barrier).ok());
    assert(control::validateReset(barrier).ok()&&barrier.old_revision.config_epoch==1);
    assert(control::finishReset(barrier,active->revision).ok());return 0;
  }
  protocol::FeatureRequest acquire={};acquire.kind=protocol::RequestKind::authority;
  acquire.authority={{{guard.id,bootId,guard.session},0},protocol::AuthorityAction::acquire,77,0,1,300,hash};
  const uint32_t assigned=seq;makeRequest(acquire);
  protocol::Grant grant={};bool ack=false;
  for(auto &frame:frames())if(frame.version==2 && (frame.kind==4 || frame.kind==11)) {
    protocol::FeatureEvent event={};protocol::feature_wire::Scratch scratch;
    assert(protocol::feature_wire::decodeEvent(frame,acquire.authority.meta.identity,scratch,event)==protocol::Code::ok);
    if(event.kind==protocol::FeatureKind::command && event.command.meta.command_seq==assigned)ack=event.command.result==0;
    if(event.kind==protocol::FeatureKind::diagnostic && event.diagnostic.reason==9) {
      uint64_t values[18]={};for(size_t i=0;i<event.diagnostic.metric_count;++i)values[event.diagnostic.metrics[i].id]=event.diagnostic.metrics[i].bits;
      if(values[14]==assigned)grant={acquire.authority.meta.identity,values[11],values[12],values[13],active->revision};
    }
  }
  assert(ack&&protocol::valid(grant)&&grant.owner_id==77);
  nowMs+=101;poll();protocol::StateSample observed={};assert(control::captureState(observed));
  // Use a STATE actually sent by the policy, not a guessed acquisition number.
  uint64_t observedId=0;
  for(auto &frame:frames())if(frame.version==2&&frame.kind==2) {
    protocol::FeatureEvent event={};protocol::feature_wire::Scratch scratch;
    assert(protocol::feature_wire::decodeEvent(frame,grant.identity,scratch,event)==protocol::Code::ok);
    observedId=event.sample.stamp.acquisition_id;
  }
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
  control::configuration::LocalConfig localConfig={};assert(control::readLocalConfig(localConfig).ok());
  assert(safety_fixture::enable(localConfig,{guard.id,bootId},uint64_t(nowMs)*1000,1,1));
  control::serviceLocal(); // actual owner, not an internal Permit or safety stub
#endif
  protocol::FeatureRequest drive={};drive.kind=protocol::RequestKind::motion;
  drive.motion={{grant.identity,0},protocol::MotionOpcode::drive_speed,grant.owner_id,grant.epoch,1,observedId,hash,100,100,100,false};
  makeRequest(drive);assert(motorTick);motorTick(nullptr);
  assert(control::motorPercent(true)>0&&control::motorPercent(false)>0);
  protocol::ResetBarrier movingBarrier={};assert(control::beginReset(movingBarrier).code==protocol::Code::not_ready);
  std::string reason=argv[2];
  if(reason=="local")control::stopAllMotors();
  else if(reason=="usb") {control::stopAllMotors();fleetStopSession();}
  else if(reason=="ota") {assert(ArduinoOTA.start);ArduinoOTA.start();}
  else if(reason=="network")fleetStopSession();
  else if(reason=="watchdog") {nowMs+=101;motorTick(nullptr);}
  else if(reason=="typed") {
    protocol::FeatureRequest stop={};stop.kind=protocol::RequestKind::motion;
    stop.motion.meta={grant.identity,0};stop.motion.opcode=protocol::MotionOpcode::stop;makeRequest(stop);
  } else assert(false);
  assert(!control::motorPercent(true)&&!control::motorPercent(false));
  protocol::FeatureReplyBuffer late;
  assert(control::dispatchFeature(drive,late).ok());assert(late.count==1&&late.events[0].command.result);
  motorTick(nullptr);assert(!control::motorPercent(true)&&!control::motorPercent(false));
  assert(control::activeConfiguration()->revision.config_epoch==1);
  protocol::ResetBarrier barrier={};assert(control::beginReset(barrier).ok());
  assert(control::validateReset(barrier).ok());assert(control::finishReset(barrier,active->revision).ok());
  assert(control::validateReset(barrier).code==protocol::Code::stale);
#else
#include "control/arbiter.h"
#include <cassert>
using namespace protocol;
int main() {
 control::Arbiter a;Revision revision={1,2,{}};revision.active_hash.bytes[0]=3;
 AuthorityRequest acquire={{{1,9,10},1},AuthorityAction::acquire,7,0,1,100,revision.active_hash};
 assert(a.authority(acquire,1000,true).code==Code::not_ready);
 a.configure(revision,100,50);
 acquire.lease_ms=101;assert(a.authority(acquire,1000,true).code==Code::invalid);acquire.lease_ms=100;
 assert(a.authority(acquire,1000,false).code==Code::busy);
 a.observe(1,1000);assert(a.authority(acquire,1000,true).ok());auto grant=*a.grant();
 auto other=acquire;other.owner_id=8;assert(a.authority(other,1001,true).code==Code::busy);
 MotionRequest drive={acquire.meta,MotionOpcode::drive_speed,7,grant.epoch,1,1,revision.active_hash,100,100,100,false};
 uint16_t duration=0;
 assert(a.motion(drive,1002,duration).code==Code::not_ready); // pre-grant STATE fenced
 a.observe(2,1003);drive.observed_state_id=2;
 assert(a.motion(drive,1004,duration).ok()&&duration==99);
 auto stale=drive;stale.authority_epoch++;assert(a.motion(stale,1005,duration).code==Code::stale);
 stale=drive;stale.meta.identity.session_id++;assert(a.motion(stale,1005,duration).code==Code::stale);
 stale=drive;stale.config_epoch++;assert(a.motion(stale,1005,duration).code==Code::stale);
 stale=drive;stale.opcode=MotionOpcode::drive;assert(a.motion(stale,1005,duration).code==Code::unsupported);
 drive.lease_ms=101;assert(a.motion(drive,1005,duration).code==Code::invalid);drive.lease_ms=100;
 assert(a.motion(drive,51004,duration).code==Code::not_ready);
 a.stop();assert(!a.grant());assert(a.motion(drive,2000,duration).code==Code::stale);
 acquire.meta.identity.session_id=11;assert(a.authority(acquire,2000,true).ok());
 auto next=*a.grant();assert(next.epoch>grant.epoch);drive.meta=acquire.meta;drive.authority_epoch=next.epoch;
 assert(a.motion(drive,2001,duration).code==Code::not_ready); // previous session's young ID
 a.observe(3,2002);drive.observed_state_id=3;assert(a.motion(drive,2003,duration).ok());
 assert(!a.tick(next.expires_us-1));assert(a.tick(next.expires_us));assert(!a.grant());
 assert(a.motion(drive,next.expires_us,duration).code==Code::stale);
 a.configure({2,2,revision.active_hash},100,50);acquire.config_epoch=2;
 assert(a.authority(acquire,200000,true).ok());drive.config_epoch=2;drive.authority_epoch=a.grant()->epoch;
 assert(a.motion(drive,200001,duration).code==Code::not_ready); // revision observation fenced
 ResetBarrier barrier={};assert(a.begin_reset(false,barrier).code==Code::not_ready);
 assert(a.begin_reset(true,barrier).ok());assert(!a.grant());assert(a.validate_reset(barrier,true).ok());
 auto forged=barrier;forged.id++;assert(a.validate_reset(forged,true).code==Code::stale);
 assert(a.validate_reset(barrier,false).code==Code::not_ready);
 assert(a.authority(acquire,200002,true).code==Code::busy);
 assert(a.finish_reset(barrier,barrier.old_revision,true).ok());assert(a.validate_reset(barrier,true).code==Code::stale);
 ResetBarrier again={};assert(a.begin_reset(true,again).ok()&&again.id>barrier.id);
 a.stop();assert(a.validate_reset(again,true).code==Code::stale);
}

#endif
