#pragma once
// Copy to robot_local.h (git ignores it). All robots on this router share these settings.
#define RRV2_WIFI_SSID "your-2.4GHz-network"
#define RRV2_WIFI_PASSWORD "your-wifi-password"
#define RRV2_SERVER_IP "192.168.8.2"   // the PC's wired address on the router; see docs/router_notes.md
#define RRV2_SERVER_PORT 7447
// Exactly 32 hex characters: python -c "import secrets; print(secrets.token_hex(16))"
#define RRV2_FLEET_TOKEN "replace-with-32-hex-characters"
#define RRV2_OTA_PASSWORD "replace-with-a-strong-ota-password"   // 12+ characters, or empty for no OTA
