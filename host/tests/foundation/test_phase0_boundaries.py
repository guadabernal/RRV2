"""Gate architecture rules; behavior remains covered by real caller/factory tests.

Contracts owns this suite after T02g. Intentional policy changes require D042's
explicit legacy/new migration; changing a lane must not weaken these boundaries.
"""
from __future__ import annotations

import ast
import configparser
import importlib.util
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOST = ROOT / "host"
PACKAGE = HOST / "rrv2"
DOMAINS = ("api", "camera", "config", "control", "estimation", "mapping",
           "navigation", "protocol", "registry", "simulation", "storage", "transport")
# The v1 codec is a deliberate shared leaf until the contracts migration.
LEGACY_LEAF = "fleet_protocol"


def imports(source, module, package=False):
    """Resolve normal, relative and literal lazy imports, including function bodies."""
    base = module if package else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            resolved = importlib.util.resolve_name(name, base) if node.level else name
            yield resolved
            yield from (resolved + "." + alias.name for alias in node.names)
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            if ((isinstance(func, ast.Name) and func.id in ("__import__", "import_module")) or
                    (isinstance(func, ast.Attribute) and func.attr == "import_module")):
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    yield importlib.util.resolve_name(arg.value, base)


def forbidden(owner, target):
    if target.startswith(("rrv2.runtime", "rrv2.clients", "tkinter")):
        return True
    if target.startswith("fleet_") and target.split(".")[0] != LEGACY_LEAF:
        return True
    # Link code receives opaque application callbacks, never domain implementations.
    if owner in ("registry", "transport") and target.startswith("rrv2."):
        return target.split(".")[1] not in ("registry", "transport", "protocol")
    return False


@pytest.mark.parametrize("owner", DOMAINS)
def test_domain_sources_have_no_reverse_or_legacy_shim_imports(owner):
    failures = []
    for path in sorted((PACKAGE / owner).rglob("*.py")):
        module = ".".join(path.relative_to(HOST).with_suffix("").parts)
        package = path.name == "__init__.py"
        if package:
            module = module.removesuffix(".__init__")
        for target in imports(path.read_text(), module, package):
            if forbidden(owner, target):
                failures.append(f"{path.relative_to(ROOT)} -> {target}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("source", [
    "from ..runtime import server",
    "def deferred():\n import fleet_server",
    "from rrv2 import runtime",
    "import importlib\nimportlib.import_module('rrv2.clients.web.server')",
    "__import__('tkinter')",
])
def test_boundary_checker_catches_relative_lazy_and_parent_imports(source):
    assert any(forbidden("mapping", target)
               for target in imports(source, "rrv2.mapping.example"))


@pytest.mark.parametrize("owner", DOMAINS)
def test_all_domain_modules_import_headlessly_without_composition(owner):
    # Separate interpreters catch transitive side effects hidden by suite imports.
    modules = []
    for path in sorted((PACKAGE / owner).rglob("*.py")):
        module = ".".join(path.relative_to(HOST).with_suffix("").parts)
        modules.append(module.removesuffix(".__init__"))
    code = f"""import importlib, sys
for name in {modules!r}: importlib.import_module(name)
for name in sys.modules:
    assert not name.startswith(('rrv2.runtime', 'rrv2.clients', 'tkinter')), name
    assert not (name.startswith('fleet_') and name != 'fleet_protocol'), name
"""
    subprocess.run([sys.executable, "-B", "-c", code], cwd=HOST,
                   check=True, capture_output=True, text=True, timeout=30)


def test_native_domains_never_include_application_composition():
    bad = []
    for parent in (ROOT / "src", ROOT / "include"):
        for owner in ("control", "sensors", "network", "camera", "estimation", "navigation", "protocol"):
            for path in (parent / owner).rglob("*"):
                if path.suffix not in (".h", ".cpp"):
                    continue
                for target in re.findall(r'^\s*#\s*include\s*["<]([^">]+)', path.read_text(), re.M):
                    if "app" in Path(target).parts or Path(target).name in ("main.cpp", "runtime.h"):
                        bad.append(f"{path.relative_to(ROOT)} -> {target}")
    assert not bad, "\n".join(bad)


