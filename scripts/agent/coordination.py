#!/usr/bin/env python3
"""Repository-only task scheduling, ownership checks, and plan validation.

No third-party dependencies. Ownership comes from task cards on main, never
from a task branch's potentially edited allowlist. No command merges code.
"""
from __future__ import annotations

import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

TASK_ID = re.compile(r"T\d{2}[a-z]\Z")
STATUSES = {"todo", "ready", "in-progress", "review", "done", "blocked", "deferred"}
GATE = "T02g"


class PlanError(Exception):
    pass


def git(root, *args, check=True):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if check and result.returncode:
        raise PlanError(result.stderr.strip() or result.stdout.strip() or f"git {args} failed")
    return result


def repository():
    return Path(git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip())


def valid_pattern(pattern):
    stem = pattern[:-3] if pattern.endswith("/**") else pattern
    return bool(stem) and not stem.startswith("/") and not any(
        p in ("..", ".", "") for p in stem.split("/")
    ) and not any(c in stem for c in "*?[]\\")


def matches(path, pattern):
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-3] + "/")
    return path == pattern


def overlaps(a, b):
    """Exact paths and directory/** prefixes make overlap decidable."""
    if a == b:
        return True
    if a.endswith("/**") and b.endswith("/**"):
        x, y = a[:-3], b[:-3]
        return x.startswith(y + "/") or y.startswith(x + "/")
    if a.endswith("/**"):
        return matches(b, a)
    if b.endswith("/**"):
        return matches(a, b)
    return False


def parse_card(path, text):
    name = PurePosixPath(path).name
    id = name.split("-", 1)[0]
    if not TASK_ID.fullmatch(id):
        raise PlanError(f"Invalid task filename: {path}")
    meta = re.search(r"^Status: (\S+) \| Lane: ([a-z-]+) \| Branch: (\S+)$", text, re.M)
    dep = re.search(r"^Depends on: (.+)$", text, re.M)
    original = re.search(r"^Original task: (\d+)$", text, re.M)
    own = re.search(r"^Owns \(may edit\):\n(.*?)\nReads \(context only\):", text, re.M | re.S)
    if not all((meta, dep, original, own)):
        raise PlanError(f"Incomplete metadata: {path}")
    status, lane, branch = meta.groups()
    deps = [] if dep[1] == "none" else [s.strip() for s in dep[1].split(",")]
    owns = re.findall(r"^- `([^`]+)`$", own[1], re.M)
    if status not in STATUSES or branch != f"task/{id}" or not owns:
        raise PlanError(f"Invalid status/branch/ownership: {path}")
    if any(not valid_pattern(p) for p in owns):
        raise PlanError(f"Only exact paths and directory/** are allowed: {path}")
    if any(not TASK_ID.fullmatch(d) for d in deps) or len(set(deps)) != len(deps):
        raise PlanError(f"Invalid dependency list: {path}")
    return dict(id=id, path=path, status=status, lane=lane, branch=branch,
                deps=deps, owns=owns, original=int(original[1]), text=text)


def cards(root, ref=None):
    if ref:
        paths = git(root, "ls-tree", "-r", "--name-only", ref, "--", "docs/plan/tasks").stdout.splitlines()
        pairs = [(p, git(root, "show", f"{ref}:{p}").stdout) for p in paths if p.endswith(".md")]
    else:
        pairs = [(str(p.relative_to(root)), p.read_text()) for p in sorted((root / "docs/plan/tasks").glob("*.md"))]
    result = {}
    for path, text in pairs:
        card = parse_card(path, text)
        if card["id"] in result:
            raise PlanError(f"Duplicate task ID: {card['id']}")
        result[card["id"]] = card
    if not result:
        raise PlanError("No task cards found. Integrate plan/setup into main before starting a task.")
    return result


def ancestors(all_cards):
    seen, visiting = {}, set()

    def visit(id):
        if id in seen:
            return seen[id]
        if id in visiting:
            raise PlanError(f"Dependency cycle at {id}")
        if id not in all_cards:
            raise PlanError(f"Unknown dependency {id}")
        visiting.add(id)
        value = set()
        for dep in all_cards[id]["deps"]:
            value.add(dep)
            value.update(visit(dep))
        visiting.remove(id)
        seen[id] = value
        return value

    for id in all_cards:
        visit(id)
    return seen


