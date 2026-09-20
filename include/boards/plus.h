#pragma once
// Robot 1: Seeed XIAO ESP32S3 Plus (16 MB flash) on the custom carrier + sense board.
// Every GPIO the firmware touches on this robot is listed here. Values are guarded
// so include/robot_local.h can still override a pin for one unit.
#define RRV2_BOARD_NAME "plus"

// I2C line 1 (sense-board "I2C Line 1"): the three ToF sensors.
#ifndef I2C1_SDA_PIN
#define I2C1_SDA_PIN 8    // XIAO D9
#endif
#ifndef I2C1_SCL_PIN
#define I2C1_SCL_PIN 7    // XIAO D8
#endif
// I2C line 2 (sense-board "I2C Line 2"): free on this robot.
#ifndef I2C2_SDA_PIN
#define I2C2_SDA_PIN 41   // XIAO D14 (Plus underside pad)
#endif
#ifndef I2C2_SCL_PIN
#define I2C2_SCL_PIN 42   // XIAO D15 (Plus underside pad)
#endif

// DRV8410 dual H-bridge (IN/IN per bridge).
// Left/right here mean the CHASSIS side. The carrier's AIN/RH silkscreen is the
// LEFT wheel and BIN/LH the RIGHT wheel (verified 2026-09-19: driving the old "L" pins turned the chassis's RIGHT wheel).
#ifndef PIN_R_PWM
#define PIN_R_PWM   5     // BIN1 (XIAO D4)
#endif
#ifndef PIN_R_DIR
#define PIN_R_DIR   6     // BIN2 (XIAO D5)
#endif
#ifndef PIN_L_PWM
#define PIN_L_PWM   3     // AIN1 (XIAO D2)
#endif
#ifndef PIN_L_DIR
#define PIN_L_DIR   4     // AIN2 (XIAO D3)
#endif
// Quadrature encoders. No internal pulls: the carrier has 50k/100k dividers.
#ifndef PIN_R_ENC_A
#define PIN_R_ENC_A 1     // LH1 (XIAO D0)
#endif
#ifndef PIN_R_ENC_B
#define PIN_R_ENC_B 43    // LH2 (XIAO D6)
#endif
#ifndef PIN_L_ENC_A
#define PIN_L_ENC_A 2     // RH1 (XIAO D1)
#endif
#ifndef PIN_L_ENC_B
#define PIN_L_ENC_B 44    // RH2 (XIAO D7)
#endif

// ToF: three VL53L5CX on I2C line 1 behind the SN74LVC139 + LVC86 LPn network.
// Select bits pick which LPn is high (00 A, 01 B, 10 C, 11 all); a physical
// ENABLE switch (active low) gates all three. Addresses assigned at boot.
#define TOF_TOPOLOGY_DECODER 1
#define TOF_COUNT 3
#ifndef TOF_SEL_A_PIN
#define TOF_SEL_A_PIN 9   // LSB (XIAO D10)
#endif
#ifndef TOF_SEL_B_PIN
#define TOF_SEL_B_PIN 10  // MSB (XIAO D16, Plus underside pad; cold joint found 2026-09-18)
#endif

// IMU: BNO085 (GY-BNO085) on the "SPI PLUS 1" connector, PS0/PS1 jumpered high.
//
// *** KNOWN HARDWARE FAULT (2026-09-19): the RST line does not reset the chip. ***
// GPIO40 reaches the breakout's RST pad (measures 0 V when driven low) but the
// BNO085 never reboots: INT stays asserted and no fresh advertisement follows.
// Reset worked before the PS0/PS1 jumper rework, so the breakout's reset path
// is suspect. Not being fixed for now. Consequence: the IMU only starts from a
// cold power-up of the sensor rail. After ANY ESP32 reboot (OTA update, USB
// reconnect, watchdog) the IMU stays offline until the battery is switched off
// and on again. The firmware reports this as "imu: reset ok, INT after 0 ms"
// followed by "handshake stuck", and the fleet HELLO omits the IMU capability.
#define IMU_BNO085 1
#define IMU_SPI 1
#define IMU_SCK_PIN  13   // carrier label SCL/SCK/RX  (XIAO D17)
#define IMU_MISO_PIN 12   // carrier label SDA/MISO/TX (XIAO D18)
#define IMU_MOSI_PIN 11   // carrier label ADDR/MOSI   (XIAO D19)
#define IMU_CS_PIN   38   // XIAO D11
#define IMU_INT_PIN  39   // XIAO D12 (cold joint fixed 2026-09-19)
#define IMU_RST_PIN  40   // XIAO D13

// No marker LED: GPIO13 belongs to the SPI PLUS bus. No camera.
#define LED_GATE_PIN -1
