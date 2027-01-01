"""移管研究の固定・隔離・段階間の規則の合成例。制作機の保存物は開かない。"""
from pathlib import Path
from types import SimpleNamespace
import os
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import learned_check as checks
import learned_ledger as ledger
import learned_transfer as cli
import numpy as np


def fake_manifest():
    return {"codes": [f"20260104{i:08d}" for i in range(111)] + [f"20260702{i:08d}" for i in range(94)]}


class TestFixedFiles(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve()
        self.book = ledger.Book(self.out, {"head": "fake"}, fake_manifest())

    def check_lock(self):
        files = {}
        for name in ledger.STEPS["check"]:
            files[name] = ledger.save_json(self.out / name, {"present": True})
        self.book.commit("check", files)

    def test_inputs_and_versions(self):
        self.check_lock()
        with self.assertRaises(FileExistsError):
            ledger.save_json(self.out / "inputs.json", {"present": True})
        restored = ledger.Book(self.out, self.book.revision, fake_manifest())
        restored.restore("check")
        self.assertEqual(restored.json("inputs.json"), {"present": True})
        with self.assertRaises(ValueError):
            ledger.Book(self.out, {"head": "other"}, fake_manifest()).restore("check")
        (self.out / "inputs.json").write_bytes(b'{"present":false}')
        with self.assertRaises(ValueError):
            restored.read("inputs.json")
        with self.assertRaises(ValueError):
            restored.verify()

    def test_no_skips_or_incomplete_outputs(self):
        with self.assertRaises(ValueError):
            self.book.commit("model", {})
        with self.assertRaises(ValueError):
            self.book.commit("check", {})
        self.check_lock()
        (self.out / ".running").write_bytes(b"fit")
        with self.assertRaises(ValueError):
            ledger.Book(self.out, self.book.revision, fake_manifest()).restore("check")

    def test_chain_and_pickle_digest_before_decode(self):
        self.check_lock()
        name = "models.pkl"
        h = ledger.save_pickle(self.out / name, {"B": "artificial"})
        previous = self.book.last
        self.book.commit("model", {name: h})
        restored = ledger.Book(self.out, self.book.revision, fake_manifest())
        restored.restore("model")
        self.assertEqual(restored.unpickle(name), {"B": "artificial"})
        path = self.out / "model.lock.json"
        lock = ledger.decode(path.read_bytes())
        self.assertEqual(lock["previous"], previous)
        lock["previous"] = "0" * 64
        path.write_bytes(ledger.encoded(lock))
        with self.assertRaises(ValueError):
            ledger.Book(self.out, self.book.revision, fake_manifest()).restore("model")
        (self.out / name).write_bytes(b"altered")
        with patch.object(ledger.pickle, "loads") as loads:
            with self.assertRaises(ValueError):
                restored.unpickle(name)
            loads.assert_not_called()

    def test_exact_trials(self):
        self.assertEqual(len(self.book.names("fit")) - 2, 222)
        self.assertEqual((len(self.book.names("run")) - 1) * ledger.K, 144384)
        self.assertEqual(len(self.book.names("conditional")) - 1, 376)
        for args in [(self.book.train[0], 42, "A"), (self.book.train[0], 43, "C"),
                     (self.book.run[0], 46, "B"), ("../other", 42, "C")]:
            with self.assertRaises(ValueError):
                ledger.trial_name(*args)
        manifest = fake_manifest()
        manifest["codes"][-1] = manifest["codes"][-2]
        with self.assertRaises(ValueError):
            ledger.split_codes(manifest)

    def test_private_paths(self):
        new = self.out / "work/learned-transfer/runs/sample"
        with patch.dict(os.environ, LS_ROOT=str(self.out), LS_OUT=str(new)):
            self.assertEqual(cli.paths(), (self.out, new))
            os.environ["LS_OUT"] = str(self.out / "work/slow")
            with self.assertRaises(ValueError):
                cli.paths()

    def test_observed_files_outside_worker(self):
        source = (self.out / "code",)
        target = self.out / "run"
        checks._guard_open(source[0] / "test.py", "r", target, source)
        checks._guard_open(target / "test.pkl", "x", target, source)
        for name in ("run/test.pkl", "actual/outputs/v4/runs.pkl", "work/netkeiba/records/lap.json"):
            with self.assertRaises(PermissionError):
                checks._guard_open(self.out / name, "r", target, source)

    def test_json(self):
        for value in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e1000}']:
            with self.assertRaises(ValueError):
                ledger.decode(value)

    def test_no_raw_failure_details(self):
        try:
            raise RuntimeError("private /local/identifier")
        except RuntimeError as exc:
            obj = ledger.problem(exc)
            self.assertEqual(obj["kind"], "RuntimeError")
            self.assertTrue(obj["trace"])
            self.assertNotIn("private", str(obj))
            self.assertNotIn(str(self.out), str(obj))


