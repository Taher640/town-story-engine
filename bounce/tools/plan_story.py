"""Automatic staging: plan.json (beats: line, place, marks, actions, optional shots) -> animated segments.

A clip folder with plan.json gets this story.py (make_video.py writes it):

    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
    import plan_story
    FPS, SEGMENTS, frames_of, build = plan_story.load(os.path.dirname(os.path.abspath(__file__)))

plan.json
{
  "cast": {"leo": "red", "mia": "mia"},                 role -> avatar (assets/avatars_classic/<avatar> preferred)
  "beats": [
    {"text": "In this world, when you fall for someone, you literally fall.",   exact script words, in order
     "set": "school_front",                                                     render/sets.py, sets_school, setlib
     "place": {"leo": [-7, 0.5, -90], "mia": [9, -1.5, 90]},                    x, y, yaw (yaw 0 faces the camera +y)
     "do": [{"who": "leo", "do": "run", "to": [-0.5, 0.5], "at": "w0"},
            {"who": "leo", "do": "face", "face": "love", "at": "w5"},
            {"who": "leo", "do": "fall", "at": "w9"}],                          fall: the IMPACT lands at that word
     "shots": [{"at": "w0", "on": "leo", "size": "medium", "height": "chest", "az": 45, "follow": true}],  optional
     "life": [4, 2],            extras: walkers, idle groups (default from the set; [0, 0] = nobody)
     "bus": "w2",               a school bus passes behind (school_front)
     "sfx": [["sparkle", "w5", 0.5]],
     "look": "hall_night"}      optional look override
  ]
}

"at": "wN" = start of the beat's N-th word (0-based), "wN+0.3" / "wN-0.2" offsets, or seconds from the beat start.
Verbs: walk run scurry carry (to [x,y], "stop": false keeps walking), fall (face, direction), fall_back,
drop (height: falls out of the sky, impact at "at"), sink (to/by, slam), pop (out of the floor), slide (dist, after a fall), backwards (dist, dur), get_up,
help_up (target), jump (dx, dy, height), hop, pose (pose, face), look (turn, nod), nod, shock, wave (side),
point (xy), face (face), turn (yaw), alive (until), hide, show, sfx (name, gain), hold (item), sit (on), stand,
lie, sleep (on: bed), eat (item, until), ride (to, until), give (to, item). See STORY_PIPELINE "Using the set".
Actors with no actions in a beat stay alive (breathing). Shots: omitted -> automatic coverage (a cut every
<= 2.2 s, size/angle variety, follow on walkers, a low kick shot on every fall, a punch on reactions). A shot
on one actor tracks that actor's turns by default; set "track": false to hold a deliberate angle.
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera")]
import anim  # noqa: E402
import walk as W  # noqa: E402
import jump as J  # noqa: E402
import fall as FL  # noqa: E402
import sit as SI  # noqa: E402
import act as A  # noqa: E402
import shots as C  # noqa: E402
import crowd  # noqa: E402
import setinfo  # noqa: E402
import propinfo  # noqa: E402
import use as U  # noqa: E402
import shot_check  # noqa: E402

F = anim.F30
FPS = 24
AUTO = [("medium", "chest", 20), ("wide", "chest", -35), ("close", "chest", 10), ("medium", "high", 55),
        ("medium", "ground", -50), ("wide", "high", 35), ("close", "chest", -25)]

# Every verb build_beat() understands. Kept here so a plan is rejected before a half-built scene is rendered.
VERBS = {
    "sfx", "walk", "run", "scurry", "carry", "fall", "drop", "fall_back", "slide", "backwards", "get_up",
    "help_up", "jump", "hop", "pose", "look", "nod", "shock", "wave", "point", "face", "turn", "alive",
    "turkey", "unturkey", "sink", "pop", "hold", "selfie", "photo", "loop", "sit", "stand", "lie", "sleep",
    "eat", "rock_race", "ride", "give", "bug", "cure", "hug", "high_five", "draw", "scoop", "fly", "land",
    "hide", "vanish", "show", "think", "cry", "laugh", "dance", "clap", "slap", "punch", "hit",
}

_TIMING_RE = re.compile(r"w(\d+)\s*([+-]\s*[\d.]+)?$")
_MOVE_VERBS = ("walk", "run", "scurry", "carry", "ride", "rock_race")
_ROOT_VERBS = _MOVE_VERBS + ("fall", "drop", "fall_back", "slide", "backwards", "jump", "hop", "sink", "pop",
                             "lie", "sleep", "get_up", "help_up", "scoop")
_TARGET_KEYS = {"give": "to", "hug": "to", "high_five": "to", "help_up": "target", "scoop": "target",
                "slap": "to", "punch": "to", "hit": "to"}


APP_ROOT = os.path.dirname(B)
AVATAR_DIR = os.path.join(APP_ROOT, "assets", "avatars_classic")


def _avatar_exists(name):
    return bool(name) and os.path.exists(os.path.join(AVATAR_DIR, str(name), "avatar.json"))


def _words(text):
    return [w for w in text.split() if w.strip()]


def _norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def _set_name(b, i):
    """The beat's set, validated. Missing/unknown names never fall back to the baseplate."""
    name = b.get("set")
    if not name:
        raise ValueError("beat %d has no set: every beat needs the place it happens" % i)
    if not setinfo.exists(name):
        raise ValueError("beat %d: unknown set %r (known: %s)" % (i, name, ", ".join(sorted(setinfo.SETS))))
    return name


def validate_sets(plan):
    """-> [(beat_index, message), ...] for missing/unknown locations. Empty means every beat is stageable."""
    out = []
    for i, b in enumerate(plan.get("beats", [])):
        name = b.get("set")
        if not name:
            out.append((i, "no set: every beat needs the place it happens"))
        elif not setinfo.exists(name):
            out.append((i, "unknown set %r (known: %s)" % (name, ", ".join(sorted(setinfo.SETS)))))
    return out


