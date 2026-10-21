"""Retained source evidence across the actual TAG worker boundary."""
import json
import subprocess

import pytest

from test_native_capture import ROOT, build_composed, load


HOOK = r'''
namespace app {
bool boundaryArmed=false;
void retentionBoundary(){
 if(!boundaryArmed)return;boundaryArmed=false;
 protocol::Revision revision;uint64_t generation=0;
 assert(sensors::captureConfiguration(revision,generation));
 const auto serial=sensors::retention::fence().get();fake::step();
 sensors::SensorSnapshot snapshot;assert(sensors::snapshotHealth(snapshot));
 assert(snapshot.configuration_generation==generation+1&&!snapshot.revision.present);
 assert(!sensors::captureConfiguration(revision,generation));
 assert(sensors::retention::fence().get()!=serial);
}
}
'''

CASE = r'''
 if(scenario=="retention_ordinary"||scenario=="retention_boundary"){
  auto &owner=sensors::retention::owner();assert(owner.enabled());
  uint8_t storage[sensors::kSnapshotCapacity];sensors::SensorSnapshot snapshot;
  snapshot.storage=storage;snapshot.capacity=sizeof(storage);
  auto sample=[&](){assert(sensors::snapshot(snapshot));for(size_t i=0;i<snapshot.sample_count;++i)
    if(snapshot.samples[i].kind==sensors::SampleKind::tof&&snapshot.samples[i].sensor_id==0)
      return snapshot.samples[i];assert(false);return sensors::SensorSample{};};
  static uint64_t target=0,targetTime=0,acquired=0,summaryCount=0,summarySerial=0;
  static protocol::ReplaySource source={};
  static bool found=false,lost=false;
  auto collect=[&](const sensors::SensorSample &sample){target=sample.acquisition_id;targetTime=sample.acquired_us;
   found=lost=false;summaryCount=summarySerial=0;
   auto emit=[](const protocol::FeatureEvent &event)->protocol::Submit{
    if(event.kind==protocol::FeatureKind::replay_observation){const auto &v=event.replay_observation;
     if(v.source.kind==3&&v.source.sensor==0&&v.acquisition_id==target){
      assert(v.source.robot==identity().robot_id&&v.source.boot==identity().boot_id);source=v.source;acquired=v.acquired_us;found=true;}}
    if(event.kind==protocol::FeatureKind::replay_gap){const auto &v=event.replay_gap;
     if(v.source.kind==3&&v.source.sensor==0){
      assert(v.source.robot==identity().robot_id&&v.source.boot==identity().boot_id);
      if(v.reason==5&&v.flags==8){
       assert(!summarySerial&&!v.first&&!v.last&&!v.first_us&&!v.last_us&&!v.source.flags&&
        !v.source.generation&&!v.source.native_epoch&&protocol::unconfigured(v.source.revision));
       summaryCount=v.count;summarySerial=v.serial;
      }
     }
     if(v.source.kind==3&&v.source.sensor==0&&(v.flags&48)==48&&v.first<=target&&target<=v.last&&
        v.first_us<=targetTime&&targetTime<=v.last_us){
      assert(!v.source.flags&&!v.source.generation&&!v.source.native_epoch&&protocol::unconfigured(v.source.revision)&&v.count);
      printf("loss first=%llu last=%llu first_us=%llu last_us=%llu count=%llu flags=%u\n",(unsigned long long)v.first,(unsigned long long)v.last,(unsigned long long)v.first_us,(unsigned long long)v.last_us,(unsigned long long)v.count,unsigned(v.flags));lost=true;}}
    return {true,0,0,{false,protocol::Code::invalid}};
   };
   static uint64_t connection=1000;++connection;
   for(unsigned i=0;i<64;++i)if(!owner.offer(identity(),connection,emit))break;
  };
  auto before=sample();const auto generation=snapshot.configuration_generation;
  protocol::Revision revision;uint64_t configured=0;
  assert(snapshot.revision.present&&sensors::captureConfiguration(revision,configured)&&configured==generation);
  collect(before);assert(found&&source.flags==7&&source.generation==generation&&acquired==before.acquired_us);
  const auto priorLoss=summaryCount,priorSerial=summarySerial;
  printf("configured id=%llu acquired_us=%llu generation=%llu flags=%u\n",(unsigned long long)before.acquisition_id,(unsigned long long)acquired,(unsigned long long)source.generation,unsigned(source.flags));fflush(stdout);
  assert(sensors::submitUsbCommand("TAG","boundary").ok());
  assert(sensors::captureConfiguration(revision,configured)&&configured==generation);
  if(scenario=="retention_boundary"){app::boundaryArmed=true;app::refreshRetention();assert(!app::boundaryArmed);}
  else fake::step();
  assert(!sensors::captureConfiguration(revision,configured));
  assert(sensors::snapshot(snapshot)&&snapshot.configuration_generation==generation+1&&!snapshot.revision.present);
  usb::SensorCommandReply reply;assert(sensors::takeUsbReply(reply)&&reply.success);
  const auto boundary=uint64_t(nowMs)*1000;
  auto boundarySample=sample();assert(boundarySample.acquisition_id==before.acquisition_id+1&&boundarySample.acquired_us==boundary);
  collect(boundarySample);const bool boundaryRetained=found;
  assert(!found||(acquired==boundarySample.acquired_us&&!source.flags&&!source.generation&&!source.native_epoch&&protocol::unconfigured(source.revision)));
  printf("boundary_sample id=%llu acquired_us=%llu retained=%d\n",(unsigned long long)boundarySample.acquisition_id,(unsigned long long)boundarySample.acquired_us,int(found));fflush(stdout);
  if(scenario=="retention_ordinary")app::refreshRetention();
  nowMs+=10;driverObservation();fake::step();auto after=sample();
  assert(after.acquisition_id==boundarySample.acquisition_id+1&&after.acquired_us>boundary);
  collect(after);
  if(!found&&!lost){
   assert(!boundaryRetained&&priorSerial&&summarySerial>priorSerial&&priorLoss<=UINT64_MAX-2&&summaryCount==priorLoss+2);
   printf("counted_loss before_serial=%llu after_serial=%llu before_count=%llu after_count=%llu\n",(unsigned long long)priorSerial,(unsigned long long)summarySerial,(unsigned long long)priorLoss,(unsigned long long)summaryCount);
  }
  assert(!found||acquired==after.acquired_us);
  printf("after_boundary id=%llu acquired_us=%llu actual_generation=%llu revision_present=%d retained=%d flags=%u generation=%llu boundary_us=%llu\n",(unsigned long long)after.acquisition_id,(unsigned long long)after.acquired_us,(unsigned long long)snapshot.configuration_generation,int(snapshot.revision.present),int(found),found?unsigned(source.flags):0,found?(unsigned long long)source.generation:0,(unsigned long long)boundary);fflush(stdout);
  assert(!found||(!source.flags&&!source.generation&&!source.native_epoch&&protocol::unconfigured(source.revision)));
  if(scenario=="retention_ordinary")assert(found);
  app::refreshRetention();nowMs+=10;driverObservation();fake::step();auto refreshed=sample();
  collect(refreshed);
  assert(found&&acquired==refreshed.acquired_us&&!source.flags&&!source.generation&&!source.native_epoch&&protocol::unconfigured(source.revision));
  printf("unknown_refresh id=%llu acquired_us=%llu flags=%u\n",(unsigned long long)refreshed.acquisition_id,(unsigned long long)acquired,unsigned(source.flags));
  fake::tasks().clear();assert(fake::tasks().empty());printf("tasks=0\n");return 0;
 }
'''