def test_all_production_variants_discover_every_lane_without_bench_leakage():
    config = configparser.ConfigParser(interpolation=None)
    config.read(ROOT / "platformio.ini")
    required = {"main.cpp", "app/", "control/", "network/", "sensors/", "camera/",
                "protocol/", "estimation/", "navigation/"}
    for name in ("rrv2", "rrv2_wt901", "rrv2_cam", "rrv2_cam_nocam",
                 "rrv2_ota", "rrv2_wt901_ota", "rrv2_cam_ota", "rrv2_cam_nocam_ota"):
        section = config["env:" + name]
        visited = set()
        while "build_src_filter" not in section:
            assert section.name not in visited
            visited.add(section.name)
            section = config[section["extends"]]
        assert set(re.findall(r'\+<([^>]+)>', section["build_src_filter"])) == required
    for name in ("bringup", "conntest", "tofinit", "camtest"):
        includes = set(re.findall(r'\+<([^>]+)>', config["env:" + name]["build_src_filter"]))
        assert "main.cpp" not in includes and not includes.intersection(required - {"main.cpp"})


def test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims():
    owners = {"config": "contracts", "protocol": "contracts", "runtime": "contracts",
              "registry": "network", "transport": "network", "control": "control",
              "api": "control", "estimation": "mapping", "mapping": "mapping",
              "storage": "mapping", "navigation": "navigation", "camera": "camera",
              "simulation": "validation"}
    for path in sorted((ROOT / "docs/plan/tasks").glob("*.md")):
        text = path.read_text()
        lane = re.search(r'Lane: (\w+)', text).group(1)
        if lane == "foundation":
            continue
        section = text.split("Owns (may edit):", 1)[1].split("\n\n", 1)[0]
        for owned in re.findall(r'`([^`]+)`', section):
            parts = Path(owned).parts
            if parts[:2] == ("host", "rrv2") and len(parts) > 2:
                root = parts[2]
                if root == "clients":
                    expected = "camera" if parts[3] == "camera" else "control"
                elif root == "__init__.py":
                    expected = "contracts"
                else:
                    expected = owners[root]
                # REQ-T21b-3/4: one serialized, main-approved query amendment.
                if (path.name == "T21b-implement-negotiated-protocol-compatibility.md"
                        and lane == "contracts" and owned == "host/rrv2/transport/server.py"):
                    dependencies = re.search(r'^Depends on: (.*)$', text, re.MULTILINE)
                    assert dependencies and "T06b" in dependencies.group(1).split(", ")
                    providers = list(path.parent.glob("T06b-*.md"))
                    assert len(providers) == 1
                    assert re.search(r'^Status: done \| Lane: network \|',
                                     providers[0].read_text(), re.MULTILINE)
                    expected = "contracts"
                # REQ-T05a-1: the exact planned receipt provider is serialized
                # after T21c and before the next host transport owner, T07b.
                elif (path.name == "T21d-maintain-shared-fixtures-and-migration-assertions.md"
                        and lane == "contracts" and owned == "host/rrv2/transport/server.py"):
                    dependencies = re.search(r'^Depends on: (.*)$', text, re.MULTILINE)
                    assert dependencies and "T21c" in dependencies.group(1).split(", ")
                    prerequisites = list(path.parent.glob("T21c-*.md"))
                    assert len(prerequisites) == 1
                    # Planned metadata is valid before T21c/T21d complete. Only
                    # the previous network provider must already be done.
                    assert re.search(r'^Status: [a-z-]+ \| Lane: contracts \|',
                                     prerequisites[0].read_text(), re.MULTILINE)
                    providers = list(path.parent.glob("T06b-*.md"))
                    assert len(providers) == 1
                    assert re.search(r'^Status: done \| Lane: network \|',
                                     providers[0].read_text(), re.MULTILINE)
                    successors = list(path.parent.glob("T07b-*.md"))
                    assert len(successors) == 1
                    successor = successors[0].read_text()
                    assert re.search(r'^Status: [a-z-]+ \| Lane: network \|',
                                     successor, re.MULTILINE)
                    dependencies = re.search(r'^Depends on: (.*)$', successor, re.MULTILINE)
                    assert dependencies and "T21d" in dependencies.group(1).split(", ")
                    expected = "contracts"
                # M19: two exact read providers, after the completed network
                # owner and before API through the approved descendant chain.
                elif (path.name == "T21d-maintain-shared-fixtures-and-migration-assertions.md"
                        and owned in ("host/rrv2/api/client.py", "host/rrv2/transport/diagnostics.py")):
                    assert lane == "contracts"
                    assert len(list(path.parent.glob("T21d-*.md"))) == 1
                    for task, required_lane, predecessor, status in (
                            ("T09b", "network", None, "done"),
                            ("T12b", "mapping", "T21d", "[a-z-]+"),
                            ("T13a", "mapping", "T12b", "[a-z-]+"),
                            ("T11c", "control", "T13a", "[a-z-]+"),
                            ("T18a", "control", "T11c", "[a-z-]+")):
                        cards = list(path.parent.glob(task + "-*.md"))
                        assert len(cards) == 1
                        related = cards[0].read_text()
                        assert re.search(r'^Status: ' + status + r' \| Lane: ' + required_lane + r' \|',
                                         related, re.MULTILINE)
                        if predecessor:
                            dependencies = re.search(r'^Depends on: (.*)$', related, re.MULTILINE)
                            assert dependencies and predecessor in dependencies.group(1).split(", ")
                    expected = "contracts"
                # REQ-T21d-M14-1: only the serialized deferred-mapping boundary.
                elif (path.name == "T21d-maintain-shared-fixtures-and-migration-assertions.md"
                        and lane == "contracts" and owned in (
                            "host/rrv2/mapping/state.py", "host/rrv2/mapping/live_map.py")):
                    assert len(list(path.parent.glob("T21d-*.md"))) == 1
                    dependencies = re.search(r'^Depends on: (.*)$', text, re.MULTILINE)
                    assert dependencies and "T12a" in dependencies.group(1).split(", ")
                    for task, status, predecessor in (("T12a", "done", None),
                                                       ("T12b", "[a-z-]+", "T21d")):
                        cards = list(path.parent.glob(task + "-*.md"))
                        assert len(cards) == 1
                        related = cards[0].read_text()
                        assert re.search(r'^Status: ' + status + r' \| Lane: mapping \|',
                                         related, re.MULTILINE)
                        if predecessor:
                            dependencies = re.search(r'^Depends on: (.*)$', related, re.MULTILINE)
                            assert dependencies and predecessor in dependencies.group(1).split(", ")
                    expected = "contracts"
                # REQ-T21d-M3-2: three exact legacy-quality control ports, with
                # completed prior owner and the entire approved serialization.
                elif (path.name == "T12b-implement-time-domains-odometry-gaps-and-frames.md"
                        and lane == "mapping" and owned in (
                            "host/rrv2/control/mission.py", "host/rrv2/control/handles.py",
                            "host/rrv2/control/state.py")):
                    assert len(list(path.parent.glob("T12b-*.md"))) == 1
                    dependencies = re.search(r'^Depends on: (.*)$', text, re.MULTILINE)
                    assert dependencies and "T05a" in dependencies.group(1).split(", ")
                    for task, required_lane, predecessor, status in (
                            ("T05a", "control", None, "done"),
                            ("T07b", "network", "T12b", "[a-z-]+"),
                            ("T05b", "control", "T07b", "[a-z-]+")):
                        cards = list(path.parent.glob(task + "-*.md"))
                        assert len(cards) == 1
                        related = cards[0].read_text()
                        assert re.search(r'^Status: ' + status + r' \| Lane: ' + required_lane + r' \|',
                                         related, re.MULTILINE)
                        if predecessor:
                            dependencies = re.search(r'^Depends on: (.*)$', related, re.MULTILINE)
                            assert dependencies and predecessor in dependencies.group(1).split(", ")
                    expected = "mapping"
                assert lane == expected, f"{path.name}: {owned} belongs to {expected}"
            if owned.startswith("host/fleet_"):
                assert owned == "host/fleet_protocol.py" and lane == "contracts"
            if owned.startswith("host/tests/foundation/"):
                assert lane == "contracts"


