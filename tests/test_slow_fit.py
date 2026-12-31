"""架空の固定ファイルで、採点前の全件照合と事前係数の分離を検証する。"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/v4"))
import slow_fit as sf


class Selection(unittest.TestCase):
    def test_variants(self):
        variants = sf._settings(None, "sel", sf.BASELINE, None)
        self.assertEqual(variants, tuple(sf.sm.SLOW))
        self.assertEqual(len(variants), 10)
        marker = object()
        for name in ("sustain", *variants):
            with patch.object(sf, "_prior", return_value=marker) as load:
                sim = SimpleNamespace()
                sf.configure(sim, name)
                self.assertEqual(sim.dynamics, "sustain")
                self.assertEqual(getattr(sim, "slow", "sustain"), name)
                if name in ("sustain", "mutual", "chase", "track"):
                    load.assert_not_called()
                    self.assertNotIn("slow_prior", vars(sim))
                else:
                    load.assert_called_once_with()
                    self.assertIs(sim.slow_prior, marker)
                with self.assertRaises(ValueError):
                    sf.configure(sim, name)
        for name in ("base", "full", "unknown"):
            with self.assertRaises(ValueError):
                sf.configure(SimpleNamespace(), name)
        for key in ("slow", "slow_prior", "_rc_original", "simulate"):
            with self.assertRaises(ValueError):
                sf.configure(SimpleNamespace(**{key: None}), "mutual")

    def test_freeze_all_selection_files(self):
        def generate(out, group, variants, workers, configure):
            self.assertEqual(variants, sf.dm.CANDIDATES)
            self.assertIs(configure, sf.configure)
            for f in sf.rc._paths(out, group, variants).values():
                f.write_bytes(b"mock")
            return {v: sf.digest(out / group / (v + ".pkl")) for v in variants}

        with (TemporaryDirectory() as tmp, patch.object(sf.rc, "_git", return_value=b"0" * 40),
              patch.object(sf, "_inputs", return_value={"ids_sha256": sf.db.GROUPS["sel"][3]}),
              patch.object(sf.db, "generate", side_effect=generate)):
            out = Path(tmp)
            (out / "sel").mkdir()
            for f in sf.rc._paths(out, "sel", ("sustain",)).values():
                f.write_bytes(b"mock")
            args = dict(assets=None, out=out, group="sel", baseline_sha256=sf.BASELINE,
                        selection_sha256=None, workers=1)
            sha = sf.freeze(**args)
            self.assertEqual(sha, sf.digest(out / "sel/predictions.json"))
            lock, names = sf._locked(out, "sel", {"sel": sha})
            self.assertEqual(len(lock["sha256"]), 22)
            self.assertEqual(names, ("sustain", *sf.dm.CANDIDATES))
            with self.assertRaises(ValueError):
                sf.freeze(**args)

    def test_require_all_groups(self):
        for group in sf.REPORTING:
            with self.assertRaises(ValueError):
                sf._settings(None, group, sf.BASELINE, None)
            with self.assertRaises(ValueError):
                sf._locked(None, group, {group: "x"})
        with TemporaryDirectory() as tmp, patch.object(sf, "_check_revision"):
            out = Path(tmp)
            sf.rb.write_json(out / "selection.json",
                             dict(group="sel", plan=sf.PLAN, method=sf.db.METHOD, baseline_sha256=sf.BASELINE,
                                  generation_revision="rev", selected="firm", ranking=["firm", "quiet"],
                                  switches=sf.SWITCHES, prior_sha256=sf.PRIOR))
            selection = sf.digest(out / "selection.json")
            locks = {}
            for group in sf.REPORTING:
                path = out / group / "predictions.json"
                path.parent.mkdir()
                for f in sf.rc._paths(out, group, ("sustain", "firm")).values():
                    f.write_bytes(b"mock")
                sf.rb.write_json(path, dict(group=group, ids_sha256=sf.db.GROUPS[group][3],
                                            plan=sf.PLAN, method=sf.db.METHOD, revision="rev",
                                            selection_sha256=selection, baseline_sha256=sf.BASELINE,
                                            switches=sf.SWITCHES, prior_sha256=sf.PRIOR,
                                            sha256=sf._hashes(out, group, ("sustain", "firm"))))
                locks[group] = sf.digest(path)
            self.assertEqual(sf._locked(out, "held", locks)[1], ("sustain", "firm"))
            with self.assertRaises(ValueError):
                sf._locked(out, "held", {g: locks[g] for g in ("known", "held")})
            (out / "year/firm.pkl").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                sf._locked(out, "known", locks)

    def test_publication_inputs_not_scoring_tables(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, SL_YEAR_DIR=tmp, SL_PRIOR_DIR=tmp):
            root = Path(tmp)
            assets = root / "outputs"
            (assets / "v4").mkdir(parents=True)
            actual = root / "actual/outputs"
            (actual / "v4").mkdir(parents=True)
            for folder in (assets, actual):
                (folder / "v4/schema.json").write_bytes(b"schema")
            for name in ("runs.pkl", "races.pkl"):
                (actual / "v4" / name).write_bytes(name.encode())
            w = {"actual_sha256": {f.name: sf.digest(f) for f in (actual / "v4").glob("*.pkl")}}
            self.assertEqual(sf._score_assets(assets, "sel", {}), assets)
            self.assertEqual(sf._score_assets(assets, "year", w), actual)
            (actual / "v4/runs.pkl").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                sf._score_assets(assets, "year", w)
            (root / "model.json").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                sf.configure(SimpleNamespace(), "intent")