@pytest.fixture(scope='module')
def retention_native(tmp_path_factory):
    generated = tmp_path_factory.mktemp('retention-runtime')
    runtime = (ROOT / 'src/app/runtime.cpp').read_text()
    runtime = runtime.replace('#include "runtime.h"', f'#include "{ROOT / "src/app/runtime.h"}"', 1)
    assert runtime.count('  owner.publish(') == 1
    runtime = runtime.replace('  owner.publish(', '  retentionBoundary();\n  owner.publish(', 1)
    runtime = runtime.replace('namespace app {', 'namespace app {\nvoid retentionBoundary();', 1)
    runtime_path = generated / 'runtime.cpp'
    runtime_path.write_text(runtime)
    harness = (ROOT / 'host/tests/control/native_lifecycle_harness.cpp').read_text()
    assert harness.count(' auto operation=reset(1);') == 1
    harness = HOOK + harness.replace(' auto operation=reset(1);', CASE + ' auto operation=reset(1);')
    native = build_composed('wt901', 2, tmp_path_factory, lifecycle=True,
                            runtime_source=runtime_path, harness_source=harness)
    document = json.loads(native[1].read_text())
    document['policy']['memory']['observation_buffer_bytes'] = 24576
    configuration = load('retention_configuration', 'host/tests/control/test_config_activation.py')
    native[1].write_bytes(configuration.canonical_bytes(document))
    return native


@pytest.mark.parametrize('scenario', ['retention_ordinary', 'retention_boundary'])
def test_actual_retention_source_boundary(retention_native, scenario):
    binary, configuration, _ = retention_native
    result = subprocess.run([str(binary), str(configuration), scenario,
                             str(configuration.with_name('replacement.json'))],
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
    print(result.stdout)
