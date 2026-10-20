#include "control/build_facts.h"
#include "board_config.h"
#include <Arduino.h>
#include <esp_partition.h>
#include <initializer_list>
#include <cstdio>

#ifdef RRV2_BUILD_DESCRIPTOR
#include "rrv2_build_generated.h"
#else
#define RRV2_BUILD_FLASH_BYTES 0
#define RRV2_BUILD_FLASH_MODE ""
#define RRV2_BUILD_FLASH_FREQUENCY ""
#define RRV2_BUILD_FLASH_SIZE ""
#define RRV2_BUILD_MEMORY_TYPE ""
#define RRV2_BUILD_PARTITION_DIGEST {0}
#endif
#ifdef __XTENSA__
#define BUILD_SECTION __attribute__((used, section(".rodata.rrv2_build")))
#else
#define BUILD_SECTION __attribute__((used))
#endif
#ifndef RRV2_PROTOCOL_MODE
#define RRV2_PROTOCOL_MODE 0
#endif

#ifdef RRV2_BOARD_CAM
#if CAMERA_OV
#define BUILD_VARIANT "rrv2_cam"
#define BUILD_CAMERA "ov3660"
#else
#define BUILD_VARIANT "rrv2_cam_nocam"
#define BUILD_CAMERA "none"
#endif
#define BUILD_IMU "none"
#define BUILD_PSRAM_BUDGET 1048576
#else
#ifdef RRV2_IMU_WT901
#define BUILD_VARIANT "rrv2_wt901"
#define BUILD_IMU "wt901"
#else
#define BUILD_VARIANT "rrv2"
#define BUILD_IMU "bno085"
#endif
#define BUILD_CAMERA "none"
#define BUILD_PSRAM_BUDGET 0
#endif
#if defined(TOF_TOPOLOGY_DECODER)
#define BUILD_TOPOLOGY "decoder"
#elif defined(TOF_TOPOLOGY_ONE_LPN)
#define BUILD_TOPOLOGY "one_lpn"
#else
#define BUILD_TOPOLOGY "per_bus"
#endif
#ifdef BOARD_HAS_PSRAM
#define BUILD_PSRAM_SUPPORT 1
#else
#define BUILD_PSRAM_SUPPORT 0
#endif

#define BUILD_PINS \
  {"right_pwm",PIN_R_PWM},{"right_dir",PIN_R_DIR},{"left_pwm",PIN_L_PWM},{"left_dir",PIN_L_DIR}, \
  {"right_enc_a",PIN_R_ENC_A},{"right_enc_b",PIN_R_ENC_B},{"left_enc_a",PIN_L_ENC_A},{"left_enc_b",PIN_L_ENC_B}, \
  {"i2c1_sda",I2C1_SDA_PIN},{"i2c1_scl",I2C1_SCL_PIN},{"i2c2_sda",I2C2_SDA_PIN},{"i2c2_scl",I2C2_SCL_PIN}, \
  {"tof_count",TOF_COUNT},
#ifdef RRV2_BOARD_CAM
#define BUILD_TOF_PINS {"tof_lpn",TOF_LPN_PIN},
#if CAMERA_OV
#define BUILD_EXTRA_PINS \
  {"cam_xclk",CAM_XCLK_PIN},{"cam_siod",CAM_SIOD_PIN},{"cam_sioc",CAM_SIOC_PIN}, \
  {"cam_y9",CAM_Y9_PIN},{"cam_y8",CAM_Y8_PIN},{"cam_y7",CAM_Y7_PIN},{"cam_y6",CAM_Y6_PIN}, \
  {"cam_y5",CAM_Y5_PIN},{"cam_y4",CAM_Y4_PIN},{"cam_y3",CAM_Y3_PIN},{"cam_y2",CAM_Y2_PIN}, \
  {"cam_vsync",CAM_VSYNC_PIN},{"cam_href",CAM_HREF_PIN},{"cam_pclk",CAM_PCLK_PIN},
#else
#define BUILD_EXTRA_PINS
#endif
#else
#define BUILD_TOF_PINS {"tof_sel_a",TOF_SEL_A_PIN},{"tof_sel_b",TOF_SEL_B_PIN},
#ifndef RRV2_IMU_WT901
#define BUILD_EXTRA_PINS \
  {"imu_sck",IMU_SCK_PIN},{"imu_miso",IMU_MISO_PIN},{"imu_mosi",IMU_MOSI_PIN}, \
  {"imu_cs",IMU_CS_PIN},{"imu_int",IMU_INT_PIN},{"imu_rst",IMU_RST_PIN},
#else
#define BUILD_EXTRA_PINS
#endif
#endif

using control::configuration::BuildPin;
extern "C" const control::configuration::BuildDescriptor rrv2_build_descriptor
  BUILD_SECTION = {
  "RRV2BLD",1,sizeof(control::configuration::BuildDescriptor),
  RRV2_BOARD_NAME,BUILD_VARIANT,"rrv2-control-v1",BUILD_IMU,BUILD_CAMERA,BUILD_TOPOLOGY,
  65536,BUILD_PSRAM_BUDGET,TOF_COUNT,RRV2_PROTOCOL_MODE,BUILD_PSRAM_SUPPORT,RRV2_BUILD_FLASH_BYTES,
  RRV2_BUILD_FLASH_MODE,RRV2_BUILD_FLASH_FREQUENCY,RRV2_BUILD_FLASH_SIZE,RRV2_BUILD_MEMORY_TYPE,
  RRV2_BUILD_PARTITION_DIGEST,
  sizeof((BuildPin[]){BUILD_PINS BUILD_TOF_PINS BUILD_EXTRA_PINS})/sizeof(BuildPin),
  {BUILD_PINS BUILD_TOF_PINS BUILD_EXTRA_PINS}
};

namespace control { namespace configuration {
uint32_t buildHashWord(uint32_t hash,uint32_t value) {
  for(unsigned i=0;i<4;++i){hash=(hash^(value&255))*16777619u;value>>=8;}return hash;
}
Build buildFacts() {
  static char pinRevision[32],layoutRevision[32];
  const auto &d=rrv2_build_descriptor;
  uint32_t pinHash=2166136261u;
  for(unsigned i=0;i<d.pin_count;++i)pinHash=buildHashWord(pinHash,d.pins[i].value);
  snprintf(pinRevision,sizeof(pinRevision),"pins-v1-%08lx",(unsigned long)pinHash);
  uint32_t layoutHash=2166136261u;
  for(const char *name:{"nvs","otadata","app0","app1","spiffs","coredump"}) {
    const auto *p=esp_partition_find_first(ESP_PARTITION_TYPE_ANY,ESP_PARTITION_SUBTYPE_ANY,name);
    layoutHash=buildHashWord(layoutHash,p?p->address:UINT32_MAX);
    layoutHash=buildHashWord(layoutHash,p?p->size:UINT32_MAX);
  }
  snprintf(layoutRevision,sizeof(layoutRevision),"layout-v1-%08lx",(unsigned long)layoutHash);
  return {d.variant,d.manifest,pinRevision,layoutRevision,d.imu,d.camera,
    ESP.getFlashChipSize(),ESP.getPsramSize(),d.internal_bytes,d.psram_budget};
}
} }
