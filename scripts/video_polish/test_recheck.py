"""Regression tests with synthetic records. No production files, renderer or GPU."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import recheck as rc


class RecoveryTests(unittest.TestCase):
    def test_original_bytes(self):
        original = Path(rc.__file__).parent / "reference/recheck.py.txt"
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(),
                         "b6ad8169929bc91c6172e0b317b1566e92f272ba96bccc9c4a080a5656b4252f")

    def test_optimized_cli_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = [sys.executable, "-I", "-O", rc.__file__, "--work", tmp, "--records", tmp]
            for forms in ([], ["normal"], [*rc.FORMS, "A"], ["normal", "A", "B", "other"]):
                run = subprocess.run([*args, *forms], capture_output=True)
                self.assertEqual(run.returncode, 2, run.stderr)
            run = subprocess.run([*args, *rc.FORMS], capture_output=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b"identity.json", run.stderr)
            # Supply each file up to the first value check. -O must still reject this audit.
            for name, data in [("fabric/identity.json", []), ("normal/coords.json", {}),
                               ("normal/complete-plan.json", {}), ("normal/plan.json", {}),
                               ("normal/polish-check/audit.json", {"form": "B"})]:
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf8")
            run = subprocess.run([*args, *rc.FORMS], capture_output=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b"normal: audit timeline or form", run.stderr)
            self.assertFalse(run.stdout)

    def test_review_directory_and_partial_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            review = Path(tmp) / "review"
            argv = ["recheck", "--work", tmp, "--records", tmp, "--review-dir", str(review),
                    *rc.FORMS]
            with patch.object(sys, "argv", argv), patch.object(rc, "read", return_value=[]), \
                    patch.object(rc, "recheck") as run, patch("builtins.print") as emit:
                run.side_effect = [({}, b"jpeg")] * 3 + [ValueError("missing")]
                with self.assertRaisesRegex(ValueError, "C: missing"):
                    rc.main()
                emit.assert_not_called()
                self.assertFalse(review.exists())
                run.side_effect = None
                run.return_value = ({}, b"original")
                rc.main()
                self.assertEqual(len(list(review.glob("review-*.jpg"))), 4)
                run.return_value = ({}, b"replacement")
                with self.assertRaises(FileExistsError):
                    rc.main()
                self.assertEqual((review / "review-A.jpg").read_bytes(), b"original")
                emit.assert_called_once()

    def test_sliding_windows_and_pose_holds(self):
        with patch.multiple(rc, HORSES=1, FRAMES=61):
            def poses(step):
                return [[{"pose": k - k % step}] for k in range(rc.FRAMES)]
            self.assertEqual(rc.pose_ranges(poses(5)), [[12, 12]])
            self.assertEqual(rc.pose_ranges(poses(6)), [[10, 10]])
            for step in (4, 7):
                with self.assertRaisesRegex(ValueError, "pose changes"):
                    rc.pose_ranges(poses(step))
            late = poses(6)
            late[-1] = late[-2]  # 10 updates in [0,59], only 9 in [1,60].
            with self.assertRaisesRegex(ValueError, "pose changes"):
                rc.pose_ranges(late)
            broken = poses(5)
            broken[6][0]["pose"] = 2
            with self.assertRaisesRegex(ValueError, "pose index"):
                rc.pose_ranges(broken)


class RecordTests(unittest.TestCase):
    """Small synthetic film. Real SHA-256, camera math, JPEG encoding and JSON loading."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, self.records = Path(tmp.name) / "work", Path(tmp.name) / "records"
        self.w, self.out = self.work / "normal", self.records / "normal"
        self.out.mkdir(parents=True)
        self.enterContext(patch.multiple(rc, FRAMES=60, GOAL=118, HORSES=1, CUTS=(0, 10, 20, 59)))
        self.ids = [dict(number=1, name="horse", ownerCode="001", silkLabel="red")]
        plan = dict(plan={"source": "pace"}, variant="モデル予想", source=dict(paceSha256="p"),
                    race=dict(id=rc.RACE, horses=self.ids), start=0, goal=118, fps=60, speed=1)
        saved = dict(race=rc.RACE, scenario=plan["variant"], paceSha256="p", plan=plan["plan"])
        field = [dict(n=1, at=0, gap=0, lane=1, p=[0, 0, -2])]
        self.coords = dict(**saved, fps=60, speed=1, goalFrame=118, lastFrame=118,
                           frames=[dict(frame=k, field=field) for k in range(119)])
        self.web = [dict(field=field) for _ in range(119)]
        self.cam = [dict(k=k, source=2*k, eye=[0, 0, 0], dir=[0, 0, -1], up=[0, 1, 0], fov=40)
                    for k in range(60)]
        self.rows = [dict(k=k, hit=0, leader=1, xy=[[960, 540]]) for k in range(60)]
        self.poses = [[dict(n=1, pose=k - k % 5, phase=0)] for k in range(60)]
        self.render = [[], [], [[[0, 2, 0], [], [], 0]], [0, []]]
        for name, data in [("complete-plan", plan), ("web", self.web), ("poses", self.poses),
                           ("web-camera", self.cam), ("composition", self.rows)]:
            self.save(self.w / (name + ".json"), data)
        for folder in ("render", "shadow"):
            for k in range(60):
                self.save(self.w / folder / f"{k:04}.json", self.render)
        self.save(self.out / "plan.json", saved)
        self.save(self.out / "coords.json", self.coords)
        (self.out / "movie-polish.mp4").write_bytes(b"movie")
        (self.w / "movie-polish-clean.mp4").write_bytes(b"clean")
        self.audit = dict(form="normal", frames=60, fps=60, speed=2, sourceEnd=118, overlap=[],
                          sha256=hashlib.sha256(b"movie").hexdigest(),
                          cleanSha256=hashlib.sha256(b"clean").hexdigest(),
                          inputs=dict(frames=119, poses=[[12, 12]], leaders=[[0, 1]]))
        self.save(self.out / "polish-check/audit.json", self.audit)
        self.video = self.enterContext(patch.object(rc.cv, "VideoCapture")).return_value
        self.video.get.side_effect = {rc.cv.CAP_PROP_FPS: 60, rc.cv.CAP_PROP_FRAME_COUNT: 60}.__getitem__
        self.image = np.zeros((1080, 1920, 3), np.uint8)
        self.video.read.side_effect = [(True, self.image)] * 60 + [(False, None)]

    @staticmethod
    def save(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf8")

    def check(self):
        return rc.recheck("normal", self.work, self.records, self.ids)

    def test_complete_and_eof(self):
        result, jpeg = self.check()
        self.assertEqual(result["sourceFrames"], 119)
        self.assertEqual(result["leaders"], [[0, 1]])
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        self.assertEqual(self.video.read.call_count, 61)
        self.video.release.assert_called_once()

    def test_identity_missing_or_wrong(self):
        self.ids[0]["silkLabel"] = "blue"
        with self.assertRaisesRegex(ValueError, "silkLabel"):
            self.check()
        with self.assertRaisesRegex(ValueError, "identity count"):
            rc.recheck("normal", self.work, self.records, [])

    def test_unsampled_source_frame(self):
        self.coords["frames"][1]["field"] = [dict(n=1, at=0, gap=0, lane=2)]
        self.save(self.out / "coords.json", self.coords)
        with self.assertRaisesRegex(ValueError, "frame 1, horse 1, lane"):
            self.check()

    def test_frame_evidence(self):
        for bad, message in [({"leader": 2}, "leader"), ({"hit": 1}, "overlap"),
                             ({"xy": [[960, 541]]}, "projection")]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, message):
                rc.check_frame(0, self.cam[0], self.web[0]["field"], self.poses[0],
                               self.rows[0] | bad, self.render, self.render)
        self.save(self.w / "shadow/0000.json", [])
        with self.assertRaisesRegex(ValueError, "shadow"):
            self.check()
        self.render[2][0][0][1] = -2
        for folder in ("render", "shadow"):
            self.save(self.w / folder / "0000.json", self.render)
        with self.assertRaisesRegex(ValueError, "position"):
            self.check()

    def test_movie_hashes_and_duplicate(self):
        for key in ("sha256", "cleanSha256"):
            self.save(self.out / "polish-check/audit.json", self.audit | {key: "stale"})
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.check()
        (self.out / "extra-polish.mp4").touch()
        with self.assertRaisesRegex(ValueError, "found 2"):
            self.check()
        self.video.read.assert_not_called()

    def test_decode_rejects_short_long_and_wrong_shape(self):
        for length in (59, 61):
            self.video.read.side_effect = [(True, self.image)] * length + [(False, None)]
            with self.assertRaisesRegex(ValueError, "decode frame|trailing frames"):
                rc.decode("movie")
        self.video.read.side_effect = [(True, self.image[:-1])]
        with self.assertRaisesRegex(ValueError, "decode frame"):
            rc.decode("movie")
        self.assertEqual(self.video.release.call_count, 3)


if __name__ == "__main__":
    unittest.main()
