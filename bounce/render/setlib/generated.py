"""Recipe-built sets: one data file per place, one generic builder here.

A recipe is JSON in render/setlib/recipes/<name>.json. It describes the floor, walls, size, lighting mood and a list
of props by archetype. Adding a new place means adding a recipe, not a new Python file or a keyword branch in the
story planner. Metadata (use/stage/lanes/spots/ambience) is read by core/setinfo.py from the same file.
"""
import json
import math
import os

import proplib
import sets as S

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPES = os.path.join(HERE, "recipes")


def _recipe(name):
    base = name[:-6] if name.endswith("_night") and name != "baseplate_night" else name
    path = os.path.join(RECIPES, base + ".json")
    if not os.path.exists(path):
        raise ValueError("no recipe for set %r" % name)
    return json.load(open(path, encoding="utf8")), base


def _mat(cache, color, rough=0.65):
    key = (color, rough)
    if key not in cache:
        cache[key] = S.mat("gen_%s_%s" % (color.lstrip("#"), int(rough * 100)), color, rough)
    return cache[key]


def _lib(name, x, y, yaw=0.0, scale=1.0):
    r = proplib.build(name)
    r.location = (x, y, 0.0)
    r.rotation_euler = (0, 0, math.radians(yaw))
    r.scale = (scale, scale, scale)
    return r


