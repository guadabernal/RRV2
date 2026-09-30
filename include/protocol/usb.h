#pragma once
#include <stddef.h>
#include <stdint.h>

// Legacy USB adapter: plain ASCII commands in, COBS v1 frames out. Calls run
// synchronously on the Arduino loop; sensor hooks keep their original timing.
namespace usb {
void initializeLed();
void pollCommands();
void sendFrame(const uint8_t *payload, size_t length);
void logf(const char *format, ...);
void ack(const char *text);
void printBanner();
void captureFrameLed(uint8_t &state, uint8_t &transition);
}  // namespace usb