@pytest.mark.parametrize("case", ["approved", "other_card", "other_lane", "other_file",
                                  "directory", "missing_dependency", "unfinished_provider",
                                  "missing_provider", "legacy_shim", "control_grant"])
def test_negotiated_query_exception_is_exact(tmp_path, monkeypatch, case):
    cards = tmp_path / "docs/plan/tasks"
    cards.mkdir(parents=True)
    name = "T21b-implement-negotiated-protocol-compatibility.md"
    lane, owned, dependency, provider = "contracts", "host/rrv2/transport/server.py", "T04a, T06b", "done"
    if case == "other_card": name = "T21c-example.md"
    elif case == "other_lane": lane = "mapping"
    elif case == "other_file": owned = "host/rrv2/transport/diagnostics.py"
    elif case == "directory": owned = "host/rrv2/transport/**"
    elif case == "missing_dependency": dependency = "T04a"
    elif case == "unfinished_provider": provider = "review"
    elif case == "legacy_shim": owned = "host/fleet_server.py"
    elif case == "control_grant": owned = "host/rrv2/control/mission.py"
    (cards / name).write_text(f"Status: in-progress | Lane: {lane} | Branch: task/T21b\n"
                             f"Depends on: {dependency}\n\nOwns (may edit):\n- `{owned}`\n\n")
    if case != "missing_provider":
        (cards / "T06b-example.md").write_text(
            f"Status: {provider} | Lane: network | Branch: task/T06b\n\nOwns (may edit):\n\n")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    if case == "approved":
        test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
    else:
        with pytest.raises(AssertionError):
            test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()



