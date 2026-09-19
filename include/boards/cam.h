#pragma once
// Robot 2 ("CAM"): Seeed XIAO ESP32S3 Sense (8 MB flash, 8 MB OPI PSRAM, camera
// expansion with an OV3660). Every GPIO the firmware touches on this robot is listed
// here. The camera claims GPIO10-18, 38-40, 47, 48; the SD slot shares GPIO7/8/9
// with I2C line 1 and the ToF enable, so keep the slot empty.
#define RRV2_BOARD_NAME "cam"

// I2C line 1: ToF sensor 1.
#ifndef I2C1_SDA_PIN
#define I2C1_SDA_PIN 8    // XIAO D9
#endif
#ifndef I2C1_SCL_PIN
#define I2C1_SCL_PIN 7    // XIAO D8
#endif
// I2C line 2: ToF sensor 2.
#ifndef I2C2_SDA_PIN
#define I2C2_SDA_PIN 41   // XIAO D14 (underside pad)
#endif
#ifndef I2C2_SCL_PIN
#define I2C2_SCL_PIN 42   // XIAO D15 (underside pad)
#endif

// Motors and encoders: ASSUMED identical to robot 1 (D0-D7). Confirm on the carrier.
#ifndef PIN_R_PWM
#define PIN_R_PWM   3
#endif
#ifndef PIN_R_DIR
#define PIN_R_DIR   4
#endif
#ifndef PIN_L_PWM
#define PIN_L_PWM   5
#endif
#ifndef PIN_L_DIR
#define PIN_L_DIR   6
#endif
#ifndef PIN_R_ENC_A
#define PIN_R_ENC_A 2
#endif
#ifndef PIN_R_ENC_B
#define PIN_R_ENC_B 44
#endif
#ifndef PIN_L_ENC_A
#define PIN_L_ENC_A 1
#endif
#ifndef PIN_L_ENC_B
#define PIN_L_ENC_B 43
#endif

// ToF: two VL53L5CX, one per I2C line, both at the factory address 0x29 (no
// assignment needed). One shared LPn line, driven high at boot.
#define TOF_TOPOLOGY_PER_BUS 1
#define TOF_COUNT 2
#ifndef TOF_ENABLE_PIN
#define TOF_ENABLE_PIN 9  // LPn of both sensors (XIAO D10)
#endif

// IMU: not attached yet. Camera owns the SPI-capable pins, so when it arrives it
// goes on I2C (line 1 or 2, address 0x4B) with INT on a spare pin if wanted.
#define IMU_BNO085 0

// OV3660 camera on the Sense expansion (Seeed CAMERA_MODEL_XIAO_ESP32S3 map).
#define CAMERA_OV 1
#define CAM_XCLK_PIN  10
#define CAM_SIOD_PIN  40
#define CAM_SIOC_PIN  39
#define CAM_Y9_PIN    48
#define CAM_Y8_PIN    11
#define CAM_Y7_PIN    12
#define CAM_Y6_PIN    14
#define CAM_Y5_PIN    16
#define CAM_Y4_PIN    18
#define CAM_Y3_PIN    17
#define CAM_Y2_PIN    15
#define CAM_VSYNC_PIN 38
#define CAM_HREF_PIN  47
#define CAM_PCLK_PIN  13

#define LED_GATE_PIN -1