def concurrent(a, b, ancestry):
    # Phase 0 and cards within one lane are always exclusive, even if a
    # dependency edge were accidentally omitted. Scheduler enforces this too.
    return a["lane"] != b["lane"] and "foundation" not in (a["lane"], b["lane"]) and \
        a["id"] not in ancestry[b["id"]] and b["id"] not in ancestry[a["id"]]


def validate(root):
    all_cards = cards(root)
    ancestry = ancestors(all_cards)
    if {c["original"] for c in all_cards.values()} != set(range(1, 22)):
        raise PlanError("Original tasks 1–21 must all be covered")
    for c in all_cards.values():
        if c["original"] != int(c["id"][1:3]):
            raise PlanError(f"Original task mismatch: {c['id']}")
        if c["lane"] != "foundation" and GATE not in ancestry[c["id"]]:
            raise PlanError(f"Missing Phase 0 dependency: {c['id']}")
        if c["path"] not in c["owns"]:
            raise PlanError(f"Card does not own its own handoff: {c['id']}")
        decision = f"docs/plan/decisions/{c['id']}/DECISIONS.md"
        if decision not in c["owns"] or not (root / decision).is_file():
            raise PlanError(f"Missing decision inbox: {c['id']}")
        required = ["Goal:", "Acceptance criteria:", "Tags:", "Baseline findings", "## Blocked / Requests", "## Handoff Notes", "- Done:", "- Next:", "- Gotchas:", "- Branch state:", "Must not edit:"]
        if any(r not in c["text"] for r in required):
            raise PlanError(f"Incomplete card: {c['id']}")
        acceptance = c["text"].split("Acceptance criteria:", 1)[1].split("Tags:", 1)[0]
        if len(re.findall(r"^- ", acceptance, re.M)) < 3 or "test" not in acceptance.lower():
            raise PlanError(f"Missing testable acceptance: {c['id']}")
        if c["status"] == "done" and any(all_cards[d]["status"] != "done" for d in c["deps"]):
            raise PlanError(f"Done task has unfinished dependency: {c['id']}")
        if c["status"] in ("ready", "in-progress", "review") and any(all_cards[d]["status"] != "done" for d in c["deps"]):
            raise PlanError(f"Prematurely runnable task: {c['id']}")
    for a, b in combinations(all_cards.values(), 2):
        if a["lane"] == b["lane"] and a["id"] not in ancestry[b["id"]] and b["id"] not in ancestry[a["id"]]:
            raise PlanError(f"Lane needs a serial dependency order: {a['id']}, {b['id']}")
        if concurrent(a, b, ancestry):
            common = [(x, y) for x in a["owns"] for y in b["owns"] if overlaps(x, y)]
            if common:
                raise PlanError(f"Concurrent ownership overlap {a['id']} / {b['id']}: {common}")
    roadmap = (root / "docs/plan/ROADMAP.md").read_text()
    rows = re.findall(r"^\| (T\d{2}[a-z]) \| ([a-z-]+) \| ([a-z-]+) \| `([^`]+)` \| ([^|]+) \|$", roadmap, re.M)
    if len(rows) != len(all_cards) or {r[0] for r in rows} != set(all_cards):
        raise PlanError("ROADMAP status table must list every card exactly once")
    for id, lane, status, branch, deps in rows:
        c = all_cards[id]
        expected = ", ".join(c["deps"]) or "none"
        # Main keeps an unstarted card while its sole author edits the active
        # worktree copy. The integrator publishes live status only in ROADMAP.
        status_ok = status == c["status"] or (
            c["status"] in ("todo", "ready") and status in ("in-progress", "review", "blocked")
        )
        if not status_ok or (lane, branch, deps.strip()) != (c["lane"], c["branch"], expected):
            raise PlanError(f"ROADMAP/card metadata mismatch: {id}")
        if status in ("ready", "in-progress", "review") and any(all_cards[d]["status"] != "done" for d in c["deps"]):
            raise PlanError(f"ROADMAP prematurely schedules {id}")
    links = set(re.findall(r"\b(T\d{2}[a-z]) --> (T\d{2}[a-z])\b", roadmap))
    expected_links = {(dep, c["id"]) for c in all_cards.values() for dep in c["deps"]}
    if links != expected_links:
        raise PlanError(f"Mermaid edges differ from cards: missing {expected_links-links}; extra {links-expected_links}")
    for n in range(1, 22):
        m = re.search(rf"^\| {n} \| [^|]+ \| ([^|]+) \|$", roadmap, re.M)
        expected = {c["id"] for c in all_cards.values() if c["original"] == n}
        if not m or set(re.findall(r"T\d{2}[a-z]", m[1])) != expected:
            raise PlanError(f"Original task mapping mismatch: {n}")
    lanes = sorted({c["lane"] for c in all_cards.values()} - {"foundation"})
    pair_counts = {}
    for la, lb in combinations(lanes, 2):
        pair_counts[(la, lb)] = sum(
            1 for a in all_cards.values() for b in all_cards.values()
            if a["lane"] == la and b["lane"] == lb and concurrent(a, b, ancestry)
        )
    proof_rows = re.findall(r"^\| ([a-z-]+) / ([a-z-]+) \| (\d+) \| (\d+) \|$", roadmap, re.M)
    proof = {(la, lb): (int(n), int(shared)) for la, lb, n, shared in proof_rows}
    if len(proof_rows) != len(pair_counts) or proof != {p: (n, 0) for p, n in pair_counts.items()}:
        raise PlanError("ROADMAP overlap proof table is stale or incomplete")
    print(f"PASS: {len(all_cards)} cards; originals 1–21; dependency DAG; metadata; acceptance; ownership")
    print("| Lane | Subtasks |")
    print("|---|---:|")
    for lane, count in sorted(Counter(c["lane"] for c in all_cards.values()).items()):
        print(f"| {lane} | {count} |")
    print("| Lane pair | Potentially concurrent card pairs | Shared owned paths |")
    print("|---|---:|---:|")
    for la, lb in combinations(lanes, 2):
        print(f"| {la} / {lb} | {pair_counts[(la, lb)]} | 0 |")