@pytest.mark.parametrize("case", [
    "approved_planned", "approved_reviewed_prerequisite", "other_card", "other_lane",
    "other_file", "directory", "missing_dependency", "dependency_substring",
    "unfinished_provider", "missing_provider", "wrong_provider_lane", "duplicate_provider",
    "missing_prerequisite", "wrong_prerequisite_lane", "duplicate_prerequisite",
    "missing_successor", "wrong_successor_lane", "duplicate_successor",
    "missing_serialization", "serialization_substring", "legacy_shim", "control_grant",
    "additional_grant",
])
def test_planned_receipt_exception_requires_exact_serialization(tmp_path, monkeypatch, case):
    cards = tmp_path / "docs/plan/tasks"
    cards.mkdir(parents=True)
    name = "T21d-maintain-shared-fixtures-and-migration-assertions.md"
    lane, owned, dependency = "contracts", ["host/rrv2/transport/server.py"], "T21c"
    if case == "other_card": name = "T21e-example.md"
    elif case == "other_lane": lane = "mapping"
    elif case == "other_file": owned = ["host/rrv2/transport/diagnostics.py"]
    elif case == "directory": owned = ["host/rrv2/transport/**"]
    elif case == "missing_dependency": dependency = "T21b"
    elif case == "dependency_substring": dependency = "T21c-extra"
    elif case == "legacy_shim": owned = ["host/fleet_server.py"]
    elif case == "control_grant": owned = ["host/rrv2/control/mission.py"]
    elif case == "additional_grant": owned.append("host/rrv2/control/mission.py")

    def card(filename, status, lane, dependencies="none", paths=()):
        (cards / filename).write_text(
            f"Status: {status} | Lane: {lane} | Branch: task/{filename.split('-')[0]}\n"
            f"Depends on: {dependencies}\n\nOwns (may edit):\n"
            + "".join(f"- `{path}`\n" for path in paths) + "\n")

    card(name, "todo", lane, dependency, owned)
    if case != "missing_provider":
        card("T06b-example.md", "review" if case == "unfinished_provider" else "done",
             "mapping" if case == "wrong_provider_lane" else "network")
    if case == "duplicate_provider": card("T06b-duplicate.md", "done", "network")
    if case != "missing_prerequisite":
        card("T21c-example.md", "review" if case == "approved_reviewed_prerequisite" else "todo",
             "mapping" if case == "wrong_prerequisite_lane" else "contracts")
    if case == "duplicate_prerequisite": card("T21c-duplicate.md", "todo", "contracts")
    if case != "missing_successor":
        serial = "T07a" if case == "missing_serialization" else (
            "T07a, T21d-extra" if case == "serialization_substring" else "T07a, T21d")
        card("T07b-example.md", "todo", "mapping" if case == "wrong_successor_lane" else "network", serial)
    if case == "duplicate_successor": card("T07b-duplicate.md", "todo", "network", "T07a, T21d")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    if case.startswith("approved_"):
        test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
    else:
        with pytest.raises(AssertionError):
            test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()


