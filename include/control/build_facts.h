#pragma once
#include "control/config_validation.h"

namespace control { namespace configuration {
struct BuildPin { char role[20]; uint32_t value; };
struct BuildDescriptor {
  char magic[8];
  uint32_t version, size;
  char board[24], variant[24], manifest[24], imu[12], camera[12], topology[16];
  uint32_t internal_bytes, psram_budget, tof_count, protocol_mode, psram_support;
  uint32_t configured_flash_bytes;
  char flash_mode[8], flash_frequency[8], flash_size[8], memory_type[16];
  uint8_t partitions_sha256[32];
  uint32_t pin_count;
  BuildPin pins[32];
};
static_assert(sizeof(BuildDescriptor) == 996, "build descriptor wire layout");
uint32_t buildHashWord(uint32_t hash, uint32_t value);
Build buildFacts();
} }
extern "C" const control::configuration::BuildDescriptor rrv2_build_descriptor;
