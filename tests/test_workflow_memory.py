"""Production resource limits and the dependency between priors and v4. No DB or renderer."""
import json
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import production_memory as memory
import publish_race


class MemoryTest(unittest.TestCase):
    def test_limits(self):
        gib = 1 << 30
        with patch.object(memory, 'os') as host, patch.object(memory, '_memory_status') as probe:
            host.name = 'nt'
            host.environ = {}
            host.process_cpu_count.return_value = 16
            status = memory._MemoryStatus(physical=60*gib, available=24*gib, commit_free=24*gib)
            probe.return_value = status
            self.assertTrue(memory.has_headroom())
            for field in ('physical', 'available', 'commit_free'):
                value = getattr(status, field)
                setattr(status, field, value - 1)
                self.assertFalse(memory.has_headroom(), field)
                setattr(status, field, value)
            probe.return_value = None
            self.assertFalse(memory.has_headroom())
            probe.return_value = status
            host.process_cpu_count.return_value = 8
            self.assertFalse(memory.has_headroom())
            host.process_cpu_count.return_value = 24
            host.environ = {'PADDOCK_LOW_MEMORY': '1'}
            self.assertFalse(memory.has_headroom())
            host.environ = {}
            host.name = 'posix'
            self.assertFalse(memory.has_headroom())

    def run_build(self, parallel, failure=None):
        code = '2026092706040911'
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / 'trial'
            card = root / 'data' / 'entries' / (code + '.json')
            card.parent.mkdir(parents=True)
            card.write_text(json.dumps(dict(status='declared', race=dict(date=code[:8]))))
            ready = threading.Barrier(2, timeout=5)
            priors = {'build_forecasts.py': 'forecasts.json', 'pace_model.py': 'pace_v20.json'}
            started = []
            finished = set()

            def fake_run(python, *args):
                name = Path(args[1] if args[0] == '-I' else args[0]).name
                started.append(name)
                if name in priors:
                    self.assertIn('check_entries.py', finished)
                    self.assertEqual(args[1:], ('--race', code, '--today', '2026-09-27',
                                                '--out', work / priors[name]))
                    if parallel:
                        ready.wait()
                    if name == failure:
                        raise subprocess.CalledProcessError(1, name)
                if name == 'c_card.py':
                    self.assertTrue(set(priors) <= finished)
                    self.assertEqual(args[args.index('--K')+1], 1000)
                    self.assertEqual(args[args.index('--seed')+1], 42)
                finished.add(name)

            with patch.object(publish_race, 'ROOT', root), patch.object(publish_race, 'run', fake_run), \
                    patch.object(publish_race, 'has_headroom', return_value=parallel):
                if failure:
                    with self.assertRaises(subprocess.CalledProcessError):
                        publish_race.build(code, work)
                    self.assertNotIn('c_card.py', started)
                else:
                    publish_race.build(code, work)
                    self.assertCountEqual(started, ['check_entries.py', *priors, 'c_card.py'])
                    self.assertEqual(started[-1], 'c_card.py')
                    if not parallel:
                        self.assertEqual(started[1:3], list(priors))

    def test_both_paths(self):
        for parallel in (True, False):
            self.run_build(parallel)
            for name in ('build_forecasts.py', 'pace_model.py'):
                self.run_build(parallel, name)