def test_legacy_launcher_help_is_headless_and_cwd_independent(tmp_path):
    result = subprocess.run([sys.executable, "-B", str(HOST / "fleet_server.py"), "--help"],
                            cwd=tmp_path, check=True, capture_output=True, text=True, timeout=30)
    assert "--headless" in result.stdout and "--demo" in result.stdout
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("case", [
    "approved_planned", "approved_review", "other_card", "other_lane", "other_file",
    "directory", "legacy_shim", "additional_grant", "duplicate_owner",
    "missing_dependency", "dependency_substring", "missing_provider", "duplicate_provider",
    "wrong_provider_lane", "unfinished_provider", "missing_network", "duplicate_network",
    "wrong_network_lane", "missing_network_dependency", "network_dependency_substring",
    "missing_control", "duplicate_control", "wrong_control_lane",
    "missing_control_dependency", "control_dependency_substring",
])
def test_legacy_quality_exception_requires_exact_serialization(tmp_path, monkeypatch, case):
    cards = tmp_path / "docs/plan/tasks"
    cards.mkdir(parents=True)
    name = "T12b-implement-time-domains-odometry-gaps-and-frames.md"
    lane, dependency = "mapping", "T05a"
    paths = ["host/rrv2/control/mission.py", "host/rrv2/control/handles.py", "host/rrv2/control/state.py"]
    if case == "other_card": name = "T12a-example.md"
    elif case == "other_lane": lane = "contracts"
    elif case == "other_file": paths = ["host/rrv2/control/authority.py"]
    elif case == "directory": paths = ["host/rrv2/control/**"]
    elif case == "legacy_shim": paths = ["host/fleet_server.py"]
    elif case == "additional_grant": paths.append("host/rrv2/control/authority.py")
    elif case == "missing_dependency": dependency = "T21d"
    elif case == "dependency_substring": dependency = "T05a-extra"
    def card(filename, status, lane, dependency="none", paths=()):
        (cards / filename).write_text(
            f"Status: {status} | Lane: {lane} | Branch: task/{filename.split('-')[0]}\n"
            f"Depends on: {dependency}\n\nOwns (may edit):\n"
            + "".join(f"- `{path}`\n" for path in paths) + "\n")
    card(name, "review" if case == "approved_review" else "todo", lane, dependency, paths)
    if case == "duplicate_owner": card("T12b-duplicate.md", "todo", "mapping", "T05a")
    if case != "missing_provider":
        card("T05a-example.md", "review" if case == "unfinished_provider" else "done",
             "mapping" if case == "wrong_provider_lane" else "control")
    if case == "duplicate_provider": card("T05a-duplicate.md", "done", "control")
    if case != "missing_network":
        card("T07b-example.md", "blocked", "contracts" if case == "wrong_network_lane" else "network",
             "T21d" if case == "missing_network_dependency" else
             "T12b-extra" if case == "network_dependency_substring" else "T12b")
    if case == "duplicate_network": card("T07b-duplicate.md", "todo", "network", "T12b")
    if case != "missing_control":
        card("T05b-example.md", "blocked", "network" if case == "wrong_control_lane" else "control",
             "T05a" if case == "missing_control_dependency" else
             "T07b-extra" if case == "control_dependency_substring" else "T07b")
    if case == "duplicate_control": card("T05b-duplicate.md", "todo", "control", "T07b")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    if case.startswith("approved_"):
        test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
    else:
        with pytest.raises(AssertionError):
            test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()


