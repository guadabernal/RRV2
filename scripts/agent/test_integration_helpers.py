"""Integrator helpers operate only on disposable repositories in these tests."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest

import coordination as c
import test_coordination


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load('rrv2-integration-gate')
finish = load('rrv2-finish-card')


class IntegrationHelpers(unittest.TestCase):
    def setUp(self):
        self.fx = test_coordination.GitWorkflow('test_bootstrap_missing_on_main')
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.repo = self.fx.repo
        source = Path(__file__).resolve().parents[2] / 'docs/plan'
        for folder in ('tasks', 'decisions'):
            shutil.copytree(source / folder, self.repo / 'docs/plan' / folder)
        shutil.copyfile(source / 'ROADMAP.md', self.repo / 'docs/plan/ROADMAP.md')
        # Live integration statuses must not change this disposable starting state.
        roadmap = self.repo / 'docs/plan/ROADMAP.md'
        ledger = roadmap.read_text()
        for task, item in c.cards(self.repo).items():
            status = 'done' if item['lane'] == 'foundation' else 'ready' if task == 'T06a' else 'todo'
            path = self.repo / item['path']
            path.write_text(re.sub(r'^Status: \S+', 'Status: ' + status, path.read_text(), count=1, flags=re.M))
            ledger = re.sub(r'(^\| ' + task + r' \| [a-z-]+ \| )[a-z-]+( \|)',
                            lambda m: m[1] + status + m[2], ledger, flags=re.M)
        roadmap.write_text(ledger)
        self.fx.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            c.start_task(self.repo, 'T06a')
        self.wt = self.repo.parent / 'RRV2-T06a'
        card = self.wt / c.cards(self.wt)['T06a']['path']
        card.write_text(card.read_text().replace('Status: in-progress', 'Status: review', 1))
        self.fx.write('src/network/a.cpp', 'task change\n', root=self.wt)
        self.fx.commit('task source and review', root=self.wt)
        self.logs = self.fx.parent / 'logs'

    def evidence(self, failed=False):
        head = self.fx.g('rev-parse', 'HEAD', root=self.wt)
        report = {'task': 'T06a', 'head': head, 'main': self.fx.g('rev-parse', 'HEAD'),
                  'stable': True, 'results': [{'check': n, 'command': cmd,
                    'exit': int(failed and n == 'pytest'), 'seconds': 0}
                    for n, cmd in gate.commands('T06a')]}
        path = self.logs / 'T06a' / head / 'results.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report))
        return report

    def test_merge_marks_done_and_ready_but_retains_lane_until_cleanup(self):
        report = self.evidence()
        with contextlib.redirect_stdout(io.StringIO()):
            finish.finish(self.repo, 'T06a', self.logs)
        self.assertEqual(c.cards(self.repo)['T06a']['status'], 'done')
        self.assertEqual(c.cards(self.repo)['T06b']['status'], 'ready')
        self.assertTrue(self.wt.exists())
        self.assertTrue(self.fx.g('status', '--porcelain'))
        self.assertEqual(json.loads((self.repo / 'docs/plan/integration/T06a.json').read_text()), report)
        self.assertEqual(self.fx.g('rev-parse', 'HEAD^2'), report['head'])

    def test_advanced_main_refuses_merge(self):
        self.evidence()
        self.fx.write('outside.txt', 'main advances\n')
        current = self.fx.commit()
        with self.assertRaisesRegex(AssertionError, 'provenance stale'):
            finish.finish(self.repo, 'T06a', self.logs)
        self.assertEqual(self.fx.g('rev-parse', 'HEAD'), current)
        self.assertEqual(c.cards(self.repo)['T06a']['status'], 'ready')

    def test_failed_or_wrong_command_gate_refuses_merge(self):
        current = self.fx.g('rev-parse', 'HEAD')
        report = self.evidence(failed=True)
        with self.assertRaisesRegex(AssertionError, 'Failed gate'):
            finish.finish(self.repo, 'T06a', self.logs)
        report['results'][0]['exit'] = 0
        report['results'][0]['command'] = ['echo', 'not tests']
        (self.logs / 'T06a' / report['head'] / 'results.json').write_text(json.dumps(report))
        with self.assertRaisesRegex(AssertionError, 'wrong gate'):
            finish.finish(self.repo, 'T06a', self.logs)
        self.assertEqual(self.fx.g('rev-parse', 'HEAD'), current)

    def test_ownership_violation_refuses_merge_even_with_pass_report(self):
        self.fx.write('outside.txt', 'outside task scope\n', root=self.wt)
        self.fx.commit(root=self.wt)
        self.evidence()
        current = self.fx.g('rev-parse', 'HEAD')
        with self.assertRaises(c.PlanError):
            finish.finish(self.repo, 'T06a', self.logs)
        self.assertEqual(self.fx.g('rev-parse', 'HEAD'), current)

    def test_gate_runs_exact_matrix_and_records_command_failure(self):
        calls = []
        def runner(command, **kwargs):
            calls.append(command)
            self.assertNotIn('upload', command)
            self.assertIn('rrv2-build-check', kwargs['env']['PLATFORMIO_BUILD_FLAGS'])
            self.assertEqual(kwargs['env']['RRV2_OTA_PASSWORD'], 'rrv2-build-check-only')
            kwargs['stdout'].write('Disposable fixture only; no real build performed\n')
            return SimpleNamespace(returncode=7 if command == ['pio', 'run', '-e', 'rrv2_cam'] else 0)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gate.run_gate(self.wt, 'T06a', self.logs, runner), 1)
        self.assertEqual(calls, [cmd for _, cmd in gate.commands('T06a')])
        path = self.logs / 'T06a' / self.fx.g('rev-parse', 'HEAD', root=self.wt) / 'results.json'
        report = json.loads(path.read_text())
        self.assertTrue(report['stable'])
        self.assertEqual([r['exit'] for r in report['results']].count(7), 1)

    def test_gate_detects_changes_during_checks(self):
        def runner(command, **kwargs):
            self.fx.write('src/network/a.cpp', 'changed during gate\n', root=self.wt)
            return SimpleNamespace(returncode=0)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gate.run_gate(self.wt, 'T06a', self.logs, runner), 1)
        path = self.logs / 'T06a' / self.fx.g('rev-parse', 'HEAD', root=self.wt) / 'results.json'
        self.assertFalse(json.loads(path.read_text())['stable'])

    def test_gate_preconditions_survive_optimized_python(self):
        self.fx.g('switch', '-c', 'wrong-branch', root=self.wt)
        result = subprocess.run([sys.executable, '-O', str(Path(gate.__file__)),
                                 str(self.wt), 'T06a'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Wrong task branch', result.stderr)
        self.assertNotIn('START', result.stdout)