class Plan:
    def __init__(self, clip):
        self.clip = clip
        self.p = json.load(open(os.path.join(clip, "plan.json"), encoding="utf8"))
        tp = os.path.join(clip, "timings.json")
        self.tm = json.load(open(tp)) if os.path.exists(tp) else None
        self._time_beats()

    def _time_beats(self):
        beats = self.p["beats"]
        if not beats:
            raise ValueError("plan.json has no beats: add at least one line of story")
        if self.tm:
            words, times = self.tm["words"], self.tm["times"]
            dur = self.tm["duration"]
        else:                                    # no voice yet: 2.6 words per second placeholder timing
            words = [w for b in beats for w in _words(b["text"])]
            times = [[i / 2.6, (i + 1) / 2.6] for i in range(len(words))]
            dur = len(words) / 2.6 + 0.5
        k = 0
        for bi, b in enumerate(beats):
            b["_i"] = bi
            bw = _words(b["text"])
            if not bw:
                raise ValueError("beat %d has no words: every beat needs the line it performs" % bi)
            b["_wt"] = []
            for w in bw:
                if k >= len(words):
                    raise ValueError(
                        "beat %d: the script has more words than timings.json (%r has no timing); "
                        "run `make_video.py voice %s` again"
                        % (bi, w, os.path.basename(self.clip)))
                if _norm(words[k]) != _norm(w):
                    raise ValueError(
                        "beat %d: script word %r does not match timings.json word %r at index %d; "
                        "the voice and plan are out of sync, so run `make_video.py voice %s` again"
                        % (bi, w, words[k], k, os.path.basename(self.clip)))
                b["_wt"].append(times[k][0])
                k += 1
        if k != len(words):
            raise ValueError(
                "timings.json has %d words but the script has %d; the voice and plan are out of sync "
                "(run `make_video.py voice %s` again)"
                % (len(words), k, os.path.basename(self.clip)))
        for i, b in enumerate(beats):
            t0 = 0.0 if i == 0 else b["_wt"][0]
            t1 = beats[i + 1]["_wt"][0] if i + 1 < len(beats) else dur
            if i + 1 < len(beats) and t1 <= t0:
                raise ValueError("beat %d has no duration: its first word starts at or before beat %d" % (i + 1, i))
            b["_t0"], b["_t1"] = t0, t1
        self.duration = dur

    def validate(self):
        """-> [(beat, message), ...] for staging/timing mistakes that must be fixed before rendering.

        This is deliberately strict: a missing actor, an out-of-range word, an unsupported verb or a timing that
        falls outside its beat is an error, never a default. `check` prints every message; render refuses to run
        while any remain."""
        out = []
        cast = self.p.get("cast")
        if not isinstance(cast, dict) or not cast:
            out.append((-1, "plan.json needs a cast: {role: avatar}"))
            cast = {}
        for role, avatar in cast.items():
            if not _avatar_exists(avatar):
                out.append((-1, "cast role %r uses unknown avatar %r (look in assets/avatars_classic)" % (role, avatar)))
        for i, b in enumerate(self.p.get("beats", [])):
            def at_(where, v):
                try:
                    return _at(b, v, b["_t0"])
                except ValueError as e:
                    out.append((i, "%s: %s" % (where, e)))
                    return None

            place = b.get("place")
            if not isinstance(place, dict) or not place:
                out.append((i, "no place: every beat needs at least one character and an explicit position"))
                place = {}
            for name, p in place.items():
                if name not in cast:
                    out.append((i, "actor %r is not in the cast (cast: %s)" % (name, ", ".join(sorted(cast)) or "empty")))
                if not isinstance(p, (list, tuple)) or len(p) < 2 or not all(
                        isinstance(x, (int, float)) and not isinstance(x, bool) for x in p[:2]):
                    out.append((i, "place for %r must be [x, y, yaw?, sink?]" % name))
            if b.get("look") is not None and not isinstance(b["look"], str):
                out.append((i, "look must be a look name"))
            life = b.get("life")
            if life is not None and (not isinstance(life, (list, tuple)) or len(life) < 2):
                out.append((i, "life must be [walkers, idle_groups]"))

            props = b.get("props") or []
            prop_names = set()
            for pr in props:
                if not isinstance(pr, dict):
                    out.append((i, "every prop entry must be an object"))
                    continue
                if pr.get("prop"):
                    if pr["prop"] not in propinfo.PROPS:
                        out.append((i, "unknown prop %r (known: %s)" % (pr["prop"], ", ".join(sorted(propinfo.PROPS)))))
                    prop_names.add(str(pr.get("name", pr["prop"])).lower())
                    prop_names.add(str(pr["prop"]).lower())
                    if pr.get("on"):
                        sname = setinfo.resolve(b.get("set")) or b.get("set")
                        if pr["on"] not in propinfo.SURFACES.get(sname, {}):
                            out.append((i, "prop %r cannot stand on %r in set %r" % (pr["prop"], pr["on"], sname)))
                    if not pr.get("on") and not isinstance(pr.get("pos"), (list, tuple)):
                        out.append((i, "prop %r needs pos [x, y, z] (or on: furniture)" % pr["prop"]))
                    last = -1.0
                    for key in pr.get("path") or []:
                        if not isinstance(key, (list, tuple)) or len(key) < 3:
                            out.append((i, "prop path key %r needs [time, x, y, yaw...]" % (key,)))
                            continue
                        tt = at_("prop %r path" % pr["prop"], key[0])
                        if tt is not None:
                            if tt < last - 1e-6:
                                out.append((i, "prop %r path times must be in order" % pr["prop"]))
                            last = tt
                    if pr.get("show") is not None:
                        at_("prop %r show" % pr["prop"], pr["show"])
                    if pr.get("hide") is not None:
                        at_("prop %r hide" % pr["prop"], pr["hide"])
                else:
                    if not isinstance(pr.get("pos"), (list, tuple)) or not isinstance(pr.get("size"), (list, tuple)):
                        out.append((i, "box prop needs pos [x, y, z] and size [x, y, z]"))
                    if pr.get("name"):
                        prop_names.add(str(pr["name"]).lower())

            seen_root = {}
            move_targets = {}
            for d in b.get("do") or []:
                if not isinstance(d, dict):
                    out.append((i, "every action must be an object"))
                    continue
                verb = d.get("do")
                if verb not in VERBS:
                    out.append((i, "unknown verb %r (known: %s)" % (verb, ", ".join(sorted(VERBS)))))
                    continue
                if verb == "sfx":
                    if not d.get("name"):
                        out.append((i, "sfx action needs a name"))
                    at_("sfx", d.get("at", 0.0))
                    continue
                who = d.get("who")
                if who not in place:
                    out.append((i, "action %r is assigned to %r, who has no place in this beat" % (verb, who)))
                    continue
                t = at_("%s by %s at" % (verb, who), d.get("at", 0.0))
                if verb in _TARGET_KEYS:
                    key = _TARGET_KEYS[verb]
                    target = d.get(key)
                    if target not in place:
                        out.append((i, "%s by %s needs %s: an actor placed in this beat (got %r)"
                                    % (verb, who, key, target)))
                    elif target == who:
                        out.append((i, "%s by %s cannot target themselves" % (verb, who)))
                if verb in ("walk", "run", "scurry", "carry", "ride", "rock_race"):
                    to = d.get("to")
                    if not isinstance(to, (list, tuple)) or len(to) < 2 or not all(
                            isinstance(x, (int, float)) and not isinstance(x, bool) for x in to[:2]):
                        out.append((i, "%s by %s needs to [x, y]" % (verb, who)))
                    else:
                        move_targets.setdefault(who, []).append((verb, tuple(to[:2]), t))
                if verb in _ROOT_VERBS and t is not None:
                    key = (who, round(t, 2))
                    if key in seen_root:
                        out.append((i, "%s and %s both move %s at %.2fs: the second would overwrite the first"
                                    % (seen_root[key], verb, who, t)))
                    else:
                        seen_root[key] = verb
                if verb in ("fall", "drop", "fall_back", "slide", "backwards", "jump", "hop", "sink", "pop",
                            "lie", "sleep", "get_up", "help_up", "scoop", "hold", "selfie", "photo", "loop",
                            "sit", "stand", "eat", "ride", "draw", "give", "alive", "sleep"):
                    if "until" in d:
                        u = at_("%s by %s until" % (verb, who), d["until"])
                        if t is not None and u is not None and u < t - 0.01:
                            out.append((i, "%s by %s ends (%.2fs) before it starts (%.2fs)" % (verb, who, u, t)))
                if verb == "face" and not isinstance(d.get("face"), str):
                    out.append((i, "face by %s needs a face name" % who))
                if verb == "pose" and not isinstance(d.get("pose"), (str, dict)):
                    out.append((i, "pose by %s needs a pose name or dict" % who))
                if verb == "hold" and d.get("item", "phone") not in propinfo.HAND:
                    out.append((i, "hold by %s: %r is not a hand prop" % (who, d.get("item", "phone"))))
                if verb == "give" and d.get("item", "cookie") not in propinfo.HAND:
                    out.append((i, "give by %s: %r is not a hand prop" % (who, d.get("item", "cookie"))))
                if verb == "point" and (not isinstance(d.get("xy"), (list, tuple)) or len(d["xy"]) < 2):
                    out.append((i, "point by %s needs xy [x, y]" % who))
                if verb == "turn" and not isinstance(d.get("yaw", 0.0), (int, float)):
                    out.append((i, "turn by %s needs a numeric yaw" % who))
                if verb == "sit":
                    on = d.get("on", "floor")
                    if on != "floor":
                        sname = setinfo.resolve(b.get("set")) or b.get("set")
                        seat_prop = any(on in (p.get("name"), p.get("prop")) for p in b.get("props", []))
                        if (not on.startswith("swing") and not seat_prop
                                and on not in propinfo.SEATS.get(sname, {})):
                            out.append((i, "sit by %s: %r is not a seat in %r" % (who, on, sname)))
                if verb in ("turkey", "unturkey") and not d.get("id"):
                    out.append((i, "%s by %s needs id" % (verb, who)))
            # A walker must not stop inside somebody who is already standing there.
            for who, lst in move_targets.items():
                for (verb, to, t) in lst:
                    for other, p in place.items():
                        if other == who or not isinstance(p, (list, tuple)) or len(p) < 2:
                            continue
                        if math.dist(to, p[:2]) < 1.6:
                            out.append((i, "%s (%s) walks to (%.1f, %.1f), inside %s's place: they would overlap"
                                        % (who, verb, to[0], to[1], other)))
            # Two actors walking to the same point would land inside each other.
            for (who, verb, to, t) in [(w, v, p, t) for w, lst in move_targets.items() for (v, p, t) in lst]:
                for (who2, verb2, to2, t2) in [(w2, v2, p2, t2) for w2, lst2 in move_targets.items()
                                               for (v2, p2, t2) in lst2]:
                    if who2 <= who:
                        continue
                    if math.dist(to, to2) < 1.6:
                        out.append((i, "%s (%s) and %s (%s) both walk to (%.1f, %.1f): they would overlap"
                                    % (who, verb, who2, verb2, to[0], to[1])))

            for e in b.get("fx") or []:
                if not isinstance(e, dict):
                    out.append((i, "every fx entry must be an object"))
                    continue
                if e.get("kind") not in ("sparkle", "flash", "impact", "dust", "sfx"):
                    out.append((i, "unknown fx kind %r (known: sparkle, flash, impact, dust, sfx)" % e.get("kind")))
                at_("fx %s" % e.get("kind"), e.get("at", 0.0))
                if e.get("who") is not None and e["who"] not in place:
                    out.append((i, "fx on %r, who is not in this beat" % e["who"]))
                if e.get("who") is None and e.get("kind") not in ("flash", "sfx"):
                    if not isinstance(e.get("pos"), (list, tuple)) or len(e["pos"]) < 3:
                        out.append((i, "fx %r needs who or pos [x, y, z]" % e.get("kind")))
                if e.get("kind") == "sfx" and not e.get("name"):
                    out.append((i, "sfx fx needs a name"))
            for e in b.get("sfx") or []:
                if not isinstance(e, (list, tuple)) or len(e) < 2:
                    out.append((i, "sfx entry must be [name, time, gain]"))
                    continue
                at_("sfx %r" % e[0], e[1])
            for sh in b.get("shots") or []:
                if not isinstance(sh, dict):
                    out.append((i, "every shot must be an object"))
                    continue
                on = sh.get("on")
                names = on if isinstance(on, list) else ([on] if on else [])
                for n in names:
                    if isinstance(n, str) and n.startswith("prop:"):
                        if n[5:].lower() not in prop_names:
                            out.append((i, "shot on unknown prop %r" % n))
                    elif isinstance(n, str) and n not in place:
                        out.append((i, "shot on %r, who is not in this beat" % n))
                for key in ("at", "kick", "punch", "pose_at"):
                    if key in sh:
                        at_("shot %s" % key, sh[key])
            for c in b.get("contacts") or []:
                if not isinstance(c, (list, tuple)) or len(c) < 2:
                    out.append((i, "contact must be [actor_a, actor_b, start, end]"))
                    continue
                for n in c[:2]:
                    if n not in place:
                        out.append((i, "contact names %r, who is not in this beat" % (n,)))
                c0 = at_("contact %s+%s start" % tuple(c[:2]), c[2]) if len(c) > 2 else None
                if len(c) > 3 and c[3] != "end":
                    c1 = at_("contact %s+%s end" % tuple(c[:2]), c[3])
                    if c0 is not None and c1 is not None and c1 < c0:
                        out.append((i, "contact %s+%s ends before it starts" % tuple(c[:2])))
            for sg in b.get("signs") or []:
                if not isinstance(sg, dict) or not sg.get("text"):
                    out.append((i, "sign needs text"))
                    continue
                if "show" in sg:
                    at_("sign %r show" % sg["text"], sg["show"])
                if "hide" in sg:
                    at_("sign %r hide" % sg["text"], sg["hide"])
            if b.get("bus") is not None:
                at_("bus", b["bus"])
            for tk in b.get("turkeys") or []:
                if not isinstance(tk, dict) or not tk.get("id"):
                    out.append((i, "turkey needs id"))
                    continue
                if isinstance(tk.get("at"), str):
                    if tk["at"] not in place:
                        out.append((i, "turkey %r is attached to unknown actor %r" % (tk["id"], tk["at"])))
                elif tk.get("at") is not None and (not isinstance(tk["at"], (list, tuple)) or len(tk["at"]) < 2):
                    out.append((i, "turkey %r at must be an actor name or [x, y, yaw]" % tk["id"]))
                for key in ("show", "hide"):
                    if key in tk:
                        at_("turkey %r %s" % (tk["id"], key), tk[key])
                for w in tk.get("walk") or []:
                    if not isinstance(w, (list, tuple)) or len(w) < 3:
                        out.append((i, "turkey %r walk key needs [time, x, y]" % tk["id"]))
                        continue
                    at_("turkey %r walk" % tk["id"], w[0])
                for p in tk.get("pecks") or []:
                    at_("turkey %r peck" % tk["id"], p)
                for key, k in (("z_keys", "z_keys"), ("scale_keys", "scale_keys")):
                    for w in tk.get(key) or []:
                        if not isinstance(w, (list, tuple)) or len(w) < 2:
                            out.append((i, "turkey %r %s key needs [time, value]" % (tk["id"], k)))
                            continue
                        at_("turkey %r %s" % (tk["id"], k), w[0])
            for fd in b.get("followers") or []:
                if fd.get("leader") not in place:
                    out.append((i, "followers leader %r is not in this beat" % fd.get("leader")))
                if "leave" in fd:
                    at_("followers leave", fd["leave"])
            for fr in b.get("frames") or []:
                if not isinstance(fr.get("pos"), (list, tuple)) or not isinstance(fr.get("size"), (list, tuple)):
                    out.append((i, "framing box needs pos and size"))
        return out

    def action_time(self, i, d):
        """Segment-local seconds for an action in beat i (used by the action-effect check)."""
        b = self.p["beats"][i]
        T0 = frames_of(b["_t0"], b["_t1"])[0] / FPS
        return _at(b, d.get("at", 0.0), T0)

    def segments(self):
        return [("b%02d" % i, b["_t0"], b["_t1"], _set_name(b, i), None) for i, b in enumerate(self.p["beats"])]


