#pragma once
// Three VL53L5CX sensors on one I2C bus. Each sensor's LPn (active-low I2C
// disable) is driven by a decoder/XOR network selected with two GPIOs and gated
// by a physical ENABLE switch (active low; boots HIGH = every sensor disabled).
//
//   ENABLE  SEL_B(GPIO10)  SEL_A(GPIO9)  enabled
//   HIGH    x              x             none
//   LOW     0              0             A only
//   LOW     0              1             B only
//   LOW     1              0             C only
//   LOW     1              1             all three
//
// Every sensor boots at 0x29, so they are brought up one at a time and moved to
// their own address. Addresses live in sensor RAM: they survive LPn toggles and
// ESP32 resets (reflash, OTA reboot) but not a power cycle, so the sequence runs
// on every boot and must cope with sensors that are already at their address.
// A sensor left ranging keeps answering with LPn low, so those are re-initialised
// and stopped first (see assignAll).
#include <Arduino.h>
#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>
#include "board_config.h"

namespace tofm {
constexpr int N = TOF_COUNT;
constexpr uint8_t DEFAULT_ADDR = 0x29;
constexpr char NAME[3] = {'A', 'B', 'C'};
#if defined(TOF_TOPOLOGY_DECODER)
// Three sensors on one bus: each is moved off 0x29 to its own address at boot.
constexpr uint8_t ADDR[3] = {0x2A, 0x2B, 0x2C};  // never the default, so an unassigned sensor cannot collide
constexpr int PIN_SEL_A = TOF_SEL_A_PIN;   // LSB
constexpr int PIN_SEL_B = TOF_SEL_B_PIN;   // MSB
#elif defined(TOF_TOPOLOGY_ONE_LPN)
// Two sensors on one bus; only A's LPn is controllable (B's is tied high).
constexpr uint8_t ADDR[3] = {0x2A, 0x2B, 0x2C};
constexpr int PIN_LPN = TOF_LPN_PIN;
#else
// One sensor per bus: all stay at the factory address; a shared LPn is held high.
constexpr uint8_t ADDR[3] = {0x29, 0x29, 0x29};
constexpr int PIN_ENABLE = TOF_ENABLE_PIN;
#endif
enum Sel : uint8_t { SEL_A = 0b00, SEL_B = 0b01, SEL_C = 0b10, SEL_ALL = 0b11 };
enum Result { OK, SENSOR_MISSING, SWITCH_TIMEOUT, DECODER_FAULT, INIT_FAILED, ASSIGN_FAILED };

struct Fleet {
  SparkFun_VL53L5CX sensor[N];
  TwoWire *bus[N];                 // the I2C bus each position lives on
  bool present[N] = {};
  Sel sel = SEL_A;
  Fleet();
};

const char *resultName(Result r);
// millis() at which the current firmware upload started, 0 when none is running.
extern volatile uint32_t uploadStartedMs;
// Raw register access, no library object needed (16-bit register addresses).
bool rawWrite(TwoWire &bus, uint8_t addr, uint16_t reg, uint8_t val);
bool rawRead(TwoWire &bus, uint8_t addr, uint16_t reg, uint8_t &val);
// Device/revision id (0xF0/0x02 on a VL53L5CX) through the raw path: proves data
// transactions work with that sensor, not just address ACKs.
bool rawDeviceId(TwoWire &bus, uint8_t addr, uint8_t &id, uint8_t &rev);
// Bulk data path check: two 32-byte register reads. A sensor that ACKs and
// answers single reads but fails these will not take its firmware upload.
bool rawBulkCheck(TwoWire &bus, uint8_t addr);
// ST's stop-ranging register sequence, applied without initialising. Returns
// true when the MCU reports stopped. Takes a few ms on a ranging sensor.
bool rawStopRanging(TwoWire &bus, uint8_t addr, Print *log = nullptr);
// True if any sensor answers with everything enabled (default or assigned
// address). A few probes; leaves the select lines at 00. Used to notice the
// ENABLE switch being turned on after boot.
bool anySensor(Fleet &f);
// I2C bus recovery: if a slave was left mid-transaction by a reset it can hold SDA
// low; clock SCL until it releases, then issue a STOP. Call before Wire.begin().
void busRecover(int sda, int scl, Print *log = nullptr);
const char *selName(Sel s);
bool probe(TwoWire &bus, uint8_t addr);
// Drive the select lines to `next`, one bit per step (a two-bit change goes
// through an intermediate state). Call only with no I2C transaction in flight.
void selectLines(Fleet &f, Sel next);   // no-op in the per-bus topology
// The whole startup sequence. OK: every sensor assigned, all enabled.
// SENSOR_MISSING (only with continueOnMissing): sensors that never answered were
// skipped, the rest are enabled. Any other result aborts with the select lines
// left in the state where it failed, never in the all-enabled state.
// Buses must already be begun. Decoder topology: the LPn select walk. Per-bus
// topology: enable line high, then each sensor initialised on its own bus.
Result assignAll(Fleet &f, Print &log, uint32_t switchTimeoutMs, bool continueOnMissing);
}  // namespace tofm
