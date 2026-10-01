#pragma once
#include "control/configuration.h"
#include <nvs.h>
namespace control { namespace configuration {
class NvsStorage : public Storage {
 public:
  bool begin();
  bool admit(size_t) override;
  bool selection(Selection &) override;
  bool read(uint8_t, uint8_t *, size_t &) override;
  bool write(uint8_t, const uint8_t *, size_t) override;
  bool verify(uint8_t, const uint8_t *, size_t) override;
  bool select(const Selection &) override;
 private:
  nvs_handle_t handle_ = 0;
  bool ready_ = false;
  uint8_t scratch_[kDocumentBytes] = {};
};
} }