def frames_of(t0, t1):
    return int(round(t0 * FPS)), int(round(t1 * FPS))


def _at(b, v, T0):
    """'wN[+-x]' or seconds-from-beat-start -> segment-local seconds. Never guesses a fallback time."""
    bi = b.get("_i", "?")
    end = b["_t1"] - T0 + 0.06
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError("beat %s: %r is not a timing (use 'wN', 'wN+0.3', or seconds)" % (bi, v))
    if isinstance(v, (int, float)):
        t = float(v)
        if not math.isfinite(t):
            raise ValueError("beat %s: time %r is not finite" % (bi, v))
    else:
        s = str(v).strip()
        m = _TIMING_RE.match(s)
        if not m:
            raise ValueError("beat %s: %r is not a timing (use 'wN', 'wN+0.3', or seconds)" % (bi, v))
        i = int(m.group(1))
        if i >= len(b["_wt"]):
            raise ValueError(
                "beat %s: %r points at word %d, but the beat has %d words (w0..w%d)"
                % (bi, v, i, len(b["_wt"]), len(b["_wt"]) - 1))
        off = float(m.group(2).replace(" ", "")) if m.group(2) else 0.0
        t = b["_wt"][i] - T0 + off
    if t < -0.06:
        raise ValueError("beat %s: time %r is before the start of the beat" % (bi, v))
    if t > end:
        raise ValueError(
            "beat %s: time %r is %.2fs past the end of the beat (%.2fs long)"
            % (bi, v, t - end + 0.06, end - 0.06))
    return max(0.0, t)


# ------------------------------------------------------------------ story helpers (segment-local times)

def fall_now(S, a, t, face="love", direction=1):
    t0 = t - 5 * F
    if face:
        a.face(t0 - F, face)
    W.release(a, t0 - F)
    FL.trip_fall(a, t0, direction=direction, scene=S)


def drop_from(a, s, e, h):
    @a.layer
    def fn(actor, t):
        if t <= s:
            return {"root.z": h}
        if t >= e:
            return {}
        u = (t - s) / (e - s)
        return {"root.z": h * (1 - u * u)}


def slide(a, s, dist, dur=0.45):
    @a.layer
    def fn(actor, t):
        if t <= s:
            return {}
        u = min(1.0, (t - s) / dur)
        d = dist * (1 - (1 - u) ** 3)
        yaw = math.radians(actor.value("root.yaw", t))
        return {"root.x": -math.sin(yaw) * d, "root.y": math.cos(yaw) * d}


def backwards(a, s, e, dist):
    yaw = math.radians(a.value("root.yaw", s))
    x0, y0 = a.value("root.x", s), a.value("root.y", s)
    a.hold(s, ["root.x", "root.y"])
    a.ch["root.x"].key(e, x0 + math.sin(yaw) * dist, "linear")
    a.ch["root.y"].key(e, y0 - math.cos(yaw) * dist, "linear")

    @a.layer
    def fn(actor, t):
        if t < s or t > e:
            return {}
        k = math.sin(2 * math.pi * (t - s) / (10 * F))
        return {"lleg.swing": 26 * k, "rleg.swing": -26 * k, "larm.swing": -22 * k, "rarm.swing": 22 * k,
                "root.z": 0.05 * abs(k), "torso.pitch": -6}


def reach_down(a, t):
    W.release(a, t - F)
    A.pose(a, t, {"torso.pitch": 42, "head.nod": 18, "rarm.swing": 75, "larm.swing": 20, "rarm.raise": 6}, dur=2 * F)


def straighten(a, t, face=None):
    A.pose(a, t, {"torso.pitch": 0, "head.nod": 0, "rarm.swing": 0, "larm.swing": 0, "rarm.raise": 0}, dur=2 * F,
           face=face)


def bus_pass(S, t_mid, y=-9.5, speed=42.0, direction=1):
    span = 140.0
    ta, tb = t_mid - span / 2 / speed, t_mid + span / 2 / speed
    yaw = 0.0 if direction > 0 else 180.0
    S.props.append(dict(kind="bus", pos=(-direction * span / 2, y, 0.06), yaw=yaw,
                        path=[(ta, -direction * span / 2, y, yaw), (tb, direction * span / 2, y, yaw)]))
    S.effect(t_mid - 3.0, "sfx", name="bus_pass", gain=0.45)


# ------------------------------------------------------------------ creature props (turkey)

def _turkey_keys(start, legs, pecks, dur, speed=5.5, z0=0.0):
    """Waddle keys: start (t, x, y, yaw); legs [(t, x, y)] walk to each point from t; pecks [t]. Body bobs and
    rocks while walking, a peck pitches the whole bird forward. Keys every 1/12 s."""
    t0, x, y, yaw = start
    plan = []                         # (t_start, t_end, x0, y0, x1, y1)
    cx, cy, ct = x, y, t0
    for (t, x1, y1) in legs:
        ts = max(t, ct)
        d = math.hypot(x1 - cx, y1 - cy)
        plan.append((ts, ts + d / speed, cx, cy, x1, y1))
        cx, cy, ct = x1, y1, ts + d / speed
    keys = []
    n = int(dur * 12) + 1
    yw = yaw
    for i in range(n):
        t = i / 12.0
        px, py, z, rock, moving = x, y, 0.0, 0.0, False
        for (a, b_, x0, y0, x1, y1) in plan:
            if t >= b_:
                px, py = x1, y1
            elif t >= a:
                u = (t - a) / max(1e-6, b_ - a)
                px, py = x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
                yw = math.degrees(math.atan2(-(x1 - x0), (y1 - y0)))
                z = 0.18 * abs(math.sin((t - a) * 14))
                rock = 8 * math.sin((t - a) * 14)
                moving = True
                break
        pitch = 0.0
        for pk in pecks:
            if 0 <= t - pk < 0.35:
                pitch = -28 * math.sin(math.pi * (t - pk) / 0.35)
        if not moving and pitch == 0.0:
            z = 0.03 * math.sin(t * 5)
        keys.append((t, px, py, yw + rock, z + z0, pitch))
        x, y = px, py
    return keys


def add_turkeys(S, b, at, actors):
    """beat["turkeys"]: [{"id": "t1", "at": [x, y, yaw] or actor name, "show": "w3" (default 0), "hide": "w9",
    "walk": [["w4", x, y], ...], "pecks": ["w12"], "scale": 1.0}] -> animated turkey props.
    Verbs: {"who": "dad", "do": "turkey", "id": "t1", "at": "w5"} hides the person and pops the turkey in at their
    spot; {"who": "jax", "do": "unturkey", "id": "t1", "at": ...} pops the person back and removes the turkey."""
    out = {}
    for tk in b.get("turkeys", []):
        show = at(tk["show"]) if "show" in tk else 0.0
        if isinstance(tk.get("at"), str) and tk["at"] in actors:
            a = actors[tk["at"]]
            x, y, yaw = a.value("root.x", show), a.value("root.y", show), a.value("root.yaw", show)
        else:
            x, y, yaw = (tk.get("at") or [0, 0, 0])[:3]
        vis = [[0.0, show <= 0.0]]
        if show > 0:
            vis.append([show, True])
        if "hide" in tk:
            vis.append([at(tk["hide"]), False])
        legs = [(at(w[0]), w[1], w[2]) for w in tk.get("walk", [])]
        keys = _turkey_keys((0.0, x, y, yaw), legs, [at(p) for p in tk.get("pecks", [])], S.duration,
                            speed=tk.get("speed", 5.5), z0=tk.get("z", 0.0))
        if tk.get("trail") in actors:                # glued to an actor's path (e.g. the person who poofed)
            src = actors[tk["trail"]]
            keys = [(t, src.value("root.x", t), src.value("root.y", t), src.value("root.yaw", t), z, pt)
                    for (t, _x, _y, _yw, z, pt) in keys]
        # cooties creatures: "z_keys" [["w3", -9], ["w5", 0]] (rise out of the sand / dive), "hover": 0.3 (buzzing
        # bob for fliers), "scale_keys" [["w9", 1], ["w11", 0.2]] (shrink / grow, x the base scale)
        zk = [(at(w), v) for w, v in tk.get("z_keys", [])]
        sk = [(at(w), v) for w, v in tk.get("scale_keys", [])]
        hov = tk.get("hover", 0.0)
        if zk or sk or hov:
            def _lerp(ks, t, dflt):
                if not ks:
                    return dflt
                if t <= ks[0][0]:
                    return ks[0][1]
                for (ta, va), (tb, vb) in zip(ks, ks[1:]):
                    if ta <= t <= tb:
                        u = (t - ta) / max(1e-6, tb - ta)
                        u = u * u * (3 - 2 * u)
                        return va + (vb - va) * u
                return ks[-1][1]
            base = tk.get("scale", 1.0)
            keys = [(t, x_, y_, yw, (_lerp(zk, t, z) if zk else z) + hov * math.sin(t * 2 * math.pi * 1.4), pt,
                     base * _lerp(sk, t, 1.0))
                    for (t, x_, y_, yw, z, pt) in keys]
        S.props.append(dict(kind="turkey", pos=(x, y, 0.0), yaw=yaw, scale=tk.get("scale", 1.0), path=keys,
                            vis=vis, style=tk.get("style", "turkey")))
        out[tk["id"]] = (x, y)
    return out