@pytest.mark.parametrize("owned", ["state.py", "live_map.py"])
@pytest.mark.parametrize("case", [
    "approved_planned", "approved_review", "other_card", "other_lane", "other_file",
    "directory", "legacy_shim", "additional_grant", "duplicate_owner",
    "missing_dependency", "dependency_substring", "missing_provider", "duplicate_provider",
    "wrong_provider_lane", "unfinished_provider", "missing_successor", "duplicate_successor",
    "wrong_successor_lane", "missing_successor_dependency", "successor_dependency_substring",
])
def test_deferred_mapping_exception_requires_exact_serialization(tmp_path, monkeypatch, owned, case):
    cards=tmp_path / "docs/plan/tasks";cards.mkdir(parents=True)
    name="T21d-maintain-shared-fixtures-and-migration-assertions.md"
    lane,dependency="contracts","T12a"
    paths=["host/rrv2/mapping/"+owned]
    if case=="other_card":name="T21c-example.md"
    elif case=="other_lane":lane="network"
    elif case=="other_file":paths=["host/rrv2/mapping/geometry.py"]
    elif case=="directory":paths=["host/rrv2/mapping/**"]
    elif case=="legacy_shim":paths=["host/fleet_server.py"]
    elif case=="additional_grant":paths.append("host/rrv2/mapping/geometry.py")
    elif case=="missing_dependency":dependency="T21c"
    elif case=="dependency_substring":dependency="T12a-extra"
    def card(filename,status,lane,dependency="none",paths=()):
        (cards/filename).write_text(f"Status: {status} | Lane: {lane} | Branch: task/{filename.split('-')[0]}\n"
            f"Depends on: {dependency}\n\nOwns (may edit):\n"+"".join(f"- `{p}`\n" for p in paths)+"\n")
    card(name,"review" if case=="approved_review" else "todo",lane,dependency,paths)
    if case=="duplicate_owner":card("T21d-duplicate.md","todo","contracts","T12a")
    if case!="missing_provider":card("T12a-example.md","review" if case=="unfinished_provider" else "done",
        "contracts" if case=="wrong_provider_lane" else "mapping")
    if case=="duplicate_provider":card("T12a-duplicate.md","done","mapping")
    if case!="missing_successor":card("T12b-example.md","todo",
        "contracts" if case=="wrong_successor_lane" else "mapping",
        "T12a" if case=="missing_successor_dependency" else "T21d-extra" if case=="successor_dependency_substring" else "T21d")
    if case=="duplicate_successor":card("T12b-duplicate.md","todo","mapping","T21d")
    monkeypatch.setattr(sys.modules[__name__],"ROOT",tmp_path)
    if case.startswith("approved_"):test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
    else:
        with pytest.raises(AssertionError):test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()


@pytest.mark.parametrize("owned", ["host/rrv2/api/client.py", "host/rrv2/transport/diagnostics.py"])
@pytest.mark.parametrize("case", [
    "approved_planned", "approved_review", "other_card", "other_lane", "native_owner_lane",
    "other_file", "directory", "additional_grant", "legacy_shim", "duplicate_owner",
    "missing_prior", "duplicate_prior", "unfinished_prior", "wrong_prior_lane",
] + [f"{kind}_{task}" for task in ("T12b", "T13a", "T11c", "T18a")
     for kind in ("missing", "duplicate", "lane", "dependency", "substring")])
def test_persistent_read_exception_requires_exact_serialization(tmp_path, monkeypatch, owned, case):
    cards = tmp_path / "docs/plan/tasks"
    cards.mkdir(parents=True)
    name = "T21d-maintain-shared-fixtures-and-migration-assertions.md"
    lane = "contracts"
    paths = [owned]
    if case == "other_card": name = "T21c-example.md"
    elif case == "other_lane": lane = "validation"
    elif case == "native_owner_lane": lane = "control" if "/api/" in owned else "network"
    elif case == "other_file": paths = [str(Path(owned).parent / "other.py")]
    elif case == "directory": paths = [str(Path(owned).parent / "**")]
    elif case == "additional_grant": paths.append("host/rrv2/transport/backpressure.py")
    elif case == "legacy_shim": paths = ["host/fleet_server.py"]
    def card(filename, status, lane, dependency="none", paths=()):
        (cards / filename).write_text(f"Status: {status} | Lane: {lane} | Branch: task/{filename.split('-')[0]}\n"
            f"Depends on: {dependency}\n\nOwns (may edit):\n" + "".join(f"- `{p}`\n" for p in paths) + "\n")
    card(name, "review" if case == "approved_review" else "todo", lane, paths=paths)
    if case == "duplicate_owner": card("T21d-duplicate.md", "todo", "contracts")
    if case != "missing_prior":
        card("T09b-example.md", "review" if case == "unfinished_prior" else "done",
             "contracts" if case == "wrong_prior_lane" else "network")
    if case == "duplicate_prior": card("T09b-duplicate.md", "done", "network")
    for task, lane, predecessor in (("T12b", "mapping", "T21d"), ("T13a", "mapping", "T12b"),
                                    ("T11c", "control", "T13a"), ("T18a", "control", "T11c")):
        if case != f"missing_{task}":
            card(task + "-example.md", "todo", "contracts" if case == f"lane_{task}" else lane,
                 "none" if case == f"dependency_{task}" else
                 predecessor + "-extra" if case == f"substring_{task}" else predecessor)
        if case == f"duplicate_{task}": card(task + "-duplicate.md", "todo", lane, predecessor)
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    if case.startswith("approved_"):
        test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
    else:
        with pytest.raises(AssertionError):
            test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims()
