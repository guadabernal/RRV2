"""Pinned public Wi-Fi signature only; real retry/cancellation behavior belongs T08a."""
import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    'reconnect_sdk', ROOT/'host/tests/foundation/test_native_network_binding.py')
sdk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk)


@pytest.mark.parametrize('instrumented', [False, True])
def test_disconnect_signature_and_inert_baseline(tmp_path, instrumented):
    wifi = sdk.WIFI
    if instrumented:
        # Owner-local SDK instrumentation can observe both defaults and explicit
        # false/false calls, and supply failure without changing the shared fake.
        original = 'bool disconnect(bool wifioff=false, bool eraseap=false) { (void)wifioff; (void)eraseap; return true; }'
        assert wifi.count(original) == 1
        wifi = wifi.replace(original, '''int disconnects=0; bool radioOff=true, erased=true;
 bool disconnect(bool wifioff=false, bool eraseap=false) {
   ++disconnects; radioOff=wifioff; erased=eraseap; return false;
 }''')
    (tmp_path/'WiFi.h').write_text(wifi)
    source = tmp_path/'signature.cpp'
    source.write_text('''#include <stdint.h>
#include <cassert>
#include <type_traits>
#include "WiFi.h"
static_assert(std::is_same<decltype(&Wifi::disconnect), bool (Wifi::*)(bool,bool)>::value,
              "pinned SDK public signature");
Wifi WiFi;
int events=0;
void observed(WiFiEvent_t, WiFiEventInfo_t) { ++events; }
int main() {
  assert(WiFi.status()==WL_CONNECTED && WiFi.RSSI()==-40 && !WiFi.eventCallback);
  WiFi.onEvent(observed);
  WiFi.setAutoReconnect(false);
  WiFi.begin("synthetic", "");
  assert(WiFi.disconnect()==EXPECTED);
  assert(WiFi.disconnect(false)==EXPECTED);
  assert(WiFi.disconnect(false,false)==EXPECTED);
  assert(WiFi.status()==WL_CONNECTED && WiFi.RSSI()==-40);
  assert(WiFi.eventCallback==observed && events==0);
#ifdef INSTRUMENTED
  assert(WiFi.disconnects==3 && !WiFi.radioOff && !WiFi.erased);
#endif
  WiFi.state=0;
  assert(WiFi.disconnect(false,false)==EXPECTED && WiFi.status()==0 && events==0);
}
''')
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler, 'native compiler required'
    command = [compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
               f'-DEXPECTED={"false" if instrumented else "true"}']
    if instrumented:
        command.append('-DINSTRUMENTED')
    binary = tmp_path/'signature'
    result = subprocess.run(command+[str(source), '-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    subprocess.run([str(binary)], check=True, capture_output=True, text=True)
