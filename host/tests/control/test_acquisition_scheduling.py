"""Actual acquisition owner with deterministic parked SDK tasks; no hardware proof."""
from pathlib import Path
import importlib.util
import subprocess
import pytest
ROOT=Path(__file__).resolve().parents[3]

@pytest.fixture(scope='module')
def acquisition_binary(tmp_path_factory):
    spec=importlib.util.spec_from_file_location('acquisition_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    # Shared SDK must supply all public IMU collaborators (REQ-T11b-4).
    sdk.HARNESS=sdk.HARNESS.replace('int main(int argc,char **argv)', 'int legacy_main(int argc,char **argv)')
    sdk.HARNESS=sdk.HARNESS.replace('std::cout<<scenario<<" passed\\n";', 'std::cout<<scenario<<" passed\\n"; return 0;')
    sdk.SPARK=sdk.SPARK.replace('void record(const char *action) {', 'void record(const char *action) { assert(fake::current());')
    build=tmp_path_factory.mktemp('acquisition-owner')
    # Compile the real source in this TU so boundary/exhaustion probes can seed
    # actual counters without a production test switch or billions of captures.
    source=sdk.HARNESS+'\n#include "'+str(ROOT/'src/sensors/service.cpp')+'"\n'+(ROOT/'host/tests/control/acquisition_harness.cpp').read_text()
    empty=build/'empty.cpp';empty.write_text('')
    return sdk.compile_native(build,'owner',source,str(empty),[])

@pytest.mark.parametrize('scenario',['demand','power','busy_power','wake_failure','acquisition','partial','recovery','upload_timeout','imu',
                                     'snapshot','capacity','commands','queue','contention','ids'])
def test_actual_acquisition_owner(acquisition_binary,scenario):
    subprocess.run([str(acquisition_binary),scenario],check=True,capture_output=True,text=True,timeout=15)