def authoritative(root, id):
    if not TASK_ID.fullmatch(id):
        raise PlanError("TaskID must look like T06a")
    all_cards = cards(root, "main")
    if id not in all_cards:
        raise PlanError(f"Task {id} is not defined on main")
    return all_cards, all_cards[id]


def changed_paths(root, base):
    values = set()
    for args in [("diff", "--name-only", "--no-renames", "-z", base, "HEAD"),
                 ("diff", "--name-only", "--no-renames", "-z", "--cached", "HEAD"),
                 ("diff", "--name-only", "--no-renames", "-z"),
                 ("ls-files", "--others", "--exclude-standard", "-z")]:
        values.update(p for p in git(root, *args).stdout.split("\0") if p)
    return values


def check_ownership(root, id):
    _, allowed = authoritative(root, id)
    branch = git(root, "branch", "--show-current").stdout.strip()
    if branch != allowed["branch"]:
        raise PlanError(f"Run from {allowed['branch']} worktree; current branch is {branch}")
    local = parse_card(allowed["path"], (root / allowed["path"]).read_text())
    for field in ("id", "lane", "branch", "deps", "owns", "original"):
        if local[field] != allowed[field]:
            raise PlanError(f"Task branch changed authoritative {field}; request an integrator card amendment")
    base = git(root, "merge-base", "main", "HEAD").stdout.strip()
    changes = changed_paths(root, base)
    violations = sorted(p for p in changes if not any(matches(p, pat) for pat in allowed["owns"]))
    if violations:
        raise PlanError("Outside Owns (includes committed, staged, unstaged, and untracked changes):\n" + "\n".join(violations))
    print(f"PASS: {id}: {len(changes)} changed paths within main's Owns list; merge base {base}")


def common_dir(root):
    value = Path(git(root, "rev-parse", "--git-common-dir").stdout.strip())
    return value.resolve() if value.is_absolute() else (root / value).resolve()


def active_tasks(root, all_cards):
    active = set()
    leases = common_dir(root) / "rrv2-agent-lanes"
    for path in leases.glob("*.json") if leases.exists() else []:
        value = json.loads(path.read_text())
        id = value.get("task")
        if id not in all_cards:
            raise PlanError(f"Unknown task in lease {path}; integrator must inspect")
        active.add(id)
    # Also catch manually created worktrees/unmerged task branches, not just leases.
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("branch refs/heads/task/"):
            id = line.rsplit("/", 1)[-1]
            if id not in all_cards:
                raise PlanError(f"Unregistered task worktree {id}; integrator must inspect")
            active.add(id)
    for branch in git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/task/").stdout.splitlines():
        id = branch.split("/", 1)[1]
        if id in all_cards and git(root, "merge-base", "--is-ancestor", branch, "main", check=False).returncode:
            active.add(id)
    return active


