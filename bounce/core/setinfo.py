"""What every set offers to staging, crowds and sound (pure python, no Blender).

    import setinfo
    info = setinfo.get("school_hall")
    info["surface"]           default floor material for footsteps ("grass" | "concrete" | "tile" | "wood" | "carpet")
    setinfo.surface(name, x, y)  floor material at a point (regions override the default)
    info["ambience"]          looping bed from assets/sfx (amb_*.wav) and its level (dB under the voice)
    info["lanes"]             background walking lanes for extras: (x0, y0, x1, y1); extras walk either way
    info["spots"]             places for idle extras (chatting groups): (x, y, yaw)
    info["stage"]             the clear acting area around the origin: (x0, y0, x1, y1). Keep main actors inside.
    info["look"]              default look name (render/sets.py LOOKS)
    info["use"]               when to pick this set (for the auto-stager / script breakdown)

Coordinates: studs, actors near the origin, the default camera (az 0) on the +y side looking toward -y.
Indoor sets cut away any wall the camera is behind (render/sets.py cutaways), so every shot angle works.
"""
import json
import os

SETS = {
    "baseplate": dict(
        use="abstract Roblox world, rule explainers, anything with no real place",
        aliases=["baseplate", "limbo", "nowhere", "dream world"],
        look="day", surface="grass", ambience=("amb_park", 34),
        stage=(-20, -20, 20, 20), lanes=[(-60, -26, 60, -26), (-60, 26, 60, 26)], spots=[]),
    "baseplate_night": dict(
        use="night on the abstract baseplate", aliases=["night void"],
        look="night", surface="grass", ambience=("amb_night", 30),
        stage=(-20, -20, 20, 20), lanes=[], spots=[]),
    "driveway": dict(
        use="home: someone's house, front yard, driveway, leaving for school in the morning, family",
        aliases=["house", "home", "front yard", "porch", "driveway", "family home"],
        look="day", surface="concrete", ambience=("amb_suburb", 32),
        regions=[((-90, -26, -8.5, 21.5), "grass"), ((8.5, -26, 90, 21.5), "grass")],
        stage=(-8, -20, 8, 20), lanes=[(-90, 24, 90, 24), (-90, 50, 90, 50)], spots=[]),
    "school_front": dict(
        use="outside the school, walking to school, sidewalk, bus stop, arriving/leaving school, street",
        aliases=["schoolyard", "school yard", "bus stop", "street", "sidewalk", "school entrance",
                 "outside school", "outside the school"],
        look="day", surface="concrete", ambience=("amb_street", 30),
        regions=[((-200, 5.5, 200, 60), "grass")],
        stage=(-30, -4, 30, 4.5), lanes=[(-70, -2.5, 70, -2.5), (-70, 3.0, 70, 3.0)],
        spots=[(-16, -1.5, 30), (-13.5, -2.5, -60), (18, 2.5, 200), (20, 1.0, 130)]),
    "school_hall": dict(
        use="inside school: hallway, lockers, between classes, running in the hall, fire drill",
        aliases=["classroom", "class", "lesson", "hall", "hallway", "corridor", "lockers", "detention", "school",
                 "assembly", "auditorium", "ceremony"],
        look="hall", surface="tile", ambience=("amb_school_hall", 28),
        stage=(-50, -5.5, 50, 5.5), lanes=[(-60, -5.0, 60, -5.0), (-60, 4.6, 60, 4.6)],
        spots=[(-14, -6.2, 0), (-12.2, -6.0, -40), (15, -6.2, 20), (17, -6.1, -30), (24, 6.0, 180)]),
    "school_hall_night": dict(
        use="the school hallway after hours: empty, lights off, moonlight",
        aliases=["classroom at night", "hallway at night", "school at night"],
        look="hall_night", surface="tile", ambience=("amb_house", 32),
        stage=(-50, -5.5, 50, 5.5), lanes=[], spots=[]),
    "cafeteria": dict(
        use="school cafeteria, lunch, lunch lady, food",
        aliases=["cafeteria", "canteen", "lunchroom", "lunch"],
        look="hall", surface="tile", ambience=("amb_school_hall", 26),
        stage=(-14, -3, 14, 4), lanes=[(-30, 9.5, 30, 9.5), (-30, 3.5, -8, 3.5)],
        spots=[(-12, 6.5, 160), (12, 7.5, 200), (9.5, 7.0, 150)]),
    "bedroom": dict(
        use="kid's bedroom, mirror, getting ready, at home inside, thinking alone",
        aliases=["bedroom", "bed", "waking up", "apartment", "home", "house inside"],
        look="room", surface="wood", ambience=("amb_house", 34),
        regions=[((-4.5, -6.5, 4.5, 2.5), "carpet")],
        stage=(-6, -8, 6, 6), lanes=[], spots=[]),
    "park": dict(
        use="park, playground, outside fun, weekend",
        aliases=["park", "playground", "garden", "grass"],
        look="day", surface="grass", ambience=("amb_park", 28),
        regions=[((-200, -3, 200, 3), "concrete")],
        stage=(-20, -3, 20, 8), lanes=[(-70, 0.5, 70, 0.5), (-70, -16, 70, -16)],
        spots=[(-14, 10, 200), (16, 11, 160)]),
}


SETLIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "render", "setlib")
RECIPES = os.path.join(SETLIB, "recipes")


def _load_setlib():
    """Saved sets (render/setlib/<name>.json) join the catalogue, so a set built once is reused forever."""
    for folder in (SETLIB, RECIPES):
        if not os.path.isdir(folder):
            continue
        for f in os.listdir(folder):
            if not f.endswith(".json"):
                continue
            d = json.load(open(os.path.join(folder, f), encoding="utf8"))
            d["ambience"] = tuple(d["ambience"]) if d.get("ambience") else None
            d["lanes"] = [tuple(x) for x in d.get("lanes", [])]
            d["spots"] = [tuple(x) for x in d.get("spots", [])]
            d["regions"] = [(tuple(r[0]), r[1]) for r in d.get("regions", [])]
            SETS.setdefault(f[:-5], d)


def resolve(name):
    """Canonical set name, or None. A ``<set>_night`` alias resolves to ``<set>``; nothing else does."""
    if not isinstance(name, str) or not name:
        return None
    if name in SETS:
        return name
    if name.endswith("_night") and name[:-6] in SETS:
        return name[:-6]
    return None


def exists(name):
    """True when ``name`` is a built-in/saved set or a known ``_night`` alias."""
    return resolve(name) is not None


def get(name):
    key = resolve(name)
    if key is None:
        raise KeyError("unknown set %r (known: %s)" % (name, ", ".join(sorted(SETS))))
    return SETS[key]


_load_setlib()


def built_in_props(name):
    """Prop kinds this set builds itself (recipe/``props`` metadata), lower-case names."""
    out = set()
    for p in get(name).get("props") or []:
        if not isinstance(p, dict):
            continue
        for key in ("kind", "prop", "name"):
            v = p.get(key)
            if isinstance(v, str) and v:
                out.add(v.lower())
    return out


def surface(name, x, y):
    info = get(name)
    for (x0, y0, x1, y1), kind in info.get("regions", []):
        if x0 <= x <= x1 and y0 <= y <= y1:
            return kind
    return info["surface"]