# ------------------------------------------------------------------ follower crowds

def add_followers(S, b, at, actors, cast, seed):
    """beat["followers"]: [{"leader": "jax", "n": 30, "cols": 5, "gap": 2.0, "row": 2.2, "back": 3.0,
    "leave": "w12", "gait": "walk", "avatars": [...]}] -> extras in a block BEHIND the leader that walk where he
    walks (same start/end, each a beat later), stand idle when he stands, and with "leave" turn around one by one
    and walk away. Formation is built against the leader's heading over the beat."""
    import random
    for k, fd in enumerate(b.get("followers", [])):
        L = actors[fd["leader"]]
        dur = S.duration
        x0, y0 = L.value("root.x", 0.0), L.value("root.y", 0.0)
        x1, y1 = L.value("root.x", dur), L.value("root.y", dur)
        moving = math.hypot(x1 - x0, y1 - y0) > 1.0
        hd = math.radians(L.value("root.yaw", 0.0)) if not moving else math.atan2(-(x1 - x0), (y1 - y0))
        fx, fy = -math.sin(hd), math.cos(hd)           # leader forward
        rx, ry = fy, -fx                               # leader right
        n, cols = fd.get("n", 20), fd.get("cols", 5)
        gap, row, back = fd.get("gap", 2.0), fd.get("row", 2.3), fd.get("back", 3.2)
        rng = random.Random(seed * 31 + k)
        pool = fd.get("avatars") or [a for a in crowd.EXTRAS if a not in set(cast.values())]
        leave = at(fd["leave"]) if "leave" in fd else None
        for i in range(n):
            r, c = i // cols, i % cols
            off_r = (c - (cols - 1) / 2) * gap + rng.uniform(-0.35, 0.35)
            off_b = back + r * row + rng.uniform(-0.3, 0.3)
            sx = x0 - fx * off_b + rx * off_r
            sy = y0 - fy * off_b + ry * off_r
            yaw = math.degrees(math.atan2(-fx, fy))
            a = S.actor(crowd._name(S), avatar=rng.choice(pool), x=sx, y=sy, yaw=yaw)
            a.extra = True
            a.face(0.0, rng.choice(("happy", "neutral", "joy", "smug")))
            if "appear" in fd:                          # pops in on a cue (one by one, front rows first)
                ta = at(fd["appear"]) + i * fd.get("appear_step", 0.03)
                a.visible = [(0.0, False), (ta, True)]
                if i % 6 == 0:
                    S.effect(ta, "sparkle", pos=(sx, sy, 5.0), n=1)
            if fd.get("loop"):                          # copy the leader's action (brushing teeth, waving...)
                A.loop(a, at(fd.get("loop_at", 0.0)) + rng.uniform(0, 0.2), leave if leave else dur, kind=fd["loop"])
            if moving:
                ex = x1 - fx * off_b + rx * off_r
                ey = y1 - fy * off_b + ry * off_r
                W.walk(a, 0.12 + 0.05 * r + rng.uniform(0, 0.12), ex, ey, scene=S, gait=fd.get("gait", "walk"),
                       stop_at_end=not fd.get("through", False))
            elif not fd.get("loop"):
                SI.hold(a, 0.0, leave if leave else dur, kind="alive")
            if leave is not None:                       # one by one: turn around and walk away
                tl = leave + (n - 1 - i) * fd.get("leave_step", 0.06) + rng.uniform(0, 0.1)
                ax, ay = a.value("root.x", tl), a.value("root.y", tl)
                W.walk(a, tl, ax - fx * 40 + rx * rng.uniform(-6, 6), ay - fy * 40 + ry * rng.uniform(-6, 6),
                       scene=S, stop_at_end=False)


# ------------------------------------------------------------------ sinking (heavy = sinks into the floor)

def _sink_layer(a):
    """Additive root.z layer driven by a.sink_keys [(t, depth, dur)] (depth in studs below the floor)."""
    if getattr(a, "_sink_on", False):
        return
    a._sink_on = True

    @a.layer
    def fn(actor, t):
        d = actor.sink_start
        for (t0, depth, dur) in sorted(actor.sink_keys):
            if t >= t0 + dur:
                d = depth
            elif t > t0:
                u = (t - t0) / dur
                e = 1 - (1 - u) ** 3 + 0.12 * math.sin(math.pi * u) * (1 if depth > d else -1)   # small overshoot
                d = d + (depth - d) * min(1.1, e)
                break
            else:
                break
        return {"root.z": -d} if d else {}


# ------------------------------------------------------------------ cooties: bug stages + flying (2026-11-19)
# a.bug_keys [(t, stage, dur)] -> baked "bug" (0..3): 0-1 green spots climb the body (arm, torso, legs, head),
# 2 = antennae pop out, 3 = wings (flapping). Rendered by blender_render (_bug_kit).

CHEAT = 1.8      # hug / high five / draw: face a point this far toward the camera side (+y) of the partner, so
                 # both faces read on camera (stage "cheating out") instead of pure profiles


def _contact(S, a, b, t0, t1):
    """Intended body contact between a and b from t0 to t1 (hug, carry, high five): the collision check skips it."""
    if not hasattr(S, "contacts"):
        S.contacts = []
    S.contacts.append(((a.name, b.name), t0, t1))


def bug_to(a, t, stage, dur=0.6):
    if not hasattr(a, "bug_keys"):
        a.bug_keys = [(0.0, getattr(a, "bug_start", 0.0), 0.0)]
    a.bug_keys.append((t, max(0.0, min(3.0, stage)), dur))


def _fly_layer(a):
    """Additive root.z layer from a.fly_keys [(t, height, dur)]: eased take-off/landing, a buzz bob in the air."""
    if getattr(a, "_fly_on", False):
        return
    a._fly_on = True

    @a.layer
    def fn(actor, t):
        h = 0.0
        for (t0, hh, dur) in sorted(actor.fly_keys):
            if t >= t0 + dur:
                h = hh
            elif t > t0:
                u = (t - t0) / dur
                h = h + (hh - h) * (1 - (1 - u) ** 3)
                break
            else:
                break
        if h <= 0.01:
            return {}
        return {"root.z": h + 0.25 * math.sin(t * 2 * math.pi * 1.6) * min(1.0, h / 1.5)}


def fly_to(a, t, h, dur=0.5):
    if not hasattr(a, "fly_keys"):
        a.fly_keys = [(0.0, getattr(a, "fly_start", 0.0), 0.0)]
    a.fly_keys.append((t, h, dur))
    _fly_layer(a)


GIRTH_AT = 2.6     # sunk this deep (studs) = full belly (girth 1.0)
BELLY = True       # plan.json "belly": false -> sinking does not grow a belly (e.g. grounded = sinks, not heavy)


def girth_to(a, t, g, dur=0.35):
    if not hasattr(a, "girth_keys"):
        a.girth_keys = [(0.0, min(1.0, getattr(a, "sink_start", 0.0) / GIRTH_AT), 0.0)]
    a.girth_keys.append((t, max(0.0, min(1.0, g)), dur))


def sink_to(a, t, depth, dur=0.35):
    if not hasattr(a, "sink_keys"):
        a.sink_keys, a.sink_start = [], getattr(a, "sink_start", 0.0)
    a.sink_keys.append((t, depth, dur))
    _sink_layer(a)
    if BELLY:
        girth_to(a, t, depth / GIRTH_AT, dur)            # heavier = bigger belly (and back when lifted)


def hold_item(a, item, t0, t1):
    if not hasattr(a, "held"):
        a.held = []
    a.held.append([item, round(t0, 3), round(t1, 3)])


def _depth_at(a, t):
    d = getattr(a, "sink_start", 0.0)
    for (t0, depth, dur) in sorted(getattr(a, "sink_keys", [])):
        if t0 <= t:
            d = depth
    return d


# ------------------------------------------------------------------ build one beat