def start_task(root, id):
    lock = common_dir(root) / "rrv2-agent-start.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise PlanError(f"Scheduler lock exists: {lock}. Another launcher may be running; integrator must inspect stale locks.")
    try:
        all_cards, card = authoritative(root, id)
        ancestors(all_cards)
        if card["status"] not in ("todo", "ready"):
            raise PlanError(f"{id} status on main is {card['status']}; resolve scheduling first")
        unfinished = [dep for dep in card["deps"] if all_cards[dep]["status"] != "done"]
        if unfinished:
            raise PlanError(f"Dependencies not done on main: {', '.join(unfinished)}")
        if card["lane"] != "foundation" and all_cards[GATE]["status"] != "done":
            raise PlanError("Phase 0 has not landed; parallel work is forbidden")
        for active in sorted(active_tasks(root, all_cards)):
            other = all_cards[active]
            if "foundation" in (card["lane"], other["lane"]) or card["lane"] == other["lane"]:
                raise PlanError(f"Lane/Phase 0 occupied by {active}; merge and clean up before starting {id}")
            common = [(a,b) for a in card["owns"] for b in other["owns"] if overlaps(a,b)]
            if common:
                raise PlanError(f"Ownership overlaps active {active}: {common}")
        target = root.parent / f"RRV2-{id}"
        if target.exists():
            raise PlanError(f"Worktree destination exists: {target}")
        if git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{card['branch']}", check=False).returncode == 0:
            raise PlanError(f"Branch {card['branch']} exists; resume it instead of creating another worktree")
        main_sha = git(root, "rev-parse", "main").stdout.strip()
        lease_dir = common_dir(root) / "rrv2-agent-lanes"
        lease_dir.mkdir(exist_ok=True)
        lease = lease_dir / f"{card['lane']}.json"
        lease.write_text(json.dumps(dict(task=id, branch=card['branch'], base=main_sha, worktree=str(target)), indent=2) + "\n")
        try:
            git(root, "worktree", "add", "-b", card["branch"], str(target), main_sha)
            path = target / card["path"]
            text = path.read_text()
            text = re.sub(r"^Status: \S+", "Status: in-progress", text, count=1, flags=re.M)
            text = re.sub(r"^- Branch state:.*$", f"- Branch state: Created `{card['branch']}` from main `{main_sha}` at `{target}`. Start commit contains coordination only; no implementation yet.", text, count=1, flags=re.M)
            path.write_text(text)
            git(target, "add", "--", card["path"])
            git(target, "commit", "-m", f"plan: start {id}")
        except Exception:
            if not target.exists():
                lease.unlink(missing_ok=True)
            raise
        print(f"Created {target}\nBranch: {card['branch']}\nBase main: {main_sha}\nCard status: in-progress (committed)\nIntegrator must update ROADMAP on main; the task branch must not edit it.")
    finally:
        lock.rmdir()


def release_task(root, id):
    all_cards, card = authoritative(root, id)
    if card["status"] != "done":
        raise PlanError("Release requires the integrator to mark the card done on main")
    if f"branch refs/heads/{card['branch']}\n" in git(root, "worktree", "list", "--porcelain").stdout:
        raise PlanError("Remove the task worktree after integration before releasing its lease")
    exists = git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{card['branch']}", check=False).returncode == 0
    if exists and git(root, "merge-base", "--is-ancestor", card["branch"], "main", check=False).returncode:
        raise PlanError("Task branch is not merged into main")
    lease = common_dir(root) / "rrv2-agent-lanes" / f"{card['lane']}.json"
    if lease.exists():
        value = json.loads(lease.read_text())
        if value.get("task") != id:
            raise PlanError(f"Lease belongs to another task: {value.get('task')}")
        lease.unlink()
    print(f"Released {id}; no code was merged or deleted by this command")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "new-task", "check-ownership", "release"))
    parser.add_argument("task", nargs="?")
    args = parser.parse_args()
    try:
        root = repository()
        if args.command == "validate":
            validate(root)
        elif not args.task:
            parser.error("this command requires TaskID")
        elif args.command == "new-task":
            start_task(root, args.task)
        elif args.command == "check-ownership":
            check_ownership(root, args.task)
        else:
            release_task(root, args.task)
    except (PlanError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