class TestSequence(unittest.TestCase):
    def test_prior_verification(self):
        book = SimpleNamespace(locks={"generate": "ok"})
        self.assertIsNone(cli._can_score(book, 1))
        with self.assertRaises(ValueError):
            cli._can_score(book, 2)
        book.locks["stage1"] = "ok"
        with self.assertRaises(ValueError):
            cli._can_score(book, 2)
        entries = {"stage1.json": {"verdict": "reject"}, "audit1.json": {"ok": False}}
        book.json = entries.__getitem__
        book.locks["audit1"] = "ok"
        with self.assertRaises(ValueError):
            cli._can_score(book, 2)
        entries["audit1.json"]["ok"] = True
        self.assertEqual(cli._can_score(book, 2), entries["stage1.json"])

    def test_no_through_in_conditional(self):
        out = Path("artificial")
        book = SimpleNamespace(out=out, unpickle=lambda name: name)
        for phase in ("stage1", "audit1"):
            with patch.object(checks, "_ACTIVE", (book, phase)):
                code = "2026070201010101"
                self.assertEqual(checks.load_trial(out, code, 42, "conditional"),
                                 f"conditional/{code}-42.pkl")
                with self.assertRaises(ValueError):
                    checks.load_trial(out, code, 42, "A")

    def test_no_diagnostic_upgrade(self):
        row = dict(stage=2, point={}, interval={}, verdict="diagnostic")
        for verdict in ("hold", "reject"):
            prior = {"verdict": verdict}
            cli._verdict(2, row, prior)
            for bad in (dict(row, point={"joint.C-B": False}), dict(row, verdict="advance")):
                with self.assertRaises(ValueError):
                    cli._verdict(2, bad, prior)
        with self.assertRaises(ValueError):
            cli._verdict(2, row, dict(verdict="advance"))

    def test_report_identifies_frozen_run(self):
        h = "1" * 64
        entry = dict(id="ls", env="machine", argv=["python", *ledger.CLI, "rerun"],
                     inputs=[dict(path="audit2.lock.json", sha256=h)])
        fence = "\x60" * 3
        doc = fence + "paddock-checks\n" + ledger.encoded(entry).decode("utf-8") + fence
        cli._anchor(doc, h)
        with self.assertRaises(ValueError):
            cli._anchor(doc, "2" * 64)
        with self.assertRaises(ValueError):
            cli._anchor(doc + "\n" + doc, h)

    def test_sanity_flags_and_no_extra_metrics(self):
        row = dict(name="test", races=94, horses=1338, nan_rows=0, negative_gap=0, extra={"score": 1.0})
        self.assertEqual(set(checks.sanity_values(ledger.encoded(row), "test")),
                         {"races", "horses", "nan_rows", "negative_gap"})
        for key in ("races", "horses", "nan_rows", "negative_gap", "name"):
            with self.assertRaises(ValueError):
                checks.sanity_values(ledger.encoded({**row, key: 1}), "test")

    def test_reproducibility(self):
        arr = np.array([0., np.nan, 100.])
        a = {"trial": [1, 2], "value": arr}
        checks.same(a, dict(a, value=arr + 1e-11))
        for wrong in (dict(a, trial=[2, 1]), dict(a, trial=[1., 2.]), dict(a, value=arr + 1e-9),
                      dict(a, value=arr[::-1]), dict(a, value=np.nan_to_num(arr)), dict(a, n=3)):
            with self.assertRaises(ValueError):
                checks.same(a, wrong)
        counts = dict(outside=2, clipped=3)
        checks._add(counts, dict(outside=3, clipped=4))
        self.assertEqual(counts, dict(outside=5, clipped=7))
        with self.assertRaises(ValueError):
            checks._add(counts, dict(outside=-3, clipped=4))


if __name__ == "__main__":
    unittest.main()
