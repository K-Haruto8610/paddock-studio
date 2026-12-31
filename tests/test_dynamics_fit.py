"""実績を開く前の固定、省略拒否、候補の使い回し拒否を架空ファイルで検査する。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/v4"))
import dynamics_fit as df


class Selection(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(df._settings(None, "sel", "x", None), df.dm.CANDIDATES)
        for name in df.dm.CANDIDATES:
            sim = SimpleNamespace()
            df.configure(sim, name)
            self.assertEqual(sim.dynamics, name)
            with self.assertRaises(ValueError):
                df.configure(sim, name)
        for group in ("known", "held"):
            with self.assertRaises(ValueError):
                df._settings(None, group, "x", None)
            with self.assertRaises(ValueError):
                df._locked(None, group, {group: "x"})
        with self.assertRaises(ValueError):
            df.configure(SimpleNamespace(), "base")
        with self.assertRaises(ValueError):
            df.configure(SimpleNamespace(simulate="previous"), "full")

    def test_both_groups_must_be_frozen(self):
        with TemporaryDirectory() as tmp, patch.object(df, "_check_revision"):
            out = Path(tmp)
            df.rb.write_json(out / "selection.json",
                             dict(group="sel", plan=df.PLAN, method=df.db.METHOD, baseline_sha256="base",
                                  generation_revision="rev", selected="full", ranking=["full", "sustain"],
                                  switches=df.sm.DYNAMICS))
            selection = df.digest(out / "selection.json")
            locks = {}
            for group in ("known", "held"):
                path = out / group / "predictions.json"
                path.parent.mkdir()
                for f in df.rc._paths(out, group, ("base", "full")).values():
                    f.write_bytes(b"mock")
                df.rb.write_json(path, dict(group=group, ids_sha256=df.db.GROUPS[group][3],
                                            plan=df.PLAN, method=df.db.METHOD, revision="rev",
                                            selection_sha256=selection, baseline_sha256="base",
                                            switches=df.sm.DYNAMICS,
                                            sha256=df._hashes(out, group, ("base", "full"))))
                locks[group] = df.digest(path)
            self.assertEqual(df._locked(out, "held", locks)[1], ("base", "full"))
            (out / "known/full.pkl").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                df._locked(out, "held", locks)
