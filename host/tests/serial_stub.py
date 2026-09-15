"""Install a minimal stand-in for the `serial` package when pyserial is absent,
so the offline tests run on any machine. Real pyserial wins when installed —
the stub is only registered on ImportError."""

import sys
import types


def ensure_serial():
    try:
        import serial  # noqa: F401
        import serial.tools.list_ports  # noqa: F401
        return
    except ImportError:
        pass

    serial_mod = types.ModuleType("serial")

    class SerialException(Exception):
        pass

    serial_mod.SerialException = SerialException
    serial_mod.Serial = None  # never constructed — tests inject a mock transport
    tools = types.ModuleType("serial.tools")
    list_ports = types.ModuleType("serial.tools.list_ports")
    list_ports.comports = lambda: []
    tools.list_ports = list_ports
    serial_mod.tools = tools
    sys.modules["serial"] = serial_mod
    sys.modules["serial.tools"] = tools
    sys.modules["serial.tools.list_ports"] = list_ports
