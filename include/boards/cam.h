#pragma once
// Robot 2 ("CAM"): Seeed XIAO ESP32S3 Sense (8 MB flash, 8 MB OPI PSRAM, camera
// expansion with an OV3660). Every GPIO the firmware touches on this robot is listed
// here. The camera claims GPIO10-18, 38-40, 47, 48; the SD slot shares GPIO7/8/9
// with I2C line 1 and the ToF LPn, so keep the slot empty.
#define RRV2_BOARD_NAME "cam"

// I2C line 1: both ToF sensors.
#ifndef I2C1_SDA_PIN
#define I2C1_SDA_PIN 8    // XIAO D9
#endif
#ifndef I2C1_SCL_PIN
#define I2C1_SCL_PIN 7    // XIAO D8
#endif
// I2C line 2: free (GPIO41/42, underside pads). Candidate for the IMU.
#ifndef I2C2_SDA_PIN
#define I2C2_SDA_PIN 41
#endif
#ifndef I2C2_SCL_PIN
#define I2C2_SCL_PIN 42
#endif

// Motors and encoders: identical to robot 1.
// Left/right here mean the CHASSIS side: the carrier's AIN/RH silkscreen is the
// left wheel and BIN/LH the right wheel.
#ifndef PIN_R_PWM
#define PIN_R_PWM   5
#endif
#ifndef PIN_R_DIR
#define PIN_R_DIR   6
#endif
#ifndef PIN_L_PWM
#define PIN_L_PWM   3
#endif
#ifndef PIN_L_DIR
#define PIN_L_DIR   4
#endif
#ifndef PIN_R_ENC_A
#define PIN_R_ENC_A 1
#endif
#ifndef PIN_R_ENC_B
#define PIN_R_ENC_B 43
#endif
#ifndef PIN_L_ENC_A
#define PIN_L_ENC_A 2
#endif
#ifndef PIN_L_ENC_B
#define PIN_L_ENC_B 44
#endif

// ToF: two VL53L5CX sharing I2C line 1. Sensor A's LPn is driven by GPIO9;
// sensor B's LPn is left high (its board pull-up). Boot: GPIO9 low so only B
// answers, move B to 0x2B, release GPIO9, move A to 0x2A.
#define TOF_TOPOLOGY_ONE_LPN 1
#define TOF_COUNT 2
#ifndef TOF_LPN_PIN
#define TOF_LPN_PIN 9     // LPn of sensor A only (XIAO D10)
#endif

// IMU: not attached yet. Camera owns the SPI-capable pins, so when it arrives it
// goes on I2C (line 1 or 2, address 0x4B) with INT on a spare pin if wanted.
#define IMU_BNO085 0

// OV3660 camera on the Sense expansion (Seeed CAMERA_MODEL_XIAO_ESP32S3 map).
#ifdef RRV2_NO_CAMERA
#define CAMERA_OV 0      // camera driver left out entirely (env rrv2_cam_nocam)
#else
#define CAMERA_OV 1
#endif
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
