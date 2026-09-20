#pragma once
// Selects the per-robot pin map. Build with -DRRV2_BOARD_PLUS (robot 1, default)
// or -DRRV2_BOARD_CAM (robot 2). Each board file lists every GPIO in use.
// include/robot_local.h is included first (via fleet_config.h) so a single unit
// can override any guarded pin without editing the board file.
#include "fleet_config.h"
#if defined(RRV2_BOARD_CAM)
#include "boards/cam.h"
#elif defined(RRV2_BOARD_PLUS) || 1
#include "boards/plus.h"
#endif
#if !defined(TOF_TOPOLOGY_DECODER) && !defined(TOF_TOPOLOGY_PER_BUS) && !defined(TOF_TOPOLOGY_ONE_LPN)
#error "board file must define a ToF topology"
#endif
