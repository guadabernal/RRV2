#pragma once

// Optional local credentials and hardware overrides; never committed.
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
#define RRV2_SERVER_IP "192.168.1.100"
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
