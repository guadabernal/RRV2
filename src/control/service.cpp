#include "control/service.h"
#include "control/config_validation.h"
#include "control/config_storage.h"
#include "control/motors.h"
#include "board_config.h"
#include <Arduino.h>
#include <esp_timer.h>
#include <esp_partition.h>
#include <new>
#include <type_traits>
#include <initializer_list>
namespace control {
namespace {
using namespace configuration;
static_assert(sizeof(Engine)+sizeof(NvsStorage)+sizeof(DocumentValidation)+kValidationBudget+4096<=kInternalBudget, "configuration total memory budget");
NvsStorage storage;
struct MotorPublication : Publication {
  bool enter() override { return enterConfiguration(); }
  bool publish(const Snapshot *snapshot) override { return publishConfiguration(snapshot); }
  void leave() override { leaveConfiguration(); }
} publication;
std::aligned_storage<sizeof(DocumentValidation),alignof(DocumentValidation)>::type validationMemory;
std::aligned_storage<sizeof(Engine),alignof(Engine)>::type engineMemory;
Engine *engine = nullptr;
bool recovered = false;
uint64_t acquisition = 0;
char pinRevision[32], layoutRevision[32];
uint32_t hashWord(uint32_t hash,uint32_t value) {
  for(unsigned i=0;i<4;++i){hash=(hash^(value&255))*16777619u;value>>=8;}return hash;
}
Build build() {
  const uint32_t pins[]={PIN_R_PWM,PIN_R_DIR,PIN_L_PWM,PIN_L_DIR,PIN_R_ENC_A,PIN_R_ENC_B,PIN_L_ENC_A,PIN_L_ENC_B,
    I2C1_SDA_PIN,I2C1_SCL_PIN,I2C2_SDA_PIN,I2C2_SCL_PIN,TOF_COUNT,
#ifdef RRV2_BOARD_CAM
    TOF_LPN_PIN,
#if CAMERA_OV
    CAM_XCLK_PIN,CAM_SIOD_PIN,CAM_SIOC_PIN,CAM_Y9_PIN,CAM_Y8_PIN,CAM_Y7_PIN,CAM_Y6_PIN,CAM_Y5_PIN,
    CAM_Y4_PIN,CAM_Y3_PIN,CAM_Y2_PIN,CAM_VSYNC_PIN,CAM_HREF_PIN,CAM_PCLK_PIN,
#endif
#else
    TOF_SEL_A_PIN,TOF_SEL_B_PIN,
#ifndef RRV2_IMU_WT901
    IMU_SCK_PIN,IMU_MISO_PIN,IMU_MOSI_PIN,IMU_CS_PIN,IMU_INT_PIN,IMU_RST_PIN,
#endif
#endif
  };
  uint32_t pinHash=2166136261u;for(auto pin:pins)pinHash=hashWord(pinHash,pin);
  snprintf(pinRevision,sizeof(pinRevision),"pins-v1-%08lx",(unsigned long)pinHash);
  uint32_t layoutHash=2166136261u;
  for(const char *name:{"nvs","otadata","app0","app1","spiffs","coredump"}) {
    const esp_partition_t *p=esp_partition_find_first(ESP_PARTITION_TYPE_ANY,ESP_PARTITION_SUBTYPE_ANY,name);
    layoutHash=hashWord(layoutHash,p?p->address:UINT32_MAX);layoutHash=hashWord(layoutHash,p?p->size:UINT32_MAX);
  }
  snprintf(layoutRevision,sizeof(layoutRevision),"layout-v1-%08lx",(unsigned long)layoutHash);
#ifdef RRV2_BOARD_CAM
  const char *variant=CAMERA_OV?"rrv2_cam":"rrv2_cam_nocam";
  return {variant,"rrv2-control-v1",pinRevision,layoutRevision,"none",CAMERA_OV?"ov3660":"none",
    ESP.getFlashChipSize(),ESP.getPsramSize(),65536,1048576};
#else
#ifdef RRV2_IMU_WT901
  const char *variant="rrv2_wt901",*imu="wt901";
#else
  const char *variant="rrv2",*imu="bno085";
#endif
  return {variant,"rrv2-control-v1",pinRevision,layoutRevision,imu,"none",ESP.getFlashChipSize(),ESP.getPsramSize(),65536,0};
#endif
}
void stopped() { if(engine)engine->stop(); }
} // namespace
void bindFeatureEmitter(FeatureEmitter) {
  if(engine)return;
  auto *validation=new(&validationMemory) DocumentValidation(build());
  engine=new(&engineMemory) Engine(ESP.getEfuseMac(),storage,*validation,publication);
  bindConfigurationStop(stopped);
  recovered=storage.begin() && engine->recover();
  if(!recovered)inhibitConfigurationMotion();
  // Failed NVS recovery does not erase storage or pretend a revision is active.
  // Configuration requests fail closed; legacy defaults are unchanged when no
  // configuration has ever been durably selected.
}
protocol::Result dispatchFeature(const protocol::FeatureRequest &request, protocol::FeatureReplyBuffer &out) {
  if(request.kind!=protocol::RequestKind::config)return {protocol::Code::unsupported};
  if(!engine || !recovered)return {protocol::Code::not_ready};
  return engine->request(request.config,out);
}
const configuration::Snapshot *activeConfiguration() { return engine?engine->active():nullptr; }
bool readRevision(protocol::Revision &out) {
  const auto *snapshot=activeConfiguration();if(!snapshot)return false;out=snapshot->revision;return true;
}
bool readPolicyConfig(protocol::PolicyConfig &out) {
  const auto *snapshot=activeConfiguration();if(!snapshot)return false;
  out={snapshot->robot_id,snapshot->revision,protocol::ConfigReadiness::active,snapshot->values.connect_timeout_ms};return true;
}
bool captureState(protocol::StateSample &out) {
  if(!engine || !recovered || acquisition==UINT64_MAX)return false;
  const auto *snapshot=activeConfiguration();
  protocol::StateSample sample={};
  if(!captureMotorState(sample))return false;
  sample.stamp={++acquisition,uint64_t(esp_timer_get_time()),snapshot?snapshot->revision:protocol::Revision{}};
  out=sample;return true;
}
} // namespace control
