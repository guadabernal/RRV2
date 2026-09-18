#pragma once
// Copy to include/robot_local.h. Use the same settings on all robots on this LAN.
// Reserve the computer's IPv4 address in the router's DHCP settings.
#define RRV2_WIFI_SSID "your-2.4GHz-network"
#define RRV2_WIFI_PASSWORD "your-wifi-password"
#define RRV2_SERVER_IP "192.168.1.100"
#define RRV2_SERVER_PORT 7447
// Exactly 32 hex characters: python3 -c 'import secrets; print(secrets.token_hex(16))'
#define RRV2_FLEET_TOKEN "replace-with-32-hex-characters"
#define RRV2_OTA_PASSWORD "replace-with-a-strong-ota-password"
// Set to 0 on a robot without this hardware. Pins are overridable with build flags.
#define RRV2_HAS_MOTORS 1
#define RRV2_HAS_ENCODERS 1
#define RRV2_HAS_TOF 1
