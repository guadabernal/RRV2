#pragma once
// Build settings. Private values come from robot_local.h, which git ignores.
#if __has_include("robot_local.h")
#include "robot_local.h"
#endif
#ifndef RRV2_WIFI_SSID
#define RRV2_WIFI_SSID ""
#endif
#ifndef RRV2_WIFI_PASSWORD
#define RRV2_WIFI_PASSWORD ""
#endif
#ifndef RRV2_SERVER_IP
#define RRV2_SERVER_IP "192.168.8.2"
#endif
#ifndef RRV2_SERVER_PORT
#define RRV2_SERVER_PORT 7447
#endif
#ifndef RRV2_FLEET_TOKEN
#define RRV2_FLEET_TOKEN ""
#endif
#ifndef RRV2_OTA_PASSWORD
#define RRV2_OTA_PASSWORD ""
#endif
#ifndef RRV2_HAS_MOTORS
#define RRV2_HAS_MOTORS 1
#endif
#ifndef RRV2_HAS_ENCODERS
#define RRV2_HAS_ENCODERS 1
#endif
#ifndef RRV2_HAS_TOF
#define RRV2_HAS_TOF 1
#endif
#ifndef RRV2_WIFI_MODEM_SLEEP
#define RRV2_WIFI_MODEM_SLEEP 0   // off: with sleep on, robots dropped off the router
#endif
#ifndef RRV2_WIFI_TX_DBM
#define RRV2_WIFI_TX_DBM 11       // 2..19; raise it if a robot roams far from the router
#endif
#ifndef RRV2_FLEET_FLUSH_MS
#define RRV2_FLEET_FLUSH_MS 25    // packets are batched into one TCP segment per period
#endif

#if defined(RRV2_BOARD_CAM)
#include "boards/cam.h"
#else
#include "boards/plus.h"
#endif
