"""Picture check: does each beat STAGE what its line names? (user rule 2026-11-19)

The vocabulary is bounce/core/picture_words.json. For every word of a beat's text that is in it, the beat must carry
one of the listed kinds of evidence (a set, a named prop, a held item, a verb, a face, a creature, a bus, a crowd).
Waivers: "not_shown": {"word": "why"} in the beat; every waiver is printed so the user sees it.

    problems, waivers, warnings = check_plan(plan_dict)
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
VOCAB = json.load(open(os.path.join(HERE, "..", "core", "picture_words.json"), encoding="utf8"))["entries"]
import sys  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "core"))
import propinfo  # noqa: E402
import setinfo  # noqa: E402
RENDERABLE_HELD = set(propinfo.HAND)            # hand items the renderer builds (proplib + phone/camera)


def _evidence(b):
    ev = set()
    s = b.get("set")
    if isinstance(s, str) and s:
        ev.add("set:" + s)
        alias = setinfo.resolve(s)
        if alias and alias != s:
            ev.add("set:" + alias)             # school_front_night also satisfies "street" (school_front)
        if s.endswith("_night") and s != "baseplate_night":
            base = s[:-6]
            if setinfo.exists(base):
                ev.add("set:" + base)          # school_hall_night also satisfies "hallway" (school_hall)
        for kind in setinfo.built_in_props(s):  # a recipe's desk/table/stove is really in the picture
            ev.add("prop:" + kind)
    for p in b.get("props", []):
        for nm in {p.get("name"), p.get("prop")} - {None}:
            ev.add("prop:" + nm.lower())
            if p.get("prop") or p.get("kind") == "model" or p.get("model"):
                ev.add("model:" + nm.lower())
        if p.get("prop") in ("homework", "homework_desk"):
            ev.add("prop:homework")
        path = p.get("path") or []
        if len(path) > 1:
            z0 = path[0][4] if len(path[0]) > 4 else 0.0
            z1 = path[-1][4] if len(path[-1]) > 4 else 0.0
            dx = float(path[-1][1]) - float(path[0][1])
            dy = float(path[-1][2]) - float(path[0][2])
            if abs(float(z1) - float(z0)) > 0.6:
                ev.update({"verb:fly", "verb:fall", "verb:drop"})   # a prop really lifts off / drops
            elif (dx * dx + dy * dy) ** 0.5 > 3.0:
                ev.add("verb:fly")                                   # a prop really crosses the set
    for d in b.get("do", []):
        v = d.get("do")
        ev.add("verb:" + str(v))
        if v == "hold":
            ev.add("held:" + d.get("item", "phone"))
            ev.add("held:*")
        if v == "selfie":
            ev.add("held:phone")
            if d.get("sink", 0.3):
                ev.add("verb:sink")
        if v == "photo":
            ev.add("held:" + d.get("item", "camera"))
        if d.get("face"):
            ev.add("face:" + d["face"])
        if v == "sit" and str(d.get("on", "")).startswith("swing"):
            ev.update({"verb:swing", "prop:swing"})
        if v == "sleep":
            ev.update({"verb:lie", "face:sleep"})
        if v in ("eat", "give") and d.get("item"):
            ev.add("held:" + d["item"])
            ev.add("held:*")
        if v == "ride":
            ev.add("prop:bike")
        if v == "bug":                                   # cooties stages: 0-1 spots, 2 antennae, 3 wings
            st = float(d.get("to", 1))
            ev.update({"bug:spots"} | ({"bug:antennae"} if st >= 2 else set()) | ({"bug:wings"} if st >= 3 else set()))
        if v == "draw":
            ev.update({"held:" + d.get("item", "marker"), "held:*"})
        if v == "scoop":
            ev.update({"verb:carry", "held:*"})
    for _n, st in (b.get("bugs") or {}).items():
        st = float(st)
        if st > 0:
            ev.update({"bug:spots"} | ({"bug:antennae"} if st >= 2 else set()) | ({"bug:wings"} if st >= 3 else set()))
    if b.get("flying"):
        ev.add("verb:fly")
    if b.get("signs"):
        ev.add("sign")
    for tk in b.get("turkeys", []):
        style = str(tk.get("style", "turkey"))
        ev.add("creature:" + style)
        ev.add("creature:" + style.partition(":")[0])
        if tk.get("walk"):                               # a creature walking counts as walking (the Gatekeeper)
            ev.update({"verb:walk", "verb:run"} if tk.get("speed", 5.5) > 7 else {"verb:walk"})
        if style.partition(":")[0] in ("beetle", "ladybug", "firefly", "cootie", "queen"):  # (dog is not a bug)
            ev.add("creature:bug")
    if b.get("bus") is not None:
        ev.add("bus")
    life = b.get("life", [0, 0])
    if b.get("followers") or (life and sum(life) >= 6):
        ev.add("crowd")
    return ev


def _words(text):
    return [w for w in re.findall(r"[a-z][a-z'\-]*", text.lower())]


def _entry_words(text, entry):
    """Words in text minus the senses this entry opts out of (e.g. "steps forward" is walking, not stairs)."""
    for pat in entry.get("ignore_phrases", ()):
        text = re.sub(pat, " ", text)
    return set(_words(text))


def check_beat(b):
    """-> (missing [(word, need)], waived [(word, why)], warnings [str])"""
    ev = _evidence(b)
    text = b["text"].lower()
    words = set(_words(text))
    waive = {k.lower(): v for k, v in (b.get("not_shown") or {}).items()}
    missing, waived, warn = [], [], []
    for e in VOCAB:
        hits = _entry_words(text, e) if e.get("ignore_phrases") else words
        hit = next((w for w in e["words"] if w in hits), None)
        if hit is None:
            continue
        ok = any(all(part in ev for part in need.split("+")) for need in e["need"])
        if ok:
            continue
        key = next((w for w in e["words"] if w in waive), None)
        if key:
            waived.append((hit, waive[key]))
        else:
            missing.append((hit, " or ".join(e["need"])))
    for d in b.get("do", []):
        if d.get("do") == "hold" and d.get("item", "phone") not in RENDERABLE_HELD:
            warn.append("held item %r is not built in the renderer yet (only %s)" % (d.get("item"), sorted(RENDERABLE_HELD)))
    for p in b.get("props", []):
        if p.get("name") and not (p.get("prop") or p.get("kind") == "model" or p.get("model")):
            warn.append("prop %r is a plain box (looks like a placeholder)" % p["name"])
    return missing, waived, warn


def check_plan(plan):
    out = []
    for i, b in enumerate(plan["beats"]):
        m, w, x = check_beat(b)
        out.append((i, m, w, x))
    return out


if __name__ == "__main__":
    import sys
    p = json.load(open(sys.argv[1], encoding="utf8"))
    bad = 0
    for i, m, w, x in check_plan(p):
        for word, need in m:
            bad += 1
            print("beat %2d PICTURE: line says %r but the beat stages none of: %s" % (i, word, need))
        for word, why in w:
            print("beat %2d waived %r: %s" % (i, word, why))
        for s in x:
            print("beat %2d warn: %s" % (i, s))
    print(bad, "picture problem(s)")
