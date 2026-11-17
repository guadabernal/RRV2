# Router notes

The robots join the router's 2.4 GHz Wi-Fi and dial the PC, which is on a cable.
Nothing runs on the router itself; it only needs these settings.

| Setting | Value |
| --- | --- |
| Network | `192.168.8.0/24`, router at `192.168.8.1` |
| Wi-Fi | 2.4 GHz on, WPA2 or better; the ESP32 has no 5 GHz |
| DHCP | on, the robots take any free address |
| PC | fixed address `192.168.8.2` on the cable |

Robots have the PC's address built in (`RRV2_SERVER_IP` in `firmware/include/robot_local.h`).
The previous computer used `192.168.8.2`, so giving this PC the same address means
any robot built with that file finds it without reflashing. The SSID, Wi-Fi password and
router admin password are in `robot_local.h` on the Mac.

## PC setup (Windows, once, in an administrator PowerShell)

Find the Ethernet adapter's name with `Get-NetAdapter`, then:

```powershell
New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.8.2 -PrefixLength 24
New-NetFirewallRule -DisplayName "RRV2 robots" -Direction Inbound -Protocol TCP -LocalPort 7447 -Action Allow
```

No gateway is set, so the PC's normal internet stays on its other connection.

## If robots do not appear

- `ping 192.168.8.1` from the PC tests the cable.
- The router's client list shows whether the robots joined the Wi-Fi.
- A robot's USB serial output at 115200 prints `link:` lines (new firmware).
- Only one program can listen on port 7447 at a time.
- If every robot drops at the same moment, suspect the cable or adapter. That was the
  cause of the link drops recorded in September.
