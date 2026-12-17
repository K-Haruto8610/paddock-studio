"""Extract only required UE map dependencies. Run before and after readback."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--zip", action="store_true", help="Verify and archive the existing delivery")
    args = cli.parse_args()
    root = args.root.resolve()
    src, dst = root / "Paddock", root / "UE59/Paddock"
    courses = sorted((root / "export").glob("*-????.json"))
    if len(courses) != 17:
        raise ValueError("Expected 17 manifests")
    assets = {"Paddock.uproject", "Config/DefaultEngine.ini"}
    meshes = set()
    for f in courses:
        course = json.loads(f.read_text(encoding="utf-8"))
        if course["id"] != f.stem or not re.fullmatch(r"[a-z]+-(outer|turf|dirt)-[0-9]{4}", f.stem):
            raise ValueError(f)
        key = f.stem.replace("-", "_")
        assets.update([f"Content/Courses/{key}.umap", f"Content/Textiles/AO_{key}m.uasset",
                       f"Content/Textiles/MI_Field_{key}.uasset"])
        for item in course["meshes"]:
            if not re.fullmatch(r"SM_\w+", item["name"]):
                raise ValueError(item["name"])
            meshes.add(item["name"])
    assets.update(f"Content/CourseMeshes/{name}.uasset" for name in meshes)
    felt = (src / "Content/Textiles/M_Felt.uasset").read_bytes()
    palette, = set(re.findall(rb"T_Dyes_[0-9a-f]+", felt))
    assets.update(f"Content/Textiles/{name}.uasset" for name in
                  ("M_Felt", "M_Linen", "T_ContactWhite", palette.decode()))
    if not args.zip:
        dst.mkdir(exist_ok=False, parents=True)
    for name in sorted(assets):
        source, target = src / name, dst / name
        if not args.zip:
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(source, target)
        if args.zip and name == "Config/DefaultEngine.ini":
            base = source.read_bytes()
            ready = base.replace(b"EditorStartupMap=/Engine/Maps/Entry",
                                 b"EditorStartupMap=/Game/Courses/tokyo_turf_1600")
            if ready == base or target.read_bytes() not in (base, ready):
                raise ValueError("Unexpected startup map")
            target.write_bytes(ready)
        elif digest(source) != digest(target):
            raise ValueError(name)
    print(f"Verified {len(courses)} maps, {len(meshes)} meshes, {len(assets)} files")
    if args.zip:
        checks = {}
        for p in sorted((root / "renders").glob("*-levels.json")):
            for key, row in json.loads(p.read_text(encoding="utf8")).items():
                if key in checks and checks[key] != row:
                    raise ValueError(f"Conflicting reports for {key}")
                checks[key] = row
        if set(checks) != {p.stem for p in courses}:
            raise ValueError("Missing readback reports")
        for course in courses:
            source = json.loads(course.read_text(encoding="utf8"))
            row = checks[course.stem]
            slug = course.stem.replace("-", "_")
            if (row["level"] != "/Game/Courses/" + slug
                    or row["actors"] != sum(len(m["transforms"]) for m in source["meshes"])
                    or any(row[f] != source[f] for f in ("model_sha256", "route_sha256"))):
                raise ValueError(course)
            row["umap_sha256"] = digest(dst / f"Content/Courses/{slug}.umap")
        (dst / "levels.json").write_text(
            json.dumps(checks, sort_keys=True, indent=2) + "\n", encoding="utf8")
        shutil.copy2(Path(__file__).with_name("README.md"), dst / "README.md")
        path = root / "Paddock-UE59.zip"
        with zipfile.ZipFile(path, "x", zipfile.ZIP_STORED) as archive:
            for name in sorted(assets):
                archive.write(dst / name, "Paddock/" + name)
            for name in ("README.md", "levels.json"):
                archive.write(dst / name, "Paddock/" + name)
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad:
                raise ValueError(bad)
        print(path, path.stat().st_size, digest(path))


if __name__ == "__main__":
    main()