def _desk(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    top = M(p.get("color", "#c8a06a"))
    leg = M(p.get("leg", "#6b7280"))
    B.box((x, y, 2.9), (4.2, 2.2, 0.25), top, yaw)
    for dx, dy in ((-1.8, -0.9), (1.8, -0.9), (-1.8, 0.9), (1.8, 0.9)):
        B.box((x + dx, y + dy, 1.45), (0.22, 0.22, 2.9), leg, yaw)
    if p.get("screen"):
        B.box((x, y, 4.2), (1.8, 0.12, 1.15), M("#1f2937"), yaw)
        B.box((x, y - 0.02, 4.2), (1.55, 0.08, 0.9), S.emit_mat("gen_screen", "#7dd3fc", 1.4), yaw)
        B.box((x, y, 3.55), (0.6, 0.5, 0.18), leg, yaw)


def _chair(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#475569"))
    B.box((x, y, 1.7), (1.7, 1.7, 0.25), c, yaw)
    B.box((x, y - 0.72, 2.85), (1.7, 0.22, 2.3), c, yaw)
    for dx, dy in ((-0.65, -0.65), (0.65, -0.65), (-0.65, 0.65), (0.65, 0.65)):
        B.box((x + dx, y + dy, 0.85), (0.16, 0.16, 1.7), c, yaw)


def _table(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    top = M(p.get("color", "#d6b98c"))
    leg = M(p.get("leg", "#8b5e34"))
    B.box((x, y, 3.0), (5.0, 3.0, 0.3), top, yaw)
    for dx, dy in ((-2.1, -1.2), (2.1, -1.2), (-2.1, 1.2), (2.1, 1.2)):
        B.box((x + dx, y + dy, 1.5), (0.25, 0.25, 3.0), leg, yaw)


def _counter(B, M, p):
    x, y = p["pos"][:2]
    w, d = p.get("w", 8.0), p.get("d", 3.0)
    yaw = p.get("yaw", 0)
    cab = M(p.get("color", "#e5e7eb"))
    top = M(p.get("top", "#94a3b8"))
    B.box((x, y, 1.7), (w, d, 3.4), cab, yaw)
    B.box((x, y, 3.5), (w + 0.3, d + 0.3, 0.25), top, yaw)


def _shelf(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#7c5a3a"))
    B.box((x, y, 3.0), (4.0, 1.1, 6.0), c, yaw)
    for k in range(4):
        B.box((x, y, 0.8 + k * 1.45), (4.1, 1.2, 0.12), M("#c8a06a"), yaw)
    for k in range(7):
        B.box((x - 1.5 + k * 0.45, y - 0.2, 1.5 + (k % 3) * 1.45), (0.29, 0.2, 0.9),
              M(["#ef4444", "#3b82f6", "#22c55e", "#f59e0b", "#a855f7"][k % 5]), yaw)


def _bed(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    frame = M(p.get("color", "#8b5e34"))
    B.box((x, y, 1.2), (5.4, 8.4, 0.5), frame, yaw)
    B.box((x, y, 2.0), (5.0, 8.0, 0.9), M("#f8fafc"), yaw)
    B.box((x, y - 2.7, 2.7), (3.6, 1.4, 0.7), M("#ffffff"), yaw)
    B.box((x, y + 0.9, 2.55), (5.0, 6.0, 0.35), M(p.get("blanket", "#60a5fa")), yaw)


def _lockers(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#2563eb"))
    for k in range(6):
        dx = -5.0 + k * 2.0
        B.box((x + dx, y, 3.3), (1.85, 1.2, 6.6), c, yaw)
        B.box((x + dx + 0.65, y - 0.62, 3.4), (0.12, 0.12, 0.6), M("#cbd5e1"), yaw)


def _tree(B, M, p):
    x, y = p["pos"][:2]
    s = p.get("scale", 1.0)
    B.cone((x, y, 0.0), 0.55 * s, 0.4 * s, 4.2 * s, M(p.get("trunk", "#7c4a21")), sides=7)
    for k, (r, h) in enumerate(((3.4, 3.2), (2.7, 2.7), (1.8, 2.1))):
        B.cone((x, y, 3.3 * s + k * 2.1 * s), r * s, 0.0, h * s, M(p.get("leaf", "#2f7d32")), sides=8)


def _rock(B, M, p):
    x, y = p["pos"][:2]
    s = p.get("scale", 1.0)
    B.cone((x, y, 0.0), 1.5 * s, 0.7 * s, 2.0 * s, M(p.get("color", "#6b7280")), sides=6, rot=0.4)


def _building(B, M, p):
    x, y = p["pos"][:2]
    w, d, h = p.get("size", [12, 10, 30])
    c = M(p.get("color", "#334155"))
    B.box((x, y, h / 2), (w, d, h), c)
    win = S.emit_mat("gen_win_%d" % int(abs(x + y)), p.get("window", "#fde68a"), 1.1)
    cols = max(1, int(w / 3))
    rows = max(1, int(h / 4))
    for cx in range(cols):
        for cz in range(rows):
            wx = x - w / 2 + 1.8 + cx * (w - 3.6) / max(1, cols - 1) if cols > 1 else x
            wz = 2.0 + cz * (h - 3.0) / max(1, rows - 1) if rows > 1 else h / 2
            B.box((wx, y - d / 2 - 0.06, wz), (1.3, 0.12, 1.5), win)


def _bleachers(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#9ca3af"))
    for k in range(5):
        B.box((x, y + k * 1.6, 0.45 + k * 0.75), (22.0, 1.6, 0.9 + k * 1.5), c, yaw)


def _goal(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    post = M(p.get("color", "#f8fafc"))
    for dx in (-6.0, 6.0):
        B.box((x + dx, y, 4.0), (0.5, 0.5, 8.0), post, yaw)
    B.box((x, y, 8.0), (12.5, 0.5, 0.5), post, yaw)


def _streetlamp(B, M, p):
    x, y = p["pos"][:2]
    B.box((x, y, 4.5), (0.35, 0.35, 9.0), M("#374151"))
    B.box((x, y, 9.1), (1.2, 1.2, 0.4), S.emit_mat("gen_lamp", "#fff3c4", 4.0))


def _car(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#dc2626"))
    B.box((x, y, 1.1), (3.0, 6.2, 1.4), c, yaw)
    B.box((x, y, 2.3), (2.6, 3.4, 1.0), M("#93c5fd"), yaw)
    for dx, dy in ((-1.2, -2.0), (1.2, -2.0), (-1.2, 2.0), (1.2, 2.0)):
        B.box((x + dx, y + dy, 0.55), (0.5, 1.1, 1.1), M("#111827"), yaw)


def _torch(B, M, p):
    x, y = p["pos"][:2]
    B.box((x, y, 2.4), (0.3, 0.3, 4.8), M("#5b3a1e"))
    B.box((x, y, 5.1), (0.9, 0.9, 0.8), S.emit_mat("gen_flame", "#fb923c", 4.0))


def _pillar(B, M, p):
    x, y = p["pos"][:2]
    B.box((x, y, 4.0), (1.6, 1.6, 8.0), M(p.get("color", "#d1d5db")))
    B.box((x, y, 0.4), (2.4, 2.4, 0.8), M(p.get("color", "#d1d5db")))
    B.box((x, y, 7.8), (2.4, 2.4, 0.8), M(p.get("color", "#d1d5db")))


def _crate(B, M, p):
    x, y = p["pos"][:2]
    s = p.get("size", 2.4)
    B.box((x, y, s / 2), (s, s, s), M(p.get("color", "#a16207")))


def _plant(B, M, p):
    x, y = p["pos"][:2]
    B.cone((x, y, 0.0), 0.9, 0.7, 1.3, M("#b45309"), sides=8)
    for dx in (-0.6, 0.6):
        B.cone((x + dx, y, 1.1), 0.8, 0.0, 2.2, M("#16a34a"), sides=7)


def _monitor(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    B.box((x, y, 1.9), (0.5, 0.5, 3.8), M("#475569"), yaw)
    B.box((x, y, 3.0), (3.4, 0.3, 2.0), M("#1f2937"), yaw)
    B.box((x, y - 0.2, 3.0), (3.0, 0.1, 1.65), S.emit_mat("gen_mon", "#34d399", 1.3), yaw)


def _stove(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    B.box((x, y, 1.8), (4.0, 2.6, 3.6), M("#e5e7eb"), yaw)
    B.box((x, y, 3.65), (4.1, 2.7, 0.2), M("#111827"), yaw)
    for dx in (-1.1, 1.1):
        B.box((x + dx, y, 3.8), (0.9, 0.9, 0.12), S.emit_mat("gen_burner", "#f97316", 3.0), yaw)


def _fridge(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    B.box((x, y, 3.2), (3.2, 2.6, 6.4), M("#f1f5f9"), yaw)
    B.box((x, y - 1.34, 4.6), (0.2, 0.15, 1.2), M("#94a3b8"), yaw)


def _medical(B, M, p):
    _lib("exam_bed", p["pos"][0], p["pos"][1], p.get("yaw", 0))
    if p.get("cabinet"):
        _lib("medical_cabinet", p["pos"][0] + p.get("cab_dx", 6.0), p["pos"][1] - 2.0, 0)


def _throne(B, M, p):
    x, y = p["pos"][:2]
    yaw = p.get("yaw", 0)
    c = M(p.get("color", "#b45309"))
    B.box((x, y, 1.5), (3.6, 3.0, 3.0), c, yaw)
    B.box((x, y - 1.25, 4.2), (3.6, 0.5, 5.4), c, yaw)
    B.box((x, y, 3.05), (2.8, 2.4, 0.25), M("#fbbf24"), yaw)


def _portal(B, M, p):
    x, y = p["pos"][:2]
    glow = S.emit_mat("gen_portal", p.get("color", "#a855f7"), 3.0)
    for k in range(16):
        a0 = 2 * math.pi * k / 16
        a1 = 2 * math.pi * (k + 1) / 16
        for a in (a0, a1):
            B.box((x + 4.0 * math.cos(a), y, 5.0 + 4.0 * math.sin(a)), (0.7, 0.7, 0.7), glow)


def _campfire(B, M, p):
    x, y = p["pos"][:2]
    for k in range(5):
        a = 2 * math.pi * k / 5
        B.box((x + 1.1 * math.cos(a), y + 1.1 * math.sin(a), 0.25), (0.8, 2.2, 0.5), M("#5b3a1e"), math.degrees(a))
    B.cone((x, y, 0.4), 1.0, 0.0, 2.0, S.emit_mat("gen_fire", "#fb923c", 4.0), sides=7)


def _tent(B, M, p):
    x, y = p["pos"][:2]
    s = p.get("scale", 1.0)
    B.cone((x, y, 0.0), 4.0 * s, 0.0, 5.0 * s, M(p.get("color", "#4d7c0f")), sides=5)


def _street(B, M, p):
    x, y = p["pos"][:2]
    B.box((x, y, 0.02), (8.0, 4.0, 0.04), M("#111827"))
    for k in range(3):
        B.box((x - 2.4 + k * 2.4, y, 0.06), (1.0, 0.25, 0.06), M("#facc15"))


PROPS = {
    "desk": _desk, "chair": _chair, "table": _table, "counter": _counter, "shelf": _shelf,
    "bed": _bed, "lockers": _lockers, "tree": _tree, "rock": _rock, "building": _building,
    "bleachers": _bleachers, "goal": _goal, "streetlamp": _streetlamp, "car": _car,
    "torch": _torch, "pillar": _pillar, "crate": _crate, "plant": _plant, "monitor": _monitor,
    "stove": _stove, "fridge": _fridge, "medical": _medical, "throne": _throne, "portal": _portal,
    "campfire": _campfire, "tent": _tent, "street": _street,
}


def build(rng, lk, name):
    """Build the recipe `name`. Called from sets.build when render/setlib/recipes/<name>.json exists."""
    r, base = _recipe(name)
    w, d, h = r.get("size", [24, 18, 10])
    X0, X1, Y0, Y1 = -w / 2, w / 2, -d / 2, d / 2
    cache = {}
    M = lambda c, rough=0.65: _mat(cache, c, rough)

    floor = M(r.get("floor", "#cbd5e1"), 0.8)
    S.plane("gen_floor", X0 - 40, Y0 - 40, X1 + 40, Y1 + 40, 0.0, floor)

    walls = r.get("walls") or {}
    if walls:
        windows = r.get("windows", [])
        sky = S.emit_mat("gen_sky", (windows[0].get("color", "#bfdbfe") if windows else "#bfdbfe"), 1.8)

        def wall_group(center, size, p, n, color, side):
            B = S.Batch("gen_wall")
            B.box((center[0], center[1], h / 2), (size[0], size[1], h), M(color))
            for win in windows:
                if win.get("wall", "back") != side:
                    continue
                wx, wz, ww, wh = win.get("x", 0), win.get("z", h / 2), win.get("w", 4), win.get("h", 2.5)
                if side in ("back", "front"):
                    wy = Y0 + 0.06 if side == "back" else Y1 - 0.06
                    B.box((wx, wy, wz), (ww, 0.12, wh), M("#dbeafe"))
                    B.box((wx, wy + (0.12 if side == "back" else -0.12), wz), (ww * 0.9, 0.08, wh * 0.9), sky,
                          yaw=0.0)
                else:
                    wx2 = X0 + 0.06 if side == "left" else X1 - 0.06
                    B.box((wx2, wx, wz), (0.12, ww, wh), M("#dbeafe"))
                    B.box((wx2 + (0.12 if side == "left" else -0.12), wx, wz), (0.08, ww * 0.9, wh * 0.9), sky)
            S.cutaway(B.build(), p, n)

        if walls.get("back"):
            wall_group((0, Y0 - 0.25), (w, 0.5), (0, Y0, 0), (0, 1, 0), walls["back"], "back")
        if walls.get("front"):
            wall_group((0, Y1 + 0.25), (w, 0.5), (0, Y1, 0), (0, -1, 0), walls["front"], "front")
        if walls.get("left"):
            wall_group((X0 - 0.25, 0), (0.5, d), (X0, 0, 0), (1, 0, 0), walls["left"], "left")
        if walls.get("right"):
            wall_group((X1 + 0.25, 0), (0.5, d), (X1, 0, 0), (-1, 0, 0), walls["right"], "right")
        if r.get("ceiling"):
            C = S.Batch("gen_ceiling")
            C.box((0, 0, h + 0.2), (w + 40, d + 40, 0.4), M(r.get("ceiling_color", "#e5e7eb")))
            S.cutaway(C.build(shadows=False), (0, 0, h), (0, 0, -1))
        if r.get("lights", True):
            try:
                import sets_school
                sets_school.area_light((0, 0, h - 0.4), (min(14, w * 0.7), min(14, d * 0.7)),
                                       r.get("light_energy", 650.0), "#f4fbff", shadow=True, square=True)
            except Exception:
                pass

    B = S.Batch("gen_props")
    for p in r.get("props", []):
        kind = p.get("kind")
        if kind == "lib":
            _lib(p["prop"], p["pos"][0], p["pos"][1], p.get("yaw", 0), p.get("scale", 1.0))
        elif kind in PROPS:
            PROPS[kind](B, M, p)
        elif kind == "box":
            B.box((p["pos"][0], p["pos"][1], p.get("z", 0.0) + p["size"][2] / 2),
                  tuple(p["size"]), M(p.get("color", "#94a3b8")), p.get("yaw", 0))
        else:
            raise ValueError("recipe %s: unknown prop kind %r" % (name, kind))
    B.build()
    return r
