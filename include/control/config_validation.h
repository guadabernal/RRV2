#pragma once
#include "control/configuration.h"
namespace navigation { struct Policy; }
namespace control { namespace configuration {
struct SafetyConfig;
// Explicit compiled facts, never copied from a received JSON manifest.
struct Build {
  const char *variant, *manifest, *pin_map, *flash_layout, *imu, *camera;
  uint32_t flash_bytes, psram_bytes, internal_bytes, psram_budget;
};
class DocumentValidation : public Validation {
 public:
  explicit DocumentValidation(const Build &build) : build_(build) {}
  bool digest(const uint8_t *, size_t, protocol::Hash &) override;
  uint8_t validate(uint64_t robot, const uint8_t *, size_t, Values &) override;
  // Loop-only; validates the entire canonical document/build before projecting.
  protocol::Result project(const Snapshot &,LocalConfig &);
  protocol::Result projectSafety(const Snapshot &,SafetyConfig &);
  protocol::Result projectNavigation(const Snapshot &,navigation::Policy &);
 private:
  Build build_;
};
} }
