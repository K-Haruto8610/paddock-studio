"""Offline checks of the approved courses and the UE 5.9 comparison gallery."""
from copy import deepcopy
import unittest

from asset_catalog import digest, read
from ue_gallery import GALLERY, REVIEW, VIEWS, approved_courses, check_capture, check_frame, dimensions


class CourseReview(unittest.TestCase):
    def test_approved_blender_sources(self):
        rows = approved_courses()
        approved = read(GALLERY/"approvals.json")
        self.assertRegex(approved["revision"], r"^[0-9a-f]{40}$")
        self.assertEqual(len(rows), 17)
        for row in rows:
            self.assertRegex(approved["courses"][row["id"]]["set_sha256"], r"^[0-9a-f]{64}$")

    def test_saved_level_reports(self):
        rows = approved_courses()
        levels = read(REVIEW/"levels.json")
        approvals = read(REVIEW/"approvals.json")
        self.assertEqual(approvals["revision"], "5bb0b168f8d868c04a2e79b4af26cf9cafb9975d")
        self.assertEqual(approvals["renderer"], "Unreal Engine 5.9")
        self.assertEqual(set(approvals["courses"]), set(levels))
        self.assertEqual(set(levels), {row["id"] for row in rows})
        for row in rows:
            key = row["id"]
            report = levels[key]
            self.assertEqual(report["level"], "/Game/Courses/" + key.replace("-", "_"))
            self.assertEqual(report["model_sha256"], row["model_sha256"])
            self.assertEqual(report["route_sha256"], row["route_sha256"])
            self.assertRegex(report["umap_sha256"], r"^[0-9a-f]{64}$")
            record = approvals["courses"][key]
            self.assertEqual(report["umap_sha256"], record["umap_sha256"])
            for _, slot, suffix in VIEWS:
                self.assertEqual(digest(REVIEW/"renders"/(key+suffix+".jpg")), record[slot+"_sha256"])
            self.assertGreater(report["actors"], 0)
            self.assertTrue({"Courses", "Field", "Finish", "Start.Gate.Study",
                             "Orchard", "Course.Markers", "Course.Rails", "Course.Equipment",
                             "Facilities." + key.split("-")[0].title()} <= set(report["groups"]))
            for delta, limit in zip(report["max_deltas"], (.1, .00001, .0001), strict=True):
                self.assertGreaterEqual(delta, 0)
                self.assertLess(delta, limit)

    def test_comparison(self):
        from PIL import Image

        rows = approved_courses()
        review = read(REVIEW/"review.json")
        self.assertEqual(review["renderer"], "Unreal Engine 5.9")
        self.assertEqual(list(review["courses"]), [row["id"] for row in rows])
        self.assertEqual(len(list((REVIEW/"renders").glob("*.jpg"))), 34)
        seen = set()
        for row in rows:
            key = row["id"]
            record = review["courses"][key]
            report = record["camera_report"]
            check_capture(report, key)
            for spec, (_, slot, suffix) in zip(report["cameras"], VIEWS, strict=True):
                with self.subTest(course=key, view=slot):
                    reference = record["views"][slot]
                    self.assertEqual(reference["blender_sha256"], row[slot+"_sha256"])
                    self.assertRegex(reference["capture_sha256"], r"^[0-9a-f]{64}$")
                    path = REVIEW/"renders"/(key+suffix+".jpg")
                    self.assertEqual(digest(path), reference["jpeg_sha256"])
                    self.assertNotIn(reference["jpeg_sha256"], seen)
                    self.assertNotEqual(reference["jpeg_sha256"], reference["blender_sha256"])
                    seen.add(reference["jpeg_sha256"])
                    with Image.open(GALLERY/"renders"/path.name) as before:
                        self.assertEqual(before.size, dimensions(spec, 1))
                    with Image.open(path) as image:
                        image.load()
                        check_frame(image, path)
                        self.assertEqual(image.format, "JPEG")
                        self.assertEqual(image.size, dimensions(spec, report["scale"]))
        self.assertEqual(len(seen), 34)

    def test_cold_start_frame(self):
        from PIL import Image
        test = Image.new("RGB", (60, 40), "linen")
        test.paste("black", (5, 5, 55, 35))
        with self.assertRaisesRegex(ValueError, "black geometry"):
            check_frame(test, "first.png")

    def test_invalid_camera_report(self):
        report = {"id":"test", "scale":1, "cameras":[{"label":"Overview"}, {"label":"Start"}]}
        check_capture(report, "test")
        with self.assertRaises(ValueError):
            check_capture(report, "wrong")
        wrong = deepcopy(report)
        wrong["cameras"].reverse()
        with self.assertRaises(ValueError):
            check_capture(wrong, "test")
        with self.assertRaises(ValueError):
            check_capture(dict(report, scale=0), "test")
