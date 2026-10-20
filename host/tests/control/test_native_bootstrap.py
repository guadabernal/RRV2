import subprocess
from unittest.mock import patch

import pytest
import test_native_capture as capture


class BootstrapSource:
    def __init__(self, text):
        self.text = text

    def read_text(self):
        return self.text


class BootstrapRoot:
    def __init__(self, root, source):
        self.root = root
        self.source = source

    def __truediv__(self, path):
        if path == "host/tests/control/native_lifecycle_harness.cpp":
            return BootstrapSource(self.source)
        return self.root / path


@pytest.fixture(scope="module", params=["bno085", "wt901"])
def native(request, tmp_path_factory):
    root = capture.ROOT
    helpers = (root / "host/tests/control/native_lifecycle_harness.cpp").read_text().split("int main(", 1)[0]
    body = (root / "host/tests/control/native_bootstrap_harness.cpp").read_text()
    with patch.object(capture, "ROOT", BootstrapRoot(root, helpers + body)):
        return capture.build_composed(request.param, 2, tmp_path_factory, lifecycle=True)


@pytest.mark.parametrize("scenario", [
    "first_config", "moving", "codec", "status", "reconnect", "repeated_identity",
    "pending_config", "selected_config", "partial_config", "queue_pressure",
    "failed_recovery", "state_exhausted", "failed_zero", "malformed_revision",
    "pending_reset", "failed_reset",
])
def test_native_pre_origin_state(native, scenario):
    result = subprocess.run(
        [str(native[0]), str(native[1]), scenario, str(native[1].with_name("replacement.json"))],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    print(result.stdout, end="")