def build_beat(plan, i):
    global BELLY
    BELLY = plan.p.get("belly", True)
    b = plan.p["beats"][i]
    f0, f1 = frames_of(b["_t0"], b["_t1"])
    T0 = f0 / FPS
    S = anim.Scene("beat_%02d" % i, duration=(f1 - f0) / FPS, set_name=_set_name(b, i))
    if b.get("look"):
        S.look = b["look"]
    cast = plan.p["cast"]
    fx = b.get("fx") or []
    who = (set(b.get("place", {})) | {d["who"] for d in b.get("do", []) if "who" in d}
           | {e["who"] for e in fx if e.get("who")})
    actors = {}
    for k, name in enumerate(sorted(who)):
        x, y, yaw = (b.get("place", {}).get(name) or [-3.5 * (len(who) - 1) / 2 + 3.5 * k, 0.0, 0.0])[:3]
        actors[name] = S.actor(name, avatar=cast.get(name, name), x=x, y=y, yaw=yaw)
        pl = b.get("place", {}).get(name) or []
        if len(pl) > 3 and pl[3]:                      # 4th value: already sunk this deep (studs)
            actors[name].sink_start = pl[3]
            actors[name].sink_keys = []
            _sink_layer(actors[name])
            if BELLY:
                girth_to(actors[name], 0.0, pl[3] / GIRTH_AT, 0.0)
    for name, st in (b.get("bugs") or {}).items():      # "bugs": {"lily": 2} = starts the beat at that bug stage
        if name in actors:
            actors[name].bug_start = float(st)
            bug_to(actors[name], 0.0, float(st), 0.0)
    for name, h in (b.get("flying") or {}).items():     # "flying": {"fogg": 5} = starts the beat in the air
        if name in actors:
            actors[name].fly_start = float(h)
            fly_to(actors[name], 0.0, float(h), 0.0)
    at = lambda v: _at(b, v, T0)  # noqa: E731
    dur = S.duration
    busy, falls, walkers, reactions = set(), [], [], []
    for d in b.get("do", []):
        verb = d["do"]
        t = at(d.get("at", 0.0))
        if verb == "sfx":
            S.effect(t, "sfx", name=d["name"], gain=d.get("gain", 0.8), dur=d.get("dur"))
            continue
        a = actors[d["who"]]
        busy.add(d["who"])
        if verb in ("walk", "run", "scurry", "carry"):
            gait = "walk" if verb == "walk" else verb
            te = W.walk(a, t, d["to"][0], d["to"][1], scene=S, gait=gait, stop_at_end=d.get("stop", verb != "run"))
            walkers.append((t, a, te))
            if d.get("plow"):                        # sunk and moving: floor chunks and dust kick up along the path
                px, py = a.value("root.x", t), a.value("root.y", t)
                tt = t + 0.15
                while tt < dur - 0.1:
                    qx, qy = a.value("root.x", tt), a.value("root.y", tt)
                    if math.hypot(qx - px, qy - py) > 0.9:
                        S.effect(tt, "dust", pos=(qx, qy, 0.0), n=6, spread=1.6, size=0.5)
                        px, py = qx, qy
                    tt += 0.3
                S.effect(t + 0.1, "sfx", name="whoosh", gain=0.35)
        elif verb == "fall":
            fall_now(S, a, t, face=d.get("face", "love"), direction=d.get("direction", 1))
            S.effect(t, "sfx", name="thud", gain=d.get("gain", 0.8))
            falls.append((t, a))
        elif verb == "drop":
            h = d.get("height", 8.0)
            drop_from(a, max(0.0, t - d.get("time", 0.7)), t, h)
            fall_now(S, a, t, face=d.get("face", "love"))
            S.effect(t, "sfx", name="thud", gain=1.0)
            S.effect(t, "impact", pos=(a.value("root.x", t), a.value("root.y", t), 0.3))
            falls.append((t, a))
        elif verb == "fall_back":
            FL.fall_back(a, t, scene=S)
            S.effect(t + 0.2, "sfx", name="thud", gain=0.8)
            falls.append((t + 0.2, a))
        elif verb == "slide":
            slide(a, t, d.get("dist", 6.0), d.get("dur", 0.55))
            S.effect(t + 0.1, "sfx", name="whoosh", gain=0.5)
        elif verb == "backwards":
            backwards(a, t, t + d.get("dur", 1.4), d.get("dist", 5.0))
        elif verb == "get_up":
            FL.get_up(a, t, scene=S)
        elif verb == "help_up":
            tg = actors[d["target"]]
            reach_down(a, t)
            FL.get_up(tg, t + 0.6, scene=S)
            straighten(a, t + 0.8)
            S.effect(t + 0.7, "sfx", name="boing", gain=0.4)
        elif verb == "jump":
            J.jump(a, t, dx=d.get("dx", 0.0), dy=d.get("dy", 0.0), height=d.get("height"), scene=S)
        elif verb == "hop":
            J.hop(a, t, scene=S)
        elif verb == "pose":
            A.pose(a, t, d["pose"], face=d.get("face"))
            reactions.append((t, a))
        elif verb == "look":
            A.look(a, t, turn=d.get("turn", 0.0), nod=d.get("nod", 0.0))
        elif verb == "nod":
            A.nod(a, t)
        elif verb == "shock":
            A.shock(a, t)
            reactions.append((t, a))
        elif verb == "wave":
            A.wave(a, t, side=d.get("side", "r"), face=d.get("face", "happy"))
        elif verb == "point":
            A.point(a, t, at_xy=tuple(d.get("xy", (0.0, 8.0))), face=d.get("face"))
        elif verb == "face":
            a.face(t, d["face"])
        elif verb == "turn":
            W.turn(a, t, d.get("yaw", 0.0), scene=S)
        elif verb == "alive":
            SI.hold(a, t, at(d["until"]) if "until" in d else dur, kind="alive")
        elif verb == "turkey":                       # the person poofs into turkey `id` (its show time = t)
            a.show(t, False)
            S.effect(t, "sparkle", pos=(a.value("root.x", t), a.value("root.y", t), 2.5), n=4, area=1.2)
            S.effect(t, "dust", pos=(a.value("root.x", t), a.value("root.y", t), 0.0), n=9, spread=2.2)
            S.effect(t, "sfx", name="ui_pop", gain=0.6)
            S.effect(t, "sfx", name="sparkle", gain=0.4)
            reactions.append((t, a))
        elif verb == "unturkey":                     # the person pops back (turkey `id` hides at t)
            a.visible = [(0.0, False), (t, True)]
            S.effect(t, "sparkle", pos=(a.value("root.x", t), a.value("root.y", t), 2.5), n=5, area=1.5)
            S.effect(t, "sfx", name="sparkle", gain=0.6)
            reactions.append((t, a))
        elif verb == "sink":                         # {"to": depth studs (0 = standing on the floor), "dur"}
            sink_to(a, t, d.get("to", _depth_at(a, t) + d.get("by", 0.3)), d.get("dur", 0.35))
            if d.get("slam"):                        # "slam": true = a hard drop: thud, dust ring, floor impact
                px, py = a.value("root.x", t), a.value("root.y", t)
                S.effect(t + 0.05, "sfx", name="thud", gain=0.9)
                S.effect(t + 0.05, "dust", pos=(px, py, 0.0), n=9, spread=2.0)
                S.effect(t + 0.05, "impact", pos=(px, py, 0.05), style="ground", radius=2.0)
                reactions.append((t, a))
            else:
                S.effect(t, "sfx", name="hit_soft_light", gain=0.4)
        elif verb == "pop":                          # pop out of the floor like a cork: fast rise + hop + dust
            sink_to(a, t, 0.0, d.get("dur", 0.22))
            J.hop(a, t + d.get("dur", 0.22), scene=S)
            px, py = a.value("root.x", t), a.value("root.y", t)
            S.effect(t, "dust", pos=(px, py, 0.0), n=8, spread=1.8)
            S.effect(t, "sfx", name="boing", gain=0.6)
            S.effect(t + 0.1, "sparkle", pos=(px, py, 4.5), n=2, area=1.0)
            reactions.append((t, a))
        elif verb == "hold":                         # {"item": any propinfo.HAND item, "until", "arm": "down"}
            t_end = at(d["until"]) if "until" in d else dur
            item = d.get("item", "phone")
            hold_item(a, item, t, t_end)
            if item not in ("phone", "camera") and d.get("arm") != "down":   # classic Roblox tool hold
                A.pose(a, t, {"rarm.swing": 88, "rarm.raise": -4}, face=d.get("face"))
                if t_end < dur - 0.2:
                    A.pose(a, t_end, {"rarm.swing": 0, "rarm.raise": 0})
        elif verb == "selfie":                       # arm up, flash, click, sinks a notch
            A.pose(a, t - 0.25, {"rarm.swing": 150, "rarm.raise": -12, "head.nod": -12, "larm.swing": 0},
                   face=d.get("face", "smug"))
            hold_item(a, "phone", max(0.0, t - 0.45), t + 0.9)
            S.effect(t, "flash", color="#ffffff", half=1.5, peak=d.get("flash", 0.45), frames=5)
            S.effect(t, "sfx", name="ui_toggle", gain=0.6)
            if d.get("sink", 0.3):
                sink_to(a, t + 0.05, _depth_at(a, t) + d.get("sink", 0.3), 0.3)
                S.effect(t + 0.1, "sfx", name="hit_soft_light", gain=0.3)
            reactions.append((t, a))
        elif verb == "photo":                        # camera to the eye, flash; the target rises a notch
            A.pose(a, t - 0.3, {"rarm.swing": 95, "larm.swing": 95, "rarm.raise": 18, "larm.raise": 18,
                                "head.nod": 5}, face=d.get("face", "happy"))
            hold_item(a, d.get("item", "camera"), max(0.0, t - 0.5), t + 1.0)
            S.effect(t, "flash", color="#ffffff", half=2.0, peak=d.get("flash", 0.6), frames=6)
            S.effect(t, "sfx", name="ui_toggle", gain=0.7)
            if d.get("target") in actors:
                tg = actors[d["target"]]
                sink_to(tg, t + 0.08, max(0.0, _depth_at(tg, t) - d.get("lift", 0.4)), 0.35)
                S.effect(t + 0.1, "sparkle", pos=(tg.value("root.x", t), tg.value("root.y", t), 4.5), n=1)
                S.effect(t + 0.1, "sfx", name="rise", gain=0.4)
            reactions.append((t, a))
        elif verb == "loop":                         # repeated arm motion: scrub / stir / sharpen
            A.loop(a, t, at(d["until"]) if "until" in d else dur, kind=d.get("kind", "scrub"))
        elif verb == "sit":                          # {"on": "chair2" | "bench1" | "bed" | "swing1" | "floor", "h"}
            on = d.get("on", "floor")
            if on == "floor":
                st_ = dict(h=0.0)
            else:
                # Props are built after the actions, so a seat built into this beat's own prop ("desk") is
                # not in S.props yet; pass the beat's prop list too.
                seat_props = list(S.props) + [p for p in b.get("props", []) if p.get("prop")]
                st_ = propinfo.seat(S.set, on, seat_props)
            st_["box"] = False
            done = SI.sit(a, t, seat=st_, scene=S, face=d.get("face"))
            if on.startswith("swing"):
                done = U.hold_ropes(a, done)
            SI.sit_idle(a, done, at(d["until"]) if "until" in d else dur)
            reactions.append((t, a))
        elif verb == "stand":
            SI.stand_up(a, t, face=d.get("face"))
        elif verb in ("lie", "sleep"):              # {"x", "y", "z" (bed top 2.5), "yaw"} or {"on": "bed"}
            if d.get("on") == "bed":
                lx, ly, lz, lyaw = -8.6, -3.6, 2.6, 0.0
            else:
                lx, ly = d.get("x", a.value("root.x", t)), d.get("y", a.value("root.y", t))
                lz, lyaw = d.get("z", 0.0), d.get("yaw", 0.0)
            done = U.lie(a, t, lx, ly, lz, lyaw, face="sleep" if verb == "sleep" else d.get("face"))
            if verb == "sleep":
                U.sleep_layer(a, done, dur)
        elif verb == "eat":                          # pair with "hold" of a cookie / pizza_slice
            if d.get("item"):
                hold_item(a, d["item"], t, at(d["until"]) if "until" in d else dur)
            U.eat(a, t, at(d["until"]) if "until" in d else dur)
            reactions.append((t, a))
        elif verb == "rock_race":                    # {"to": [x, y], "dur": 2.0}: sits in a rocking chair that
            x0, y0 = a.value("root.x", t), a.value("root.y", t)  # rocks itself along to [x, y] (the maze, 2026-11-20)
            x1, y1 = d["to"]
            yaw = math.degrees(math.atan2(-(x1 - x0), (y1 - y0)))
            ride = d.get("dur", 2.0)
            done = SI.sit(a, t, seat=dict(x=x0, y=y0, yaw=yaw, h=1.6, box=False), scene=S, face=d.get("face"))
            cx, cy = a.value("root.x", done), a.value("root.y", done)
            a.move(done, ride, {"root.x": cx + (x1 - x0), "root.y": cy + (y1 - y0)}, ease="linear")
            n = max(2, int(ride / 0.2))
            for k in range(n):                       # rock back and forth while rolling
                a.move(done + k * ride / n, ride / n, {"torso.pitch": 10 if k % 2 else -8, "head.nod": 6 if k % 2 else -4},
                       ease="out")
            fy = math.radians(yaw)
            ox, oy = math.sin(fy) * 0.0, -math.cos(fy) * 0.0
            keys = [(0.0, x0, y0, yaw, 0.0, 0.0), (done, x0, y0, yaw, 0.0, 0.0)]
            for k in range(n + 1):
                tk = done + k * ride / n
                u = k / n
                keys.append((tk, x0 + (x1 - x0) * u + ox, y0 + (y1 - y0) * u + oy, yaw, 0.0, (9 if k % 2 else -9)))
            S.props.append(dict(kind="lib", prop="rocking_chair", name="rocking chair", said=True, pos=(x0, y0, 0.0),
                                yaw=yaw, scale=1.0, size=propinfo.size("rocking_chair"), path=keys))
            walkers.append((t, a, dur))
        elif verb == "ride":                         # {"to": [x, y], "until": "w9"}: pedal a bike there
            U.ride(S, a, t, at(d["until"]) if "until" in d else dur, d["to"][0], d["to"][1])
            walkers.append((t, a, at(d["until"]) if "until" in d else dur))
        elif verb == "give":                         # {"to": "mia", "item": "cookie"}
            U.give(a, actors[d["to"]], t, d.get("item", "cookie"),
                   hold_to=at(d["until"]) if "until" in d else dur)
            busy.add(d["to"])
            reactions.append((t, a))
        elif verb == "bug":                          # {"to": 1 spots | 2 antennae | 3 wings, "dur"}
            st_ = float(d.get("to", 1))
            bug_to(a, t, st_, d.get("dur", 0.9 if st_ <= 1 else 0.3))
            px, py = a.value("root.x", t), a.value("root.y", t)
            if st_ <= 1:
                S.effect(t, "sfx", name=d.get("sfx", "hit_soft_light"), gain=0.5)
            else:
                S.effect(t, "sfx", name="boing" if st_ < 3 else "whoosh", gain=0.6)
                S.effect(t, "sparkle", pos=(px, py, 5.2 if st_ < 3 else 3.5), n=2, area=0.8)
            reactions.append((t, a))
        elif verb == "cure":                         # drawn cootie shot: spots/antennae/wings gone, lands
            bug_to(a, t, 0.0, 0.15)
            if getattr(a, "fly_keys", None):
                fly_to(a, t, 0.0, 0.45)
            px, py = a.value("root.x", t), a.value("root.y", t)
            S.effect(t, "sparkle", pos=(px, py, 3.0), n=6, area=1.6)
            S.effect(t, "sfx", name="sparkle", gain=0.7)
            reactions.append((t, a))
        elif verb == "hug":                          # {"to": "mom", "until"}: both turn in and wrap their arms
            tg = actors[d["to"]]
            busy.add(d["to"])
            t_end = at(d["until"]) if "until" in d else min(dur, t + 1.6)
            hug = {"arms.swing": (88, 88), "arms.raise": (-30, -30), "arms.twist": (0, 0), "head.tilt": 8}
            _contact(S, a, tg, t - 0.4, t_end + 0.4)
            for p_, q_ in ((a, tg), (tg, a)):
                W.face(p_, t - 0.2, q_.value("root.x", t), q_.value("root.y", t) + CHEAT, scene=S)
                A.pose(p_, t, hug, face=d.get("face", "happy"))
                if t_end < dur - 0.2:
                    A.pose(p_, t_end, "neutral")
            S.effect(t + 0.1, "sfx", name="hit_soft_light", gain=0.35)
            reactions.append((t, a))
        elif verb == "high_five":                    # {"to": "red"}: hands meet overhead with a slap
            tg = actors[d["to"]]
            busy.add(d["to"])
            _contact(S, a, tg, t - 0.4, t + 0.6)
            for p_, q_, arm in ((a, tg, "rarm"), (tg, a, "larm")):
                W.face(p_, t - 0.25, q_.value("root.x", t), q_.value("root.y", t) + CHEAT, scene=S)
                A.pose(p_, t - 0.2, {arm + ".swing": 150, arm + ".raise": -18}, face=d.get("face", "happy"))
                A.pose(p_, t + 0.45, "neutral")
            mx = (a.value("root.x", t) + tg.value("root.x", t)) / 2
            my = (a.value("root.y", t) + tg.value("root.y", t)) / 2
            S.effect(t, "sfx", name="punch_light", gain=0.8)
            S.effect(t, "sparkle", pos=(mx, my, 6.0), n=2, area=0.6)
            reactions.append((t, a))
        elif verb == "draw":                         # {"on": "lily" (optional), "until"}: marker circles
            t_end = at(d["until"]) if "until" in d else min(dur, t + 1.2)
            hold_item(a, d.get("item", "marker"), t, t_end)
            if d.get("on") in actors:
                tg = actors[d["on"]]
                W.face(a, t - 0.2, tg.value("root.x", t), tg.value("root.y", t) + CHEAT, scene=S)
                _contact(S, a, tg, t - 0.2, t_end + 0.3)
                busy.add(d["on"])
            A.loop(a, t, t_end, kind="draw")
            if t_end < dur - 0.2:
                A.pose(a, t_end, "neutral")
            S.effect(t + 0.1, "sfx", name="ui_pop", gain=0.3)
        elif verb in ("think", "cry", "laugh", "dance", "clap"):
            # Generic acting verbs: each produces a clearly visible body/face change, so the action check can prove it.
            if verb == "think":
                A.pose(a, t, "think", face=d.get("face", "neutral"))
            elif verb == "cry":
                a.face(t, d.get("face", "sad"))
                A.pose(a, t, "hands_on_face", face="sad")
            elif verb == "laugh":
                a.face(t, d.get("face", "happy"))
                for k in range(3):
                    A.nod(a, t + k * 0.22)
            elif verb == "dance":
                a.face(t, d.get("face", "happy"))
                for k, po in enumerate(("hips", "flex_r", "flex_l", "both_arms_up")):
                    A.pose(a, t + k * 0.42, po, face="happy")
            else:                                    # clap: three visible palm strikes
                a.face(t, d.get("face", "happy"))
                for k in range(3):
                    tt = t + k * 0.28
                    a.move(tt, 0.07, {"larm.swing": 84, "larm.twist": 46, "rarm.swing": 84, "rarm.twist": 46},
                           ease="out")
                    a.move(tt + 0.09, 0.07, {"larm.swing": 64, "larm.twist": 8, "rarm.swing": 64, "rarm.twist": 8},
                           ease="in")
            reactions.append((t, a))
        elif verb in ("slap", "punch", "hit"):
            tg = actors[d["to"]]
            busy.add(d["to"])
            if verb == "slap":
                A.slap(a, t, side=d.get("side", "r"), victim_xy=(tg.value("root.x", t), tg.value("root.y", t)),
                       scene=S)
            else:                                    # punch/hit: a fast straight-arm jab, impact at t + 0.12
                arm = "rarm" if d.get("side", "r") == "r" else "larm"
                W.face(a, t - 0.15, tg.value("root.x", t), tg.value("root.y", t), scene=S)
                a.move(t, 0.07, {arm + ".swing": 92, arm + ".twist": 0, arm + ".raise": 0}, ease="out")
                a.move(t + 0.07, 0.08, {arm + ".swing": 150, arm + ".twist": 0, "torso.twist": -16,
                                        "torso.pitch": 6}, ease="in")
                a.move(t + 0.25, 0.25, {arm + ".swing": 80, "torso.twist": 0, "torso.pitch": 0}, ease="smooth")
            _contact(S, a, tg, t - 0.05, t + 0.5)
            A.shock(tg, t + 0.12)
            S.effect(t + 0.12, "impact", pos=(tg.value("root.x", t), tg.value("root.y", t), 3.2), radius=1.2, n=5)
            S.effect(t + 0.12, "sfx", name="punch_light", gain=0.8)
            reactions.append((t, a))
            reactions.append((t + 0.12, tg))
        elif verb == "scoop":                        # {"who": "dad", "target": "lily"}: lifts them into his arms            tg = actors[d["target"]]
            busy.add(d["target"])
            A.lift(a, t, "hold_forward")
            _contact(S, a, tg, t - 0.2, dur)
            yaw = math.radians(a.value("root.yaw", t))
            fx, fy = -math.sin(yaw), math.cos(yaw)
            U.lie(tg, t + 0.1, a.value("root.x", t) + fx * 1.5, a.value("root.y", t) + fy * 1.5, 3.0,
                  a.value("root.yaw", t) + 90.0, face=d.get("face"))
            S.effect(t, "sfx", name="whoosh", gain=0.4)
            reactions.append((t, a))
        elif verb == "fly":                          # {"h": 5 (studs), "dur"}: hover with a buzz bob
            fly_to(a, t, d.get("h", 5.0), d.get("dur", 0.6))
            S.effect(t, "sfx", name="whoosh", gain=0.5)
        elif verb == "land":
            fly_to(a, t, 0.0, d.get("dur", 0.45))
        elif verb == "hide":
            a.show(t, False)
        elif verb == "vanish":                       # gone forever: poof of sparkles and the person disappears
            a.show(t, False)
            S.effect(t, "sparkle", pos=(a.value("root.x", t), a.value("root.y", t), 2.5), n=6, area=1.6)
            S.effect(t, "sfx", name="ui_pop", gain=0.5)
        elif verb == "show":
            a.visible = [(0.0, False), (t, True)]
        else:
            raise ValueError("unknown verb %r in beat %d" % (verb, i))
    for d in b.get("do", []):
        if d.get("do") == "turkey":                  # turkeys born from a person appear when the person vanishes
            for tk in b.get("turkeys", []):
                if tk["id"] == d.get("id"):
                    tk.setdefault("show", d.get("at", 0.0))
                    tk.setdefault("at", d["who"])
        if d.get("do") == "unturkey":
            for tk in b.get("turkeys", []):
                if tk["id"] == d.get("id"):
                    tk.setdefault("hide", d.get("at", 0.0))
    for name, a in actors.items():
        if name not in busy:
            SI.hold(a, 0.0, dur, kind="alive")
        else:
            U.alive_layer(a, 0.0, dur)               # busy characters never freeze between actions
    # held reaction poses relax back to rest after ~1.6 s unless something else moves the arms first
    UPPER = ("pose", "point", "wave", "shock", "selfie", "photo", "hold", "eat", "give", "sit", "lie", "sleep",
             "ride", "loop", "fall", "drop", "fall_back")
    evs = [(at(d.get("at", 0.0)), d) for d in b.get("do", []) if d.get("do") in UPPER and "who" in d]
    for t_, d in evs:
        if d["do"] != "pose" or d.get("keep"):
            continue
        nxt = min([u for u, e in evs if e["who"] == d["who"] and u > t_ + 0.01] + [dur])
        tr = t_ + d.get("hold", 1.6)
        if tr < nxt - 0.3 and tr < dur - 0.4:
            A.pose(actors[d["who"]], tr, "neutral")
    add_turkeys(S, b, at, actors)
    add_followers(S, b, at, actors, cast, i)
    for (na, nb, c0, c1) in b.get("contacts", []):  # intended touching: [["kai", "red", "w8", "w12"]] (holding hands)
        _contact(S, actors[na], actors[nb], at(c0), at(c1) if c1 != "end" else dur)
    for fr in b.get("frames", []):                   # invisible framing box for "prop:<name>" shots (aerials):
        S.props.append(dict(kind="frame", name=fr["name"], pos=tuple(fr["pos"]), size=tuple(fr["size"]), yaw=0))
    for sg in b.get("signs", []):                    # floating sign: {"text": "3 DAYS", "over": "lily" | "pos": [x,y,z],
        show = at(sg.get("show", 0.0))               #   "show": "w0", "hide": "w5", "color": "#facc15", "size": 1.0}
        if sg.get("over") in actors:
            o = actors[sg["over"]]
            pos = (o.value("root.x", show), o.value("root.y", show), sg.get("z", 6.4))
        else:
            pos = tuple((list(sg.get("pos", [0, 0, 6])) + [6.0])[:3])
        vis = [[0.0, show <= 0.0]] + ([[show, True]] if show > 0 else [])
        if "hide" in sg:
            vis.append([at(sg["hide"]), False])
        S.props.append(dict(kind="sign", text=sg["text"], pos=pos, vis=vis, show=show, color=sg.get("color", "#facc15"),
                            size=sg.get("size", 1.0), name="sign"))
        S.effect(show, "sfx", name=sg.get("sfx", "ding"), gain=0.5)
    for pr in b.get("props", []):
        if pr.get("prop"):                           # prop library: {"prop": "cookie_jar", "on": "dining_table", "x"}
            if pr.get("on"):
                px, py, pz = propinfo.place_on(setinfo.resolve(S.set) or S.set, pr["on"], pr.get("x"), pr.get("y"))
            else:
                px, py, pz = (list(pr["pos"]) + [0.0])[:3]
            nm = pr.get("name", pr["prop"])
            said = any(w and re.search(r"\b%s" % re.escape(w), b["text"].lower()) for w in nm.lower().split())
            lp = dict(kind="lib", prop=pr["prop"], name=nm, said=said, pos=(px, py, pz),
                      yaw=pr.get("yaw", 0), scale=pr.get("scale", 1.0),
                      size=tuple(v * pr.get("scale", 1.0) for v in propinfo.size(pr["prop"])))
            if pr.get("path"):          # moving prop: [[t, x, y, yaw(, z, pitch, scale)], ...], t = seconds or "wN"
                lp["path"] = [tuple([at(k[0]) if isinstance(k[0], str) else at(k[0])] + [float(v) for v in k[1:]])
                              for k in pr["path"]]
                for k_ in range(len(lp["path"])):    # pad z with the prop's own height so 4-value keys keep it
                    if len(lp["path"][k_]) == 4:
                        lp["path"][k_] = lp["path"][k_] + (pz,)
            if pr.get("show") is not None or pr.get("hide") is not None:      # {"show": "w3", "hide": "w9"}
                sh = at(pr["show"]) if pr.get("show") is not None else 0.0
                lp["vis"] = [[0.0, sh <= 0.0]] + ([[sh, True]] if sh > 0 else [])
                if pr.get("hide") is not None:
                    lp["vis"].append([at(pr["hide"]), False])
            S.props.append(lp)
            continue
        # simple boxes: {"pos": [x, y, z_bottom], "size": [...], "color"}
        nm = pr.get("name")
        said = bool(nm) and any(re.search(r"\b%s" % re.escape(w), b["text"].lower()) for w in nm.lower().split())
        S.props.append(dict(kind="box", pos=tuple(pr["pos"]), size=tuple(pr["size"]), color=pr.get("color", "#a3a2a5"),
                            yaw=pr.get("yaw", 0), name=nm, said=said))
    # extras
    info = setinfo.get(S.set)
    life = b.get("life", [4, 2] if info.get("lanes") else [0, 0])
    if life[0] or life[1]:
        xs = [a.value("root.x", 0) for a in actors.values()] or [0]
        ys = [a.value("root.y", 0) for a in actors.values()] or [0]
        ko = (min(xs) - 8, min(ys) - 4, max(xs) + 8, max(ys) + 4)
        avoid = tuple(set(cast.values()))           # extras never look like a story character
        if life[0]:
            crowd.walkers(S, 0.0, dur, n=life[0], seed=11 + i, keep_out=ko, avoid=avoid)
        if life[1]:
            crowd.groups(S, 0.0, dur, n=life[1], seed=61 + i, avoid=avoid)
    if b.get("bus") is not None:
        bus_pass(S, at(b["bus"]), direction=b.get("bus_dir", 1))
    for name, tt, g in b.get("sfx", []):
        S.effect(at(tt), "sfx", name=name, gain=g)
    for e in fx:                                    # generic visual effects: sparkle/flash/impact/dust
        kind = e.get("kind")
        t = at(e.get("at", 0.0))
        kw = {k: v for k, v in e.items() if k not in ("kind", "at", "who", "dz")}
        if e.get("who") in actors:
            o = actors[e["who"]]
            kw["pos"] = (o.value("root.x", t), o.value("root.y", t), 3.0 + float(e.get("dz", 0.0)))
        elif "pos" in kw:
            kw["pos"] = tuple(kw["pos"])
        S.effect(t, kind, **kw)
    # shots
    group = list(actors.values())
    speaker = next((actors[d["who"]] for d in b.get("do", [])
                    if d.get("do") == "face" and d.get("face") == "talk" and d.get("who") in actors), None)
    # A line that names something the set itself builds (the office desk, the kitchen stove) needs a shot wide
    # enough to show it; a face close-up would make the line's picture disappear.
    builtin = setinfo.built_in_props(_set_name(b, i))
    names_builtin = any(re.search(r"\b" + re.escape(k) + r"\b", b.get("text", "").lower()) for k in builtin)
    # A staged prop the line names needs the same wide treatment as a built-in desk/stove. `said` is set
    # later, so match the prop's own name against the line here.
    names_builtin = names_builtin or any(
        re.search(r"\b" + re.escape((p.get("name") or p.get("prop") or "").lower()) + r"\b",
                  b.get("text", "").lower())
        for p in b.get("props", []) if p.get("name") or p.get("prop"))
    if b.get("shots"):
        for sh in b["shots"]:
            on = sh.get("on")
            if isinstance(on, dict):                 # frame a spot (e.g. a turkey): invisible stand-in actor there
                px = S.actor("_spot%d" % len(S.actors), avatar="red", x=on["x"], y=on["y"], yaw=on.get("yaw", 0))
                px.visible = [(0.0, False)]
                px.extra = False
                SI.hold(px, 0.0, dur, kind="dead")
                subj = px
                # a spot is usually a small creature: frame it wide from chest height (never inside it)
                sh = dict(sh, size="medium" if sh.get("size") in ("close", None) else sh["size"],
                          height="chest" if sh.get("height") == "ground" else sh.get("height", "chest"))
            else:
                def _res(n):                          # "prop:<name>" frames a prop (pos + size) like an actor
                    if isinstance(n, str) and n.startswith("prop:"):
                        pn = n[5:].lower()
                        for pr in S.props:
                            if pn in ((pr.get("name") or "").lower(), (pr.get("prop") or "").lower()):
                                return dict(pos=pr["pos"], size=pr["size"], yaw=pr.get("yaw", 0))
                        raise ValueError("beat %d: shot on unknown prop %r" % (i, n))
                    return actors[n]
                subj = [_res(n) for n in on] if isinstance(on, list) else (_res(on) if on else group)
            t = at(sh.get("at", 0.0))
            t = 0.0 if t < 0.06 else t
            subj_list = subj if isinstance(subj, list) else [subj]
            others = [x for x in actors.values() if x not in subj_list]
            # A shot that omits "follow" still follows a subject who walks/runs/rides in this beat, so the
            # camera target does not stay behind and turn a face shot into a back/edge shot.
            follow_default = (not isinstance(subj, list) and any(a is subj for _t, a, _e in walkers))
            c = None
            base_az = sh.get("az", 0)
            for daz in (0, 45, -45, 90, -90, 135, -135):      # auto-rotate until no cast member blocks the lens
                c = C.shot(S, t, subj, size=sh.get("size", "medium"), height=sh.get("height", "chest"),
                           az=base_az + daz, move=sh.get("move", "push"), amount=sh.get("amount", 0.25),
                           follow=sh.get("follow", follow_default),
                           pose_t=at(sh["pose_at"]) if "pose_at" in sh else None,
                           world_az=sh.get("world_az", False), aim=sh.get("aim"), track=sh.get("track", "auto"))
                if not others or not _blocked(S, t, others):
                    break
                S.cuts.pop()
                c = None
            if c is None:
                c = C.shot(S, t, subj, size=sh.get("size", "medium"), height=sh.get("height", "chest"),
                           az=base_az, move=sh.get("move", "push"), amount=sh.get("amount", 0.25),
                           follow=sh.get("follow", follow_default), world_az=sh.get("world_az", False),
                           aim=sh.get("aim"), track=sh.get("track", "auto"))
            if "kick" in sh:
                C.kick(c, at(sh["kick"]))
            if "punch" in sh:
                C.punch(c, at(sh["punch"]), sh.get("punch_amount", 0.13))
    else:
        _auto_shots(S, i, group, falls, walkers, reactions, dur, speaker=speaker, focus_prop=names_builtin)
    return S


