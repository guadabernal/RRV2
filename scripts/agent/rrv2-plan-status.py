#!/usr/bin/env python3
"""Inspect readiness or update integrator-owned status; never starts a task."""
import argparse
from pathlib import Path
import re
import sys
sys.dont_write_bytecode = True
import coordination as c


def ensure(condition, message):
    if not condition:
        raise AssertionError(message)


def status(root, task=None, value=None, card=False):
    cards = c.cards(root)
    roadmap = root / 'docs/plan/ROADMAP.md'
    text = roadmap.read_text()
    ledger = dict(re.findall(r'^\| (T\d{2}[a-z]) \| [a-z-]+ \| ([a-z-]+) \|', text, re.M))
    if task is None:
        for lane in sorted({item['lane'] for item in cards.values()}):
            ready = [item['id'] for item in cards.values() if item['lane'] == lane and
                     ledger[item['id']] in ('ready', 'todo') and
                     all(cards[dep]['status'] == 'done' for dep in item['deps'])]
            active = [item['id'] + ':' + ledger[item['id']] for item in cards.values()
                      if item['lane'] == lane and ledger[item['id']] in ('in-progress', 'review', 'blocked')]
            print(lane, 'ready=' + ','.join(ready), 'occupied=' + ','.join(active))
        return
    ensure(c.git(root, 'branch', '--show-current').stdout.strip() == 'main', 'Integrator main only')
    ensure(task in cards and value in c.STATUSES, 'Integrator precondition failed')
    if value in ('ready', 'in-progress', 'review', 'done'):
        ensure(all(cards[dep]['status'] == 'done' for dep in cards[task]['deps']), 'Unfinished dependency')
    updated, count = re.subn(r'(^\| ' + task + r' \| [a-z-]+ \| )[a-z-]+( \|)',
                            lambda m: m[1] + value + m[2], text, flags=re.M)
    ensure(count == 1, 'Integrator precondition failed')
    roadmap.write_text(updated)
    if card:
        path = root / cards[task]['path']
        path.write_text(re.sub(r'^Status: \S+', 'Status: ' + value,
                               path.read_text(), count=1, flags=re.M))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', nargs='?')
    parser.add_argument('status', nargs='?', choices=sorted(c.STATUSES))
    parser.add_argument('--card', action='store_true', help='Only after explicit task-author quiescence')
    args = parser.parse_args()
    if bool(args.task) != bool(args.status):
        parser.error('Supply both task and status, or neither')
    status(Path(__file__).resolve().parents[2], args.task, args.status, args.card)
