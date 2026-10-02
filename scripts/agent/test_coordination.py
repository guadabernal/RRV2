"""Tests run only in disposable repositories; no RRV2 services or hardware."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import coordination as c


def card(id, lane, deps=(), owns=(), status="todo"):
    path = f"docs/plan/tasks/{id}-example.md"
    decision = f"docs/plan/decisions/{id}/DECISIONS.md"
    all_owns = [*owns, path, decision]
    text = f"""# {id} – Example

Status: {status} | Lane: {lane} | Branch: task/{id}
Depends on: {', '.join(deps) or 'none'}
Original task: {int(id[1:3])}

Owns (may edit):
""" + "\n".join(f"- `{p}`" for p in all_owns) + """

Reads (context only):
- `AGENTS.md`

Must not edit:
- Anything outside Owns.

Goal: A coherent test task.
Baseline findings: Test fixture only.
Acceptance criteria:
- Add meaningful tests.
- Verify behavior.
- Check ownership.
Tags: tooling

## Blocked / Requests
- None.

## Handoff Notes
- Done: None.
- Next: Start.
- Gotchas: None.
- Branch state: Not created.
"""
    return path, text


class Patterns(unittest.TestCase):
    def test_patterns_and_symbolic_overlap(self):
        self.assertTrue(c.matches("src/network/socket.cpp", "src/network/**"))
        self.assertFalse(c.matches("src/networking/a.cpp", "src/network/**"))
        self.assertFalse(c.matches("src/network", "src/network/**"))
        self.assertTrue(c.overlaps("src/network/**", "src/network/socket.cpp"))
        self.assertTrue(c.overlaps("src/network/**", "src/network/socket/**"))
        self.assertFalse(c.overlaps("src/network/**", "src/camera/**"))
        for value in ("../bad", "/bad", "src/*", "src//bad", "src/./bad"):
            self.assertFalse(c.valid_pattern(value), value)

    def test_cycle_and_missing_dependency(self):
        with self.assertRaises(c.PlanError):
            c.ancestors({"T01a": {"deps": ["T02a"]}, "T02a": {"deps": ["T01a"]}})
        with self.assertRaises(c.PlanError):
            c.ancestors({"T01a": {"deps": ["T02a"]}})

    def test_card_requires_explicit_metadata(self):
        path, text = card("T06a", "network", owns=["src/network/**"])
        self.assertEqual(c.parse_card(path, text)["owns"][0], "src/network/**")
        with self.assertRaises(c.PlanError):
            c.parse_card(path, text.replace("src/network/**", "../other/**"))


class GitWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rrv2-coordination-")
        self.parent = Path(self.temp.name)
        self.repo = self.parent / "RRV2"
        self.repo.mkdir()
        self.g("init", "-b", "main")
        self.g("config", "user.name", "Coordination test")
        self.g("config", "user.email", "coordination@example.invalid")
        self.g("config", "commit.gpgsign", "false")
        self.g("config", "core.hooksPath", str(self.parent / "no-hooks"))
        self.write("AGENTS.md", "Test repository only.\n")
        self.write("outside.txt", "baseline\n")
        self.write("src/network/a.cpp", "baseline\n")

    def tearDown(self):
        self.temp.cleanup()

    def g(self, *args, root=None):
        return c.git(root or self.repo, *args).stdout.strip()

    def write(self, path, text, root=None):
        target = (root or self.repo) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def add_card(self, id, lane, deps=(), owns=(), status="todo"):
        path, text = card(id, lane, deps, owns, status)
        self.write(path, text)
        self.write(f"docs/plan/decisions/{id}/DECISIONS.md", "# Decisions\n")
        return path

    def commit(self, message="fixture", root=None):
        self.g("add", ".", root=root)
        self.g("commit", "-m", message, root=root)
        return self.g("rev-parse", "HEAD", root=root)

    def setup_lanes(self):
        self.add_card("T02g", "foundation", status="done")
        self.add_card("T06a", "network", ["T02g"], ["src/network/**"], "ready")
        self.add_card("T06b", "network", ["T06a"], ["src/network/**"])
        self.add_card("T19a", "camera", ["T02g"], ["src/camera/**"], "ready")
        return self.commit()

    def test_deferred_task_cannot_start_even_with_done_dependencies(self):
        self.setup_lanes()
        self.add_card("T06a", "network", ["T02g"], ["src/network/**"], "deferred")
        self.commit()
        with self.assertRaisesRegex(c.PlanError, "status on main is deferred"):
            c.start_task(self.repo, "T06a")
        self.assertFalse((self.parent / "RRV2-T06a").exists())
        self.assertFalse((c.common_dir(self.repo) / "rrv2-agent-lanes/network.json").exists())
        self.assertFalse((c.common_dir(self.repo) / "rrv2-agent-start.lock").exists())

    def test_bootstrap_missing_on_main(self):
        self.commit()
        with self.assertRaisesRegex(c.PlanError, "No task cards"):
            c.start_task(self.repo, "T01a")
        self.assertFalse((c.common_dir(self.repo) / "rrv2-agent-start.lock").exists())

    def test_start_uses_main_commits_status_and_checks_ownership(self):
        sha = self.setup_lanes()
        self.g("switch", "-c", "plan/setup")
        self.write("unrelated-setup.txt", "not on main\n")
        self.commit("setup-only")
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        wt = self.parent / "RRV2-T06a"
        self.assertEqual(self.g("rev-parse", "HEAD^", root=wt), sha)
        self.assertEqual(self.g("branch", "--show-current", root=wt), "task/T06a")
        self.assertFalse((wt / "unrelated-setup.txt").exists())
        self.assertIn("Status: in-progress", (wt / "docs/plan/tasks/T06a-example.md").read_text())
        self.assertEqual(self.g("status", "--porcelain", root=wt), "")
        with contextlib.redirect_stdout(io.StringIO()):
            c.check_ownership(wt, "T06a")

    def test_disjoint_lanes_can_start_and_same_lane_cannot(self):
        self.setup_lanes()
        self.add_card("T06c", "network", ["T02g"], ["src/network/other/**"], "ready")
        self.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
            c.start_task(self.repo, "T19a")
        with self.assertRaisesRegex(c.PlanError, "occupied"):
            c.start_task(self.repo, "T06c")
        with self.assertRaisesRegex(c.PlanError, "Dependencies"):
            c.start_task(self.repo, "T06b")

    def test_phase_zero_excludes_every_other_task(self):
        self.add_card("T01a", "foundation", status="ready")
        self.add_card("T02g", "foundation", ["T01a"])
        self.add_card("T06a", "network", owns=["src/network/**"], status="ready")
        self.add_card("T01b", "foundation", status="ready")
        self.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T01a")
        with self.assertRaisesRegex(c.PlanError, "Phase 0"):
            c.start_task(self.repo, "T06a")
        with self.assertRaisesRegex(c.PlanError, "occupied"):
            c.start_task(self.repo, "T01b")

    def test_launcher_rejects_cross_lane_path_overlap(self):
        self.setup_lanes()
        self.add_card("T19b", "camera", ["T02g"], ["src/network/**"], "ready")
        self.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        with self.assertRaisesRegex(c.PlanError, "Ownership overlaps"):
            c.start_task(self.repo, "T19b")

    def test_owned_edits_pass_and_untracked_outside_fails(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        wt = self.parent / "RRV2-T06a"
        self.write("src/network/new.cpp", "owned\n", wt)
        with contextlib.redirect_stdout(io.StringIO()):
            c.check_ownership(wt, "T06a")
        self.write("host/unowned.py", "unowned\n", wt)
        with self.assertRaisesRegex(c.PlanError, "host/unowned.py"):
            c.check_ownership(wt, "T06a")

    def test_unrelated_main_advance_is_not_a_task_violation(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        self.write("outside.txt", "integrator change on main\n")
        self.commit("main advanced")
        with contextlib.redirect_stdout(io.StringIO()):
            c.check_ownership(self.parent / "RRV2-T06a", "T06a")

    def test_committed_rename_checks_both_sides(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        wt = self.parent / "RRV2-T06a"
        self.g("mv", "outside.txt", "src/network/renamed.cpp", root=wt)
        self.commit(root=wt)
        with self.assertRaisesRegex(c.PlanError, "outside.txt"):
            c.check_ownership(wt, "T06a")

    def test_staged_change_cannot_hide_behind_reverse_unstaged_edit(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        wt = self.parent / "RRV2-T06a"
        self.write("outside.txt", "staged modification\n", wt)
        self.g("add", "outside.txt", root=wt)
        self.write("outside.txt", "baseline\n", wt)
        with self.assertRaisesRegex(c.PlanError, "outside.txt"):
            c.check_ownership(wt, "T06a")

    def test_card_cannot_widen_its_own_allowlist(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        wt = self.parent / "RRV2-T06a"
        path = wt / "docs/plan/tasks/T06a-example.md"
        path.write_text(path.read_text().replace("- `src/network/**`", "- `src/**`"))
        with self.assertRaisesRegex(c.PlanError, "authoritative owns"):
            c.check_ownership(wt, "T06a")

    def test_launcher_fails_closed_on_scheduler_lock(self):
        self.setup_lanes()
        lock = c.common_dir(self.repo) / "rrv2-agent-start.lock"
        lock.mkdir()
        with self.assertRaisesRegex(c.PlanError, "Scheduler lock"):
            c.start_task(self.repo, "T06a")
        self.assertTrue(lock.exists())

    def test_release_requires_merge_done_and_removed_worktree(self):
        self.setup_lanes()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, "T06a")
        with self.assertRaisesRegex(c.PlanError, "done"):
            c.release_task(self.repo, "T06a")
        self.g("merge", "--no-ff", "task/T06a", "-m", "integrate")
        path = self.repo / "docs/plan/tasks/T06a-example.md"
        path.write_text(path.read_text().replace("Status: in-progress", "Status: done"))
        self.commit("mark done")
        with self.assertRaisesRegex(c.PlanError, "Remove the task worktree"):
            c.release_task(self.repo, "T06a")
        self.g("worktree", "remove", str(self.parent / "RRV2-T06a"))
        with contextlib.redirect_stdout(io.StringIO()):
            c.release_task(self.repo, "T06a")
        self.assertFalse((c.common_dir(self.repo) / "rrv2-agent-lanes/network.json").exists())

    def test_shell_entry_points_in_disposable_repo(self):
        self.setup_lanes()
        script_dir = Path(__file__).resolve().parent
        started = subprocess.run([str(script_dir / "new-task.sh"), "T06a"], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(started.returncode, 0, started.stderr)
        checked = subprocess.run([str(script_dir / "check-ownership.sh"), "T06a"], cwd=self.parent / "RRV2-T06a", capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        usage = subprocess.run([str(script_dir / "new-task.sh")], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(usage.returncode, 2)


class CompletePlan(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rrv2-plan-validation-")
        self.root = Path(self.temp.name)
        actual = Path(__file__).resolve().parents[2]
        shutil.copytree(actual / "docs/plan", self.root / "docs/plan")
        # These tests mutate a planning-state fixture, not the live scheduler.
        # A task worktree intentionally has newer card status than ROADMAP;
        # main also advances through review/done. Preserve current topology
        # and ownership, but normalize only this disposable copy's statuses.
        roadmap = self.root / "docs/plan/ROADMAP.md"
        ledger = roadmap.read_text()
        for task in c.cards(self.root).values():
            status = "todo" if task["deps"] else "ready"
            path = self.root / task["path"]
            path.write_text(re.sub(r"^Status: \S+", "Status: " + status,
                                   path.read_text(), count=1, flags=re.M))
            ledger = re.sub(r"(^\| " + task["id"] + r" \| [a-z-]+ \| )[a-z-]+",
                            lambda m: m[1] + status, ledger, flags=re.M)
        roadmap.write_text(ledger)

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_plan_validates(self):
        with contextlib.redirect_stdout(io.StringIO()) as result:
            c.validate(self.root)
        self.assertIn("originals 1–21", result.getvalue())

    def test_deferred_status_validates_without_completing_dependencies(self):
        path = next((self.root / "docs/plan/tasks").glob("T13b-*.md"))
        path.write_text(path.read_text().replace("Status: todo", "Status: deferred", 1))
        roadmap = self.root / "docs/plan/ROADMAP.md"
        roadmap.write_text(roadmap.read_text().replace("| T13b | mapping | todo |", "| T13b | mapping | deferred |"))
        with contextlib.redirect_stdout(io.StringIO()):
            c.validate(self.root)
        self.assertEqual(c.cards(self.root)["T13b"]["status"], "deferred")

    def test_concurrent_overlap_is_rejected(self):
        path = next((self.root / "docs/plan/tasks").glob("T19a-*.md"))
        path.write_text(path.read_text().replace("- `src/camera/**`", "- `src/network/**`"))
        with self.assertRaisesRegex(c.PlanError, "Concurrent ownership overlap"):
            c.validate(self.root)

    def test_missing_original_coverage_is_rejected(self):
        for path in (self.root / "docs/plan/tasks").glob("T20*.md"):
            path.unlink()
        with self.assertRaises(c.PlanError):
            c.validate(self.root)

    def test_stale_mermaid_graph_is_rejected(self):
        path = self.root / "docs/plan/ROADMAP.md"
        path.write_text(path.read_text().replace("  T01a --> T02a\n", ""))
        with self.assertRaisesRegex(c.PlanError, "Mermaid edges"):
            c.validate(self.root)

    def test_stale_overlap_proof_is_rejected(self):
        path = self.root / "docs/plan/ROADMAP.md"
        path.write_text(re.sub(r"(\| camera / contracts \| )\d+", r"\g<1>99999", path.read_text()))
        with self.assertRaisesRegex(c.PlanError, "overlap proof"):
            c.validate(self.root)

    def test_integrator_can_report_active_status_without_editing_card(self):
        path = self.root / "docs/plan/ROADMAP.md"
        path.write_text(path.read_text().replace("| T01a | foundation | ready |", "| T01a | foundation | in-progress |"))
        with contextlib.redirect_stdout(io.StringIO()):
            c.validate(self.root)
        current = next((self.root / "docs/plan/tasks").glob("T01a-*.md"))
        self.assertIn("Status: ready", current.read_text())

    def test_roadmap_cannot_claim_unmerged_task_done(self):
        path = self.root / "docs/plan/ROADMAP.md"
        path.write_text(path.read_text().replace("| T01a | foundation | ready |", "| T01a | foundation | done |"))
        with self.assertRaisesRegex(c.PlanError, "metadata mismatch"):
            c.validate(self.root)


if __name__ == "__main__":
    unittest.main()