def _blocked(S, t, others, samples=(0.05, 0.5)):
    """True when another character stands between the camera and the shot's target (start or 0.5 s in)."""
    for dt in samples:
        try:
            cam = S.camera_at(t + dt).sample(t + dt)
        except Exception:
            return False
        c, tg = cam["pos"], cam.get("target")
        if tg is None:
            continue
        d = [tg[k] - c[k] for k in range(3)]
        L2 = sum(v * v for v in d) or 1e-9
        for o in others:
            if not o.visible_at(t + dt):
                continue
            p = (o.value("root.x", t + dt), o.value("root.y", t + dt), 2.6 - getattr(o, "sink_start", 0.0))
            u = sum((p[k] - c[k]) * d[k] for k in range(3)) / L2
            if not 0.05 < u < 0.9:
                continue
            q = [c[k] + d[k] * u for k in range(3)]
            if sum((p[k] - q[k]) ** 2 for k in range(3)) ** 0.5 < 1.5:
                return True
    return False


def _shot_blocked(S, cam, subjects, t0, t1):
    """True when `shot_check` finds BLOCK/INSIDE anywhere in [t0, t1] for any subject of the candidate shot.

    This uses the same test the validator uses, so the camera chooser cannot believe a shot is clear while
    `check` reports it blocked (the old approximation only looked at the cut and at a 2.6-stud point)."""
    cast = [a for a in S.actors if not getattr(a, "extra", False)]
    for subj in subjects:
        others = [a for a in cast if a is not subj]
        for t in shot_check._sample_times(t0, t1):
            if not subj.visible_at(t):
                continue
            for m in shot_check._shot_problems(S, t, cam, subj, others):
                # BACK and EDGE matter as much as a blocked body: a profile reads as the back of a Roblox
                # head, and a head at the frame edge is not a usable shot.
                if m.startswith(("BLOCK", "INSIDE", "BACK", "EDGE", "TINY")):
                    return True
    return False


