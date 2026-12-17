"""Validate the offline review without Blender or local .blend outputs."""
import json
import unittest
from course_gallery import GALLERY, inventory
from asset_catalog import digest


class CourseGallery(unittest.TestCase):
    def test_paired_renders(self):
        script = (GALLERY / "courses.js").read_text(encoding="utf8").strip()
        rows = json.loads(script.removeprefix("const courses = ").removesuffix(";"))
        inventory(rows)
        self.assertEqual(len(list((GALLERY/"renders").glob("*.jpg"))), 34)
        for row in rows:
            with self.subTest(course=row["id"]):
                for name, suffix in (("preview", ""), ("start", "-start")):
                    image = GALLERY/"renders"/(row["id"]+suffix+".jpg")
                    self.assertEqual(digest(image), row[name+"_sha256"])
                self.assertEqual(row["elevationScale"], 4 if row["code"] == "08" else 8)
                for key in ("model", "route"):
                    self.assertRegex(row[key+"_sha256"], r"^[0-9a-f]{64}$")
