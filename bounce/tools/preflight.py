"""One staging audit used by `check`, `preview`, `final` and story_render.

A plan is built here without drawing. Every important failure is reported, and rendering refuses to start while
anything is wrong. This is deliberately the same audit everywhere: a video must not pass `check` and then be
rendered with a different, weaker set of rules.
"""
import importlib.util
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera"), HERE]
import plan_story  # noqa: E402
import picture_check  # noqa: E402
import setinfo  # noqa: E402
import shot_check  # noqa: E402


def _story_module(clip):
    path = os.path.join(clip, "story.py")
    if not os.path.exists(path):
        raise ValueError("story.py is missing: run `make_video.py new` (or the website generator) first")
    spec = importlib.util.spec_from_file_location("preflight_story_" + os.path.basename(clip), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _prop_xyz(path, t):
    """Position of a moving prop at time t from its path [(t, x, y, yaw[, z]), ...] (clamped at the ends)."""
    keys = sorted(path, key=lambda k: k[0])
    pt = lambda k: (k[1], k[2], k[4] if len(k) > 4 else 0.0)
    if t <= keys[0][0]:
        return pt(keys[0])
    for k0, k1 in zip(keys, keys[1:]):
        if t <= k1[0]:
            u = (t - k0[0]) / max(1e-6, k1[0] - k0[0])
            return tuple(a + (b - a) * u for a, b in zip(pt(k0), pt(k1)))
    return pt(keys[-1])


def hook_action(S, secs=1.0, fps=24):
    """Does something big happen in the hook's first second? Any of: a person moves 2.5+ studs (run, fall, launch,
    crowd surge; measured as the farthest point from where they started, so a fall-and-bounce counts), a visible
    acting gesture (head/arm/torso motion), a moving prop travels 2.5+ studs, or a body visibly changes size."""
    fr = S.bake(fps)["frames"][:int(secs * fps)]
    people = size = 0.0
    for n in fr[0]["actors"]:
        p0, g0 = fr[0]["actors"][n]["loc"], fr[0]["actors"][n].get("girth", 0.0)
        for f in fr:
            people = max(people, math.dist(p0, f["actors"][n]["loc"]))
            size = max(size, abs(f["actors"][n].get("girth", 0.0) - g0))
    props = 0.0
    for p in S.props:
        if p.get("path") and len(p["path"]) > 1:
            q0 = _prop_xyz(p["path"], 0.0)
            props = max(props, max(math.dist(q0, _prop_xyz(p["path"], j / fps)) for j in range(len(fr))))
    gesture = 0.0
    gesture_channels = ("head.nod", "head.turn", "head.tilt", "larm.swing", "larm.raise",
                        "rarm.swing", "rarm.raise", "torso.pitch", "torso.roll", "torso.twist")
    end = min(secs, S.duration)
    for actor in S.actors:
        for channel in gesture_channels:
            start_value = actor.value(channel, 0.0)
            for frame in range(1, max(2, int(end * fps))):
                t = frame / fps
                gesture = max(gesture, abs(actor.value(channel, t) - start_value))
    ok = people >= 2.5 or gesture >= 8.0 or props >= 2.5 or size >= 0.3
    return ok, "people move max %.1f studs, gesture %.1f deg, props %.1f, size change %.2f" % (
        people, gesture, props, size)


_ROOT = ("walk", "run", "scurry", "carry", "ride", "rock_race", "fall", "drop", "fall_back", "slide", "backwards",
         "jump", "hop", "sink", "pop", "lie", "sleep", "get_up", "help_up", "scoop")
_ARMS = ("larm.swing", "larm.raise", "larm.twist", "rarm.swing", "rarm.raise", "rarm.twist")
_HEAD = ("head.nod", "head.turn", "head.tilt")
_ACT = {
    "walk": ("root.x", "root.y"), "run": ("root.x", "root.y"), "scurry": ("root.x", "root.y"),
    "carry": ("root.x", "root.y"), "ride": ("root.x", "root.y"), "rock_race": ("root.x", "root.y"),
    "fall": ("root.z", "root.yaw", "torso.pitch", "torso.roll"), "drop": ("root.z", "torso.pitch"),
    "fall_back": ("root.z", "root.yaw", "torso.pitch", "torso.roll"),
    "slide": ("root.x", "root.y"), "backwards": ("root.x", "root.y"), "jump": ("root.z",), "hop": ("root.z",),
    "sink": ("root.z",), "pop": ("root.z",), "lie": ("root.z", "root.ground", "torso.pitch"),
    "sleep": ("root.z", "root.ground", "torso.pitch"),
    "get_up": ("root.z", "torso.pitch", "lleg.swing", "rleg.swing"), "help_up": _ARMS,
    "scoop": _ARMS,
    "turn": ("root.yaw",), "wave": _ARMS, "point": _ARMS, "shock": _ARMS + _HEAD,
    "nod": ("head.nod",), "look": _HEAD, "hold": _ARMS, "selfie": _ARMS, "photo": _ARMS, "loop": _ARMS,
    "sit": ("root.z", "torso.pitch", "lleg.swing", "rleg.swing"), "stand": ("root.z", "torso.pitch"),
    "eat": _ARMS, "give": _ARMS, "hug": _ARMS,
    "high_five": _ARMS, "draw": _ARMS, "alive": _HEAD + _ARMS,
    "pose": _ARMS + _HEAD + ("torso.pitch", "torso.roll", "torso.twist"),
    "think": _ARMS, "cry": _ARMS + _HEAD, "laugh": _HEAD, "dance": _ARMS, "clap": _ARMS,
    "slap": _ARMS, "punch": _ARMS, "hit": _ARMS, "fly": ("root.z",), "land": ("root.z",),
}
_PRE = {"fall": 0.65, "drop": 0.85, "fall_back": 0.55}
_POST = {"get_up": 1.2, "help_up": 1.2, "scoop": 0.8, "stand": 0.7, "sit": 0.8, "lie": 0.7, "sleep": 0.7}


def check_action_effects(S, plan, i, window=0.45):
    """Report actions that were declared but did not visibly change the body during their narration."""
    out = []
    beat = plan.p["beats"][i]
    actors = {a.name: a for a in S.actors}
    for d in beat.get("do", []):
        verb = d.get("do")
        if verb in ("sfx", "hide", "show", "vanish", "turkey", "unturkey", "bug", "cure"):
            continue
        chans = _ACT.get(verb)
        a = actors.get(d.get("who"))
        if chans is None or a is None:
            continue
        try:
            t0 = plan.action_time(i, d)
        except ValueError:
            continue
        t0 = min(max(0.0, t0), max(0.0, S.duration - 0.02))
        if verb in _PRE:
            start, t1 = max(0.0, t0 - _PRE[verb]), min(S.duration - 0.001, t0 + 0.08)
        elif verb in _POST:
            start, t1 = t0, min(S.duration - 0.001, t0 + _POST[verb])
        else:
            start, t1 = t0, min(S.duration - 0.001, t0 + window)
        if t1 <= start + 0.04:
            continue
        if not a.visible_at(start) and not a.visible_at(t1):
            continue
        v0 = a.sample(start)
        delta = 0.0
        for k in range(1, 9):
            v = a.sample(start + (t1 - start) * k / 8.0)
            delta = max(delta, max(abs(v.get(c, 0.0) - v0.get(c, 0.0)) for c in chans))
        need = 0.18 if any(c.startswith("root.x") or c.startswith("root.y") for c in chans) else (
            0.12 if any(c.startswith("root.z") for c in chans) else 4.0)
        if delta < need:
            out.append("ACTION: %s by %s at %.2fs produced no visible motion (%s changed %.2f, needs %.2f)"
                       % (verb, a.name, t0, " / ".join(chans), delta, need))
    return out


def audit(clip):
    """-> {"fatal": [message], "beats": [{i, name, t0, t1, set, msgs}], "count": n} without printing."""
    clip = os.path.abspath(clip)
    fatal, beats = [], []
    pp = os.path.join(clip, "plan.json")
    if not os.path.exists(pp):
        return {"fatal": ["plan.json is missing"], "beats": [], "count": 1}
    try:
        plan = plan_story.Plan(clip)
    except Exception as e:
        return {"fatal": ["plan/timings: %s" % e], "beats": [], "count": 1}
    raw = plan.p
    for i, msg in plan_story.validate_sets(raw):
        fatal.append("beat %d SET: %s" % (i, msg))
    for i, msg in plan.validate():
        if i < 0:
            fatal.append(msg)
        else:
            beats.append(dict(i=i, name="b%02d" % i, t0=plan.p["beats"][i]["_t0"],
                              t1=plan.p["beats"][i]["_t1"], set=raw["beats"][i].get("set"), msgs=[msg]))
    by_i = {b["i"]: b for b in beats}
    for i, missing, waived, warn in picture_check.check_plan(raw):
        b = by_i.setdefault(i, dict(i=i, name="b%02d" % i, t0=plan.p["beats"][i]["_t0"],
                                    t1=plan.p["beats"][i]["_t1"], set=raw["beats"][i].get("set"), msgs=[]))
        for word, need in missing:
            b["msgs"].append("PICTURE: the line says %r but the beat stages none of: %s" % (word, need))
        for word, why in waived:
            b["msgs"].append("picture waiver %r: %s   <- show the user" % (word, why))
        for x in warn:
            b["msgs"].append("picture warning: %s" % x)
    try:
        story = _story_module(clip)
    except Exception as e:
        fatal.append("story.py: %s" % e)
        return {"fatal": fatal, "beats": sorted(beats, key=lambda b: b["i"]),
                "count": len(fatal) + sum(len(b["msgs"]) for b in beats)}
    want = plan.segments()
    got = [tuple(s[:4]) for s in story.SEGMENTS]
    if got != [tuple(s[:4]) for s in want]:
        fatal.append("story.py SEGMENTS do not match plan.json/timings.json: regenerate story.py")
    for i, seg in enumerate(story.SEGMENTS):
        name, t0, t1, set_name = seg[:4]
        b = by_i.setdefault(i, dict(i=i, name=name, t0=t0, t1=t1, set=set_name, msgs=[]))
        b["name"], b["t0"], b["t1"], b["set"] = name, t0, t1, set_name
        if not setinfo.exists(set_name):
            b["msgs"].append("unknown set %r: build it (render/setlib) first" % set_name)
            continue
        os.environ["SEG"] = str(i)
        try:
            S = story.build(i)
        except Exception as e:
            b["msgs"].append("BUILD: %s" % e)
            continue
        for t, x, y, ov in S.collisions():
            b["msgs"].append("bodies overlap: %s + %s at %.2fs (%.2f studs)" % (x, y, t, ov))
        b["msgs"] += shot_check.check(S)
        cuts = sorted([c[0] for c in S.cuts] + [S.duration])
        for c0, c1 in zip(cuts, cuts[1:]):
            if c1 - c0 > 3.05:
                b["msgs"].append("shot %.1f-%.1fs is %.1fs long (max 3 s)" % (c0, c1, c1 - c0))
        b["msgs"] += check_action_effects(S, plan, i)
        if i == 0:
            ok, what = hook_action(S)
            if not ok:
                b["msgs"].append("HOOK: nothing big happens in the first second (%s): stage this premise's own "
                                 "action at w0 (a fall, crowd surge, crash, prop flying in, growing...)" % what)
    beats = sorted(by_i.values(), key=lambda b: b["i"])
    return {"fatal": fatal, "beats": beats,
            "count": len(fatal) + sum(len(b["msgs"]) for b in beats)}


def report(result):
    """Print the audit in the familiar `check` format. Returns the problem count."""
    for msg in result["fatal"]:
        print("PLAN: " + msg)
    for b in result["beats"]:
        print("beat %2d %-14s %5.2f-%5.2f %-16s %s"
              % (b["i"], b["name"], b["t0"], b["t1"], b["set"] or "?", "ok" if not b["msgs"] else ""))
        for m in b["msgs"]:
            print("    - " + m)
    print("\n%d problem(s)" % result["count"])
    return result["count"]


def gate(clip, what="render"):
    """Print the audit and stop when anything important fails. -> True when clear."""
    result = audit(clip)
    if result["count"]:
        report(result)
        print("\n%s refused: fix the %d problem(s) above first." % (what, result["count"]))
        return False
    return True
