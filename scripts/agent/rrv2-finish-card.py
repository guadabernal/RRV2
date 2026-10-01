#!/usr/bin/env python3
"""Merge one independently reviewed/quiescent task; leave coordination edits for review/commit."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
sys.dont_write_bytecode = True
import coordination as c

spec = importlib.util.spec_from_file_location('integration_gate', Path(__file__).with_name('rrv2-integration-gate.py'))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def ensure(condition, message):
    if not condition:
        raise AssertionError(message)


def finish(root, task, log_root=gate.LOG_ROOT):
    worktree = root.parent / ('RRV2-' + task)
    git = gate.git
    ensure(git(root, 'branch', '--show-current') == 'main', 'Integrator main only')
    ensure(git(worktree, 'branch', '--show-current') == 'task/' + task, 'Integrator precondition failed')
    ensure(not git(root, 'status', '--porcelain'), 'Main must be clean')
    ensure(not git(worktree, 'status', '--porcelain'), 'Task must be clean')
    ensure(c.cards(worktree)[task]['status'] == 'review', 'Task must be submitted for review')
    head, base = git(worktree, 'rev-parse', 'HEAD'), git(root, 'rev-parse', 'HEAD')
    result = json.loads((Path(log_root) / task / head / 'results.json').read_text())
    ensure((result['task'], result['head'], result['main']) == (task, head, base), 'Gate provenance stale')
    ensure(result.get('stable') is True, 'Gate changed while checks ran')
    expected = gate.commands(task)
    ensure([(r['check'], r['command']) for r in result['results']] == expected, 'Incomplete/wrong gate commands')
    ensure(all(r['exit'] == 0 for r in result['results']), 'Failed gate check')
    ensure(git(worktree, 'merge-base', 'main', 'HEAD') == base, 'Task not rebased on current main')
    c.check_ownership(worktree, task)
    # Recheck refs immediately before the sole merge. Other integrators must not run concurrently.
    ensure(git(root, 'rev-parse', 'HEAD') == base and git(worktree, 'rev-parse', 'HEAD') == head, 'Integrator precondition failed')
    subprocess.run(['git', 'merge', '--no-ff', 'task/' + task, '-m',
                    f'Merge {task}: independently verified acceptance, host suite and 12 firmware builds'], cwd=root, check=True)
    merge = git(root, 'rev-parse', 'HEAD')
    cards = c.cards(root)
    path = root / cards[task]['path']
    text = re.sub(r'^Status: \S+', 'Status: done', path.read_text(), count=1, flags=re.M)
    text += f'\n## Integrator acceptance\n\n- Accepted source `{head}`; tested main `{base}`; merge `{merge}`.\n- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.\n- Evidence: `docs/plan/integration/{task}.json`. Physical evidence remains pending where applicable.\n'
    path.write_text(text)
    evidence = root / 'docs/plan/integration' / (task + '.json')
    evidence.parent.mkdir(exist_ok=True)
    evidence.write_text(json.dumps(result, indent=2) + '\n')
    roadmap = root / 'docs/plan/ROADMAP.md'
    text = roadmap.read_text()
    def set_status(id, status):
        nonlocal text
        text, n = re.subn(r'(^\| ' + id + r' \| [a-z-]+ \| )[a-z-]+( \|)',
                          lambda m: m[1] + status + m[2], text, flags=re.M)
        ensure(n == 1, 'Integrator precondition failed')
    set_status(task, 'done')
    cards = c.cards(root)
    ledger = dict(re.findall(r'^\| (T\d{2}[a-z]) \| [a-z-]+ \| ([a-z-]+) \|', text, re.M))
    for id, card in cards.items():
        if card['status'] == ledger[id] == 'todo' and all(cards[d]['status'] == 'done' for d in card['deps']):
            target = root / card['path']
            target.write_text(re.sub(r'^Status: todo', 'Status: ready', target.read_text(), count=1, flags=re.M))
            set_status(id, 'ready')
    roadmap.write_text(text)
    c.validate(root)
    print('MERGED; append accepted decisions/handoff, review and commit coordination files, then remove worktree and release lane.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task')
    parser.add_argument('--reviewed', action='store_true', required=True)
    parser.add_argument('--quiescent', action='store_true', required=True)
    args = parser.parse_args()
    finish(Path(__file__).resolve().parents[2], args.task)
