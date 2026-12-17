"""Read-only, versioned Blender assets. The shoot never imports creation code."""
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts" / "video_polish"))
import asset_catalog as catalog


def _link(folder, name):
    if any(Path(bpy.path.abspath(lib.filepath)).resolve() == (folder / "model.blend").resolve()
           for lib in bpy.data.libraries):
        raise ValueError(f"{name} already linked. Start in a fresh scene and reuse the same Shoot.")
    with bpy.data.libraries.load(str(folder / "model.blend"), link=True) as (available, load):
        if name not in available.collections:
            raise ValueError(f"{folder}: {name} missing")
        load.collections = [name]
    collection, = load.collections
    if not collection or not collection.all_objects or not collection.asset_data:
        raise ValueError(f"{folder}: empty or unmarked collection")
    return collection


def _instance(parent, collection, location, yaw, scale):
    obj = bpy.data.objects.new(collection.name, None)
    obj.instance_type = "COLLECTION"
    obj.instance_collection = collection
    obj.location = location
    obj.rotation_euler.z = yaw
    obj.scale = (scale,) * 3
    parent.objects.link(obj)
    return obj


def _condition_tree(weather, key, model):
    """Condition every object once, then restore the assembly."""
    snow = weather.look["snowCover"]
    if snow:
        from racecourse_snow import SNOW_KEYS, snow_batch
        snow = key in SNOW_KEYS
    if not snow and (not model.children or not weather.look["wet"]):
        return weather.condition(key, model)

    # Weather v1 visits direct members in order. Present the whole assembly at
    # once so members in several groups share a single copy and material cache.
    batch = SimpleNamespace(objects=tuple(model.all_objects))
    root = snow_batch(weather, key, batch.objects) if snow else weather.condition(key, batch)
    if root is batch:
        return model
    objects = dict(zip(batch.objects, root.objects, strict=True))
    for src, obj in objects.items():
        if obj.data != src.data:
            raise ValueError(f"{key}: weather changed geometry for {src.name}")
        if src.parent:
            obj.parent = objects[src.parent]

    # Link copies to their original groups, including non-rendering hinges.
    # Direct child assets (trees, stands) retain their own placement origins.
    groups = {model: root}
    for child in model.children_recursive:
        groups[child] = bpy.data.collections.new(child.name)
    for src, target in groups.items():
        target.instance_offset = src.instance_offset
        for field, value in src.items():
            target[field] = value
        for child in src.children:
            target.children.link(groups[child])
        if src != model:
            for obj in src.objects:
                target.objects.link(objects[obj])
    direct = set(model.objects)
    for src, obj in objects.items():
        if src not in direct:
            root.objects.unlink(obj)
    return root


class Shoot:
    """Validate the complete shot list before loading the first collection."""

    def __init__(self, keys, *, weather=None, race_id=None, prepared=None,
                 sun_direction=None, preview=False, colours=None):
        if bpy.app.version[:2] != (5, 3) or bpy.context.scene.render.engine != 'CYCLES':
            raise ValueError(f"expected {catalog.RENDERER}")
        if type(preview) is not bool:
            raise ValueError("preview must be a boolean")
        assets = catalog.ready(catalog.LIBRARY, keys)
        roots = dict.fromkeys(keys, catalog.LIBRARY)
        self.race = None
        if race_id is not None:
            if weather is not None or prepared is None or sun_direction is None:
                raise ValueError("supply prepared and sun_direction. Weather comes from race_id")
            from course_weather import Weather
            import race_pack
            folder, binding, _ = race_pack.resolve(prepared, race_id)
            dyed = race_pack.colour_versions(folder, binding, colours)
            variants = set(keys).intersection(race_pack.KEYS.values())
            if variants:
                if not folder.is_dir():
                    raise ValueError(f"{race_id}: run prepare_race.py with current race inputs first")
                race_pack.verify(folder, binding, required=() if preview else variants - dyed.keys())
                roots.update(dict.fromkeys(variants, folder))
                for key in variants.intersection(dyed):
                    version, settings = dyed[key]
                    if not version.is_dir():
                        raise ValueError(f"{key}: run prepare_race.py with current --colours first")
                    race_pack.verify(version, settings, required=() if preview else [key])
                    roots[key] = version
            self.race = binding["race"]
            code = self.race["weather_code"]
            if not preview and (not code or not self.race["going"]):
                raise ValueError(f"{race_id}: missing weather or going, preview only")
            if code:
                weather = Weather(bpy.context.scene, code, sun_direction=sun_direction)
        elif prepared is not None or sun_direction is not None or preview or colours is not None:
            raise ValueError("race_id required for race-specific options")
        if weather is not None:
            if weather.scene != bpy.context.scene:
                raise ValueError("weather belongs to another scene")
            approved = catalog.check_weather(catalog.WEATHER, weather.code)
            if weather.look != approved["looks"][weather.code]:
                raise ValueError("weather settings differ from the approved version")
        self.weather = weather
        self.models = {key: _link(roots[key].joinpath(*catalog.split_key(key)), item["collection"])
                       for key, item in assets.items()}
        if self.race:
            for key in variants:
                model = self.models[key]
                if model.get("race_id") != race_id or model.get("race_digest") != roots[key].name:
                    raise ValueError(f"{key}: linked model was made for different inputs")
                if key in dyed:
                    palette = dyed[key][1]["colours"][key]
                    if any(model.get(part + "_colour") != rgb for part, rgb in palette.items()):
                        raise ValueError(f"{key}: wrong sign colours")
        if weather is not None:
            self.models = {key: _condition_tree(weather, key, model) for key, model in self.models.items()}

    def place(self, key, parent, *, location, yaw, scale):
        if catalog.split_key(key)[0] in catalog.HORSE_VERSIONS:
            raise ValueError("Use HorseActor to bind the entry's coat, silks and number")
        return _instance(parent, self.models[key], location, yaw, scale)
