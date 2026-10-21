"""Native policy/storage proof; real firmware caller binding belongs to T02m."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def native_policy(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native compiler is required for policy ownership checks"
    build = tmp_path_factory.mktemp("native-policy")
    binary = build / "policy"
    result = subprocess.run([
        compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-O1", "-g",
        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        "-I", str(ROOT / "include"),
        str(ROOT / "host/tests/foundation/native_session_policy.cpp"), "-o", str(binary),
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize("mode", ["codec", "credentials", "context", "ownership", "bounds"])
def test_native_policy_and_owned_storage(native_policy, mode):
    subprocess.run([str(native_policy), mode], check=True, capture_output=True, text=True)


def test_policy_include_preserves_arduino_macro():
    compiler = shutil.which("clang++") or shutil.which("g++")
    source = ('#define DISABLED 73\n#include "protocol/session.h"\n'
              '#if !defined(DISABLED) || DISABLED != 73\n#error macro changed\n#endif\n'
              '#undef DISABLED\nstatic_assert(fleet::DISABLED == 4, "legacy wire result changed");\n')
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
                             "-I", str(ROOT / "include"), "-x", "c++", "-fsyntax-only", "-"],
                            input=source, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_native_callback_stack_frames_are_bounded(tmp_path):
    # Compile header methods out of line so each helper's frame is measured.
    # Owned containers are supplied by reference; no callback creates a scratch
    # container. The budget includes temporaries emitted by the host compiler.
    compiler = shutil.which("clang++") or shutil.which("g++")
    source = tmp_path / "stack.cpp"
    source.write_text(r'''
#include "protocol/session.h"
using namespace protocol;
bool actions(OwnedDisposition &out, const Disposition &in) { return out.admit(in); }
bool replies(OwnedReplies &out, const FeatureReplyBuffer &in) { return out.admit(in); }
void clear(OwnedDisposition &a, OwnedReplies &b) { a.clear(); b.clear(); }
Result context(IdentityValue id, const FeatureHooks &hooks, ProtocolContext &out) {
  return makeContext(id, true, true, 123, 0, hooks, out);
}
Result encode(SessionPolicy &policy, const fleet_contract::Frame &f, uint8_t *out, size_t &n) {
  return policy.encode(f, out, 4130, n);
}
Result decode(SessionPolicy &policy, Bytes bytes, fleet_contract::Frame &out) {
  return policy.decode(bytes, out);
}
''')
    result = subprocess.run([compiler, "-std=c++11", "-O1", "-fno-inline", "-fstack-usage",
                             "-I", str(ROOT / "include"), "-c", str(source),
                             "-o", str(tmp_path / "stack.o")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    reports = list(tmp_path.glob("*.su"))
    assert reports, "Compiler must report stack usage"
    rows = [line.split("\t") for report in reports for line in report.read_text().splitlines()]
    assert len(rows) >= 20, "Measure called header helpers as well as wrappers"
    assert all(row[2] == "static" and int(row[1]) <= 512 for row in rows), rows