def _auto_shots(S, i, group, falls, walkers, reactions, dur, speaker=None, focus_prop=False):
    """Coverage with a cut every <= 2.2 s. Hook beat (i == 0): punchy push + follow from frame 1."""
    cuts = [0.0]
    for t, a in falls:                       # a low kick shot 0.35 s before every impact
        cuts.append(max(0.0, t - 0.35))
    for t, a in reactions:
        cuts.append(max(0.0, t - 0.05))
    for t, a, e in walkers:                  # never carry a group shot across a turn into a walk
        cuts.append(max(0.0, t))
        cuts.append(max(0.0, e))
    important = {round(t, 2) for t, a, e in walkers} | {round(e, 2) for t, a, e in walkers}
    cuts = sorted(set(round(c, 2) for c in cuts if c < dur - 0.4))
    filled = []
    for k, c in enumerate(cuts):
        nxt = cuts[k + 1] if k + 1 < len(cuts) else dur
        filled.append(c)
        while nxt - filled[-1] > 2.2:
            filled.append(filled[-1] + min(2.0, (nxt - filled[-1]) / 2))
    out = []
    for c in filled:
        if not out or c - out[-1] > 0.45:
            out.append(c)
        elif c in important:
            out[-1] = c                     # a walk must start on its own shot, never mid-turn in a group
    for k, c in enumerate(out):
        shot_end = out[k + 1] if k + 1 < len(out) else dur
        fall = next(((t, a) for t, a in falls if c <= t < c + 1.0), None)
        walker, walker_end = None, None
        for t, a, e in walkers:
            if t - 0.05 <= c < max(e, t + 0.4):
                walker, walker_end = a, e
                break
        if fall:
            sh = C.shot(S, c, fall[1], size="wide", height="ground", az=50 if k % 2 else -50, move="hold",
                        pose_t=fall[0] + 0.3)
            C.kick(sh, fall[0])
            continue
        size, height, az = AUTO[(i * 3 + k) % len(AUTO)]
        # Actors who are still off-stage (a walk-in starts outside the set) must not widen or unbalance the
        # shot: frame the people actually on stage until the walker arrives.
        try:
            sx0, sy0, sx1, sy1 = setinfo.get(S.set)["stage"]
        except Exception:
            sx0 = sy0 = -1e9
            sx1 = sy1 = 1e9
        here = [a for a in group
                if sx0 - 1.5 <= a.value("root.x", c) <= sx1 + 1.5
                and sy0 - 1.5 <= a.value("root.y", c) <= sy1 + 1.5] or list(group)
        hook = i == 0 and k == 0
        world = False
        if focus_prop:
            # The line names a prop the set builds: a wide three-quarter shot keeps the prop beside the
            # people. Close-ups hide a desk that sits a few studs behind the actor.
            size = "wide"
            subj = here if len(here) > 1 else (here[0] if here else None)
            height, az = "chest", (35 if k % 2 == 0 else -35)
        elif walker:
            subj = walker
            if size in ("close", "xclose"):
                size = "medium"            # a close shot cannot hold a body that is walking out of it
            # Stay relative to the body and let track() orbit with the turn: the camera is in front on the
            # first frame and stays in front through the walk.
            height, az = "chest", (20 if k % 2 == 0 else -20)
        elif len(here) > 1 and size != "close":
            # Only group people who are facing the same way. Mixing a walker (facing the path) with a listener
            # (facing the lens) guarantees one back-of-head in every group angle.
            base = speaker if speaker in here else here[0]
            y0 = base.value("root.yaw", c)
            aligned = [a for a in here
                       if abs((a.value("root.yaw", c) - y0 + 180.0) % 360.0 - 180.0) <= 60.0]
            if len(aligned) > 1:
                subj = aligned
            else:
                subj = aligned[0]
            height, az = "chest", (25 if k % 2 == 0 else -25)
        elif speaker is not None:
            subj = speaker                 # a face shot belongs to the person who is talking, not the first name
            height, az = "chest", (20 if k % 2 == 0 else -20)
        else:
            subj = here[0] if here else None
        if isinstance(subj, list) and len(subj) > 1 and height == "high":
            height = "chest"               # a high two-shot looks down on scalps instead of faces
        if subj is None:
            continue

        def pick(subj, size, height, az, amt, track, world):
            """Try sizes and angles until shot_check finds no BACK/EDGE/BLOCK/TINY anywhere in the shot."""
            subj_list = subj if isinstance(subj, (list, tuple)) else [subj]
            group = len(subj_list) > 1
            move = "hold" if group else "push"      # a push tightens a group until an outside head is cut off
            max_daz = 45 if len(subj_list) == 2 else (30 if len(subj_list) == 3 else 15)
            first_size = "medium" if hook and not group else size
            for size_try in (first_size, "medium", "wide"):
                for daz in (0, 20, -20, 40, -40, 60, -60, 80, -80):
                    if abs(daz) > (80 if not group else max_daz):
                        continue
                    cand = C.shot(S, c, subj, size=size_try, height=height, az=az + daz,
                                  move=move, amount=0.0 if group else amt, follow=bool(walker), track=track,
                                  world_az=world)
                    if not _shot_blocked(S, cand, subj_list, c, shot_end):
                        return cand
                    S.cuts.pop()
            return None

        subj_list = subj if isinstance(subj, (list, tuple)) else [subj]
        track = False if len(subj_list) > 1 else "auto"   # tracking a group would swing one face out of frame
        sh = pick(subj, size, height, az, 0.45 if hook else 0.25, track, world)
        if sh is None and len(subj_list) > 1:
            # No clean two-shot: show the person the line is about, alone. The others still get their cuts.
            single = speaker if speaker in subj_list else subj_list[0]
            sh = pick(single, "medium" if hook else "medium", "chest",
                      20 if k % 2 == 0 else -20, 0.45 if hook else 0.25, "auto", False)
        if sh is None:                       # every angle is blocked: keep the requested one and let `check` say so
            sh = C.shot(S, c, subj, size="medium" if hook else size, height=height, az=az,
                        move="hold" if len(subj_list) > 1 else "push", amount=0.0 if len(subj_list) > 1 else 0.25,
                        follow=bool(walker), track=track, world_az=world)
        r = next((t for t, a in reactions if c <= t < c + 1.0), None)
        if r is not None:
            C.punch(sh, r, 0.13)


# ------------------------------------------------------------------ module interface for story_render / run.py

def load(clip):
    plan = Plan(clip)
    segs = plan.segments()

    def build(index=None):
        i = int(os.environ.get("SEG", "0")) if index is None else index
        return build_beat(plan, i)

    return FPS, segs, frames_of, build
