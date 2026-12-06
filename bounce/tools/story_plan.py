"""Turn a story (characters + scenes, or explicit lines) into a validated plan.json.

    python bounce/tools/story_plan.py --story story.json --lines lines.json --out bounce/clips/my_clip

This is the universal front end: it reads the words, finds the place, the people, the actions, the props and the
visual effects in a data file (core/story_lexicon.json), then writes plan.json + script.txt + story.py. It never
silently substitutes a default place, action or prop: anything it cannot stage is an error with the line and the
reason. Renderers only accept plans that pass `make_video.py check`.
"""
import argparse
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
ROOT = os.path.dirname(B)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera"), HERE]
import plan_story  # noqa: E402
import propinfo  # noqa: E402
import setinfo  # noqa: E402

LEXICON = json.load(open(os.path.join(B, "core", "story_lexicon.json"), encoding="utf8"))
AVATARS = os.path.join(ROOT, "assets", "avatars_classic")


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def _words(text):
    return [w for w in str(text).split() if w.strip()]


def _find(text, phrases):
    """Earliest whole-word/phrase match -> (word_index, matched_phrase), or None."""
    low = str(text).lower()
    best = None
    for phrase in sorted(phrases, key=len, reverse=True):
        m = re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])", low)
        if m:
            idx = len(low[:m.start()].split())
            cand = (idx, phrase)
            if best is None or cand[0] < best[0]:
                best = cand
    return best


def _name_match(text, name):
    key = _norm(name)
    return re.search(r"(?:^| )" + re.escape(key) + r"(?: |$)", _norm(text))


def _mention_pos(text, name):
    return _norm(text).find(_norm(name))


def _avatar(name):
    return os.path.exists(os.path.join(AVATARS, str(name), "avatar.json"))


def _safe_id(name, used):
    base = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "character"
    out, k = base, 2
    while out in used:
        out = "%s_%d" % (base, k)
        k += 1
    used.add(out)
    return out


def _night(text, set_name):
    if any(re.search(r"\b%s\b" % re.escape(w), str(text).lower()) for w in LEXICON["night_words"]):
        if setinfo.exists(set_name + "_night"):
            return set_name + "_night"
    return set_name


def pick_set(text, previous=None):
    """-> set name for the earliest place named in the text (longest phrase wins on a tie), else the previous one."""
    best = None
    for entry in LEXICON["places"]:
        hit = _find(text, entry["phrases"])
        if not hit:
            continue
        cand = (hit[0], -len(hit[1]), entry["set"])
        if best is None or cand < best:
            best = cand
    if best:
        return _night(text, best[2])
    low = " " + _norm(text) + " "
    if " outside " in low and " school " in low:
        return _night(text, "school_front")     # "stands outside ... the school" is the school gate, not a park
    # Data-driven fallback: the set's explicit aliases and its name only. Descriptive `use` text is not a
    # keyword list ("look" or "desk" in a sentence would otherwise pick a maze or map room).
    candidates = []
    for name in setinfo.SETS:
        info = setinfo.get(name)
        for k in list(info.get("aliases", [])) + [name.replace("_", " ")]:
            k = _norm(k)
            if not k:
                continue
            m = re.search(r"(?:^| )" + re.escape(k) + r"(?: |$)", low)
            if m:
                candidates.append((m.start(), -len(k), name))
    if candidates:
        candidates.sort()
        return _night(text, candidates[0][2])
    return previous


_AGE_RANK = {"kid": 0, "teen": 1, "adult": 2, "elder": 3}
_AGE_CUES = ("kid", "teen", "adult", "elder")


def _detect_traits(text):
    """Read gender and age cues from a character name/description (whole words only)."""
    low = " " + _norm(text) + " "
    found = {}
    for key in ("female", "male", "kid", "teen", "adult", "elder"):
        for word in LEXICON["trait_words"].get(key, []):
            if re.search(r"(?:^| )" + re.escape(_norm(word)) + r"(?: |$)", low):
                found.setdefault("gender" if key in ("female", "male") else "age", key)
                break
    return found


def _avatar_traits(avatar):
    """Known gender/age for an avatar, or neutral/adult when the table has no entry."""
    return dict(LEXICON["avatar_traits"].get(avatar) or {"gender": "neutral", "age": "adult"})


def _trait_score(avatar, want):
    """Lower is better: a contradictory gender costs more than the whole age scale."""
    t = _avatar_traits(avatar)
    score = 0
    if want.get("gender") and t["gender"] not in (want["gender"], "neutral"):
        score += 20
    if want.get("age"):
        score += abs(_AGE_RANK[t["age"]] - _AGE_RANK[want["age"]]) * 3
    return score


def _pick_avatar(used, want):
    """Best unused everyday avatar for the described gender/age (data-driven, never a silent random pick)."""
    pools = LEXICON["casting_pools"]
    names = pools.get(want.get("age") or "default") or pools["default"]
    pool = [a for a in names if _avatar(a) and a not in used]
    if not pool:
        return None
    order = {a: k for k, a in enumerate(names)}
    return min(pool, key=lambda a: (_trait_score(a, want), order.get(a, 99), a))


def choose_cast(story, lines, explicit=None):
    """Character -> (plan id, avatar, traits). Uses a supplied map, then role words, then the name, then a
    description/age-matched unused avatar, then the palette. An avatar is never reused for two characters."""
    explicit = {_norm(k): v for k, v in (explicit or {}).items()}
    chars = list(story.get("characters") or [])
    known = {_norm(c.get("name")) for c in chars if c.get("name")}
    for line in lines:
        sp = line.get("speaker")
        if sp and _norm(sp) not in known:
            known.add(_norm(sp))
            chars.append({"name": sp, "description": ""})
    used_ids, used_avatars, out, by_name, info = set(), set(), {}, {}, {}
    stop = {"the", "a", "an", "and", "of", "with", "his", "her", "their", "who", "that", "this", "very",
            "brave", "kind", "young", "old", "little", "big"}
    for k, ch in enumerate(chars):
        name = str(ch.get("name") or "Character %d" % (k + 1)).strip()
        desc = _norm(ch.get("description", ""))
        key = _norm(name)
        pid = _safe_id(name, used_ids)
        want = _detect_traits(name + " " + desc)
        av = explicit.get(key)
        if av and not _avatar(av):
            raise SystemExit("cast: %r is not a known avatar in assets/avatars_classic" % av)
        role_words = []
        if not av:
            joined = _norm(name + " " + desc)
            for role in LEXICON["roles"]:
                if not any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", joined)
                           for w in role["words"]):
                    continue
                if not _avatar(role["avatar"]) or role["avatar"] in used_avatars:
                    continue
                role_traits = _avatar_traits(role["avatar"])
                if want.get("gender") and role_traits["gender"] not in (want["gender"], "neutral"):
                    continue                       # "a girl doctor" must not silently become a man
                av = role["avatar"]
                role_words = list(role["words"])
                break
        if not av:
            wanted = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
            if _avatar(wanted) and wanted not in used_avatars:
                match = _avatar_traits(wanted)
                if not want.get("gender") or match["gender"] in (want["gender"], "neutral"):
                    av = wanted
        if not av:
            av = _pick_avatar(used_avatars, want)
        if not av:
            raise SystemExit("cast: no unused avatar left for %r; add one to assets/avatars_classic or pass --cast"
                             % name)
        used_avatars.add(av)
        out[pid] = av
        traits = _avatar_traits(av)
        info[pid] = {"name": name, "avatar": av, "gender": traits["gender"], "age": traits["age"],
                     "role": str(ch.get("role") or "")}
        aliases = [key]
        aliases += [w for w in desc.split() if len(w) >= 3 and w not in stop]
        aliases += [_norm(w) for w in role_words]
        for alias in aliases:
            if alias:
                by_name.setdefault(alias, pid)
    return out, by_name, chars, info


def _stage_places(set_name, names):
    """Spread a cast over the stage without touching: a single line when there is room, otherwise two rows.

    Blocky avatars are four studs wide with their arms down, so two people closer than ~4.2 studs read as one
    merged body on screen (the body-overlap check catches it). Narrow sets (bedroom, kitchen) get a back row
    instead of squeezing everybody shoulder to shoulder."""
    x0, y0, x1, y1 = setinfo.get(set_name)["stage"]
    n = len(names)
    if n == 1:
        return {names[0]: [0.0, 1.0, 0.0]}
    room = x1 - x0 - 4.0                 # keep a body's half-width clear of each wall
    # Four or more people read better as two rows: a five-person single line is 21 studs wide and the camera
    # has to pull so far back that every face becomes tiny. Three still fit comfortably on one line.
    rows = 2 if n >= 4 else 1
    per_row = int(math.ceil(n / float(rows)))
    while per_row > 1 and room / (per_row - 1) < _BODY_CLEAR + 0.4:
        rows += 1
        per_row = int(math.ceil(n / float(rows)))
    spacing = 5.2 if per_row == 1 else min(5.2, max(_BODY_CLEAR + 0.4, room / (per_row - 1)))
    out = {}
    for r in range(rows):
        row = names[r * per_row:(r + 1) * per_row]
        if not row:
            continue
        y = 1.0 if rows == 1 else (1.0 - 4.6 * r)
        y = min(max(y, y0 + 0.8), y1 - 0.8)
        width = spacing * (len(row) - 1)
        # Stagger every other row so a back row never sits exactly behind a front row (that is a blocked shot).
        start = -width / 2 + (spacing * 0.5 if r % 2 else 0.0)
        for k, name in enumerate(row):
            x = start + spacing * k
            x = min(max(x, x0 + 2.0), x1 - 2.0)
            out[name] = [round(x, 2), round(y, 2), 0.0]
    # A slot clamped against a wall can land on top of another slot: nudge it with the same clearance rule.
    settled = {}
    for name in names:
        p = out[name]
        if _near(p[0], p[1], settled, name):
            p = _safe_target(set_name, p[0], p[1], settled, name)
            out[name] = [round(float(p[0]), 2), round(float(p[1]), 2), 0.0]
        settled[name] = out[name]
    return {name: out[name] for name in names}


def _stage_people(set_name, people, staged):
    """Keep every character where they stood in the previous beat of this set; only newcomers get a new mark."""
    slots = _stage_places(set_name, people)
    places = {}
    for pid in people:
        if pid in staged:
            places[pid] = list(staged[pid][:3])
    x0, y0, x1, y1 = setinfo.get(set_name)["stage"]
    for pid in people:
        if pid in places:
            continue
        slot = slots[pid]
        if len(places) >= 3 and len(people) >= 4:
            # A newcomer joins a group that is already on stage: put them in the back row near the middle
            # instead of extending the line sideways. Five people in one line become dots on camera.
            xs = [p[0] for p in places.values()]
            cx = (min(xs) + max(xs)) / 2.0
            back_y = max(y0 + 2.0, -3.6)
            for tx in (cx + 2.6, cx - 2.6, cx, cx + 5.2, cx - 5.2):
                tx = min(max(tx, x0 + 2.0), x1 - 2.0)
                if not _near(tx, back_y, places, pid):
                    slot = [tx, back_y]
                    break
        if _near(slot[0], slot[1], places, pid):
            slot = _safe_target(set_name, slot[0], slot[1], places, pid)
        places[pid] = [round(float(slot[0]), 2), round(float(slot[1]), 2), 0.0]
    # Two people can inherit the same saved mark from different earlier beats (a character was absent
    # when the other took that spot). Separate them now that they share a beat.
    settled = {}
    for pid in people:
        p = places[pid]
        others = {q: (settled.get(q) or places[q]) for q in people if q != pid}
        if _near(p[0], p[1], others, pid):
            p = _safe_target(set_name, p[0], p[1], others, pid)
            places[pid] = [round(float(p[0]), 2), round(float(p[1]), 2), 0.0]
        settled[pid] = places[pid]
    return places


_BODY_CLEAR = 4.2          # blocky avatars are ~4 studs wide with arms down; closer reads as one merged body
_PROP_MOTION = {"fly", "fall", "drop", "slide", "jump", "hop", "bounce", "spin", "roll"}
# A line can talk about a part of a prop it named a moment ago ("the wings", "the tear"). Keep that prop in
# hand so the picture still shows what the line is about.
_PROP_PARTS = {"wing": "glider", "wings": "glider", "tail": "glider", "tear": "glider",
               "screen": "phone", "page": "homework", "pages": "homework", "cover": "homework"}


def _prop_owner(text, prop_idx, subject, people, cast_info):
    """Who does the prop belong to? \"your paper glider\" is the listener's, \"her glider\" is hers."""
    words = _words(text)
    for w in reversed(words[max(0, prop_idx - 4):prop_idx]):
        if w in ("my", "our"):
            return subject
        if w in ("your", "yours"):
            others = [p for p in people if p != subject]
            return others[0] if others else subject
        if w in ("her", "his", "their"):
            want = {"her": "female", "his": "male"}.get(w)
            cand = [p for p in people if p != subject and
                    (w == "their" or cast_info.get(p, {}).get("gender") == want)]
            if not cand:
                cand = [p for p in people if w == "their" or cast_info.get(p, {}).get("gender") == want]
            return cand[0] if cand else subject
    return subject


def _near(x, y, places, skip):
    for name, p in places.items():
        if name != skip and len(p) >= 2 and ((x - p[0]) ** 2 + (y - p[1]) ** 2) ** 0.5 < _BODY_CLEAR:
            return True
    return False


def _segment_clear(start, end, places, skip):
    """True when the straight walk start->end keeps _BODY_CLEAR of every other actor's mark."""
    if not start:
        return True
    ax, ay = start[0], start[1]
    bx, by = end[0], end[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    for name, p in places.items():
        if name == skip or len(p) < 2:
            continue
        if L2 <= 1e-9:
            d = ((p[0] - ax) ** 2 + (p[1] - ay) ** 2) ** 0.5
        else:
            u = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
            d = ((p[0] - (ax + dx * u)) ** 2 + (p[1] - (ay + dy * u)) ** 2) ** 0.5
        if d < _BODY_CLEAR:
            return False
    return True


def _safe_target(set_name, x, y, places, who, stage_pad=2.0, start=None):
    x0, y0, x1, y1 = setinfo.get(set_name)["stage"]
    c = _BODY_CLEAR + 0.4
    cands = [(x, y), (x + c, y), (x - c, y), (x, y - c), (x, y + c),
             (x + c * 0.75, y - c * 0.75), (x - c * 0.75, y - c * 0.75),
             (x + c * 0.75, y + c * 0.75), (x - c * 0.75, y + c * 0.75),
             (x + c * 1.4, y), (x - c * 1.4, y), (x, y - c * 1.4), (x, y + c * 1.4),
             (x + c, y - c * 1.2), (x - c, y - c * 1.2)]
    for cx, cy in cands:
        cx = min(max(cx, x0 + stage_pad), x1 - stage_pad)
        cy = min(max(cy, y0 + stage_pad), y1 - stage_pad)
        if abs(cx - x) < 0.3 and abs(cy - y) < 0.3:
            continue
        if start is not None and math.hypot(cx - start[0], cy - start[1]) < 1.2:
            continue                       # a clamped edge must not turn a walk into "stand still"
        if _near(cx, cy, places, who):
            continue
        if not _segment_clear(start, (cx, cy), places, who):
            continue
        return [round(cx, 2), round(cy, 2)]
    raise SystemExit("cannot find a walk target for %r in %r that does not overlap somebody" % (who, set_name))


def _unsupported(text):
    for entry in LEXICON["unsupported"]:
        hit = _find(text, entry["words"])
        if hit:
            raise SystemExit("unsupported action %r in %r: %s" % (hit[1], text, entry["reason"]))


def _find_prop(text):
    for entry in LEXICON["props"]:
        hit = _find(text, entry["words"])
        if hit:
            return hit, entry
    for entry in LEXICON["boxes"]:
        hit = _find(text, entry["words"])
        if hit:
            return hit, dict(entry, box=True)
    return None, None


def _other_for(who, text, by_name, cast, places):
    mentioned = [pid for key, pid in by_name.items() if pid != who and _name_match(text, key)]
    if mentioned:
        return mentioned[0]
    others = [p for p in cast if p != who]
    if others:
        return others[0]
    return None


_PLACE_CUE = re.compile(
    r"\b(?:in|at|inside|into|onto|to|toward|towards|from|outside|near|across|through|around|"
    r"enter|enters|entered|arrive|arrives|arrived|leave|leaves|left|exit|exits|visit|visits)\b")


def _set_for_line(text, scene_set, previous):
    """A line may name a different place than its scene only when it places somebody there ("walks into the
    kitchen"). A place word used as a thing ("the last color is Void") must not move the whole scene."""
    line_set = pick_set(text, None)
    if line_set and _PLACE_CUE.search(str(text).lower()):
        return line_set
    return scene_set or line_set or previous


def build_plan(story, lines, explicit_cast=None):
    cast, by_name, chars, cast_info = choose_cast(story, lines, explicit_cast)
    if not cast:
        raise SystemExit("the story has no characters")
    titles = [c.get("name") for c in chars]
    previous = None
    scene_set = {}
    beats = []
    staged, staged_set = {}, None
    facing = {}                          # who -> the yaw a walk left them at (degrees), reset with the stage
    last_hand = {}                       # set -> (hand prop, owner) for part-of-a-prop lines ("the wings")
    for scene_i, scene in enumerate(story.get("scenes") or []):
        scene_text = " ".join(str(scene.get(k, "")) for k in ("title", "visual", "environment"))
        scene_set[scene_i] = pick_set(scene_text, previous)
        if scene_set[scene_i]:
            previous = scene_set[scene_i]

    for line_i, line in enumerate(lines):
        text = str(line.get("text") or "").strip()
        if not text:
            continue
        words = _words(text)
        _unsupported(text)
        si = int(line.get("sceneIndex", line.get("scene_index", 0)))
        scene = (story.get("scenes") or [{}])[si] if si < len(story.get("scenes") or []) else {}
        scene_text = " ".join(str(scene.get(k, "")) for k in ("title", "visual", "environment"))
        set_name = _set_for_line(text, scene_set.get(si), previous) or pick_set(scene_text, previous)
        if not set_name:
            raise SystemExit("no place for %r: name a place in the scene or line, or add a recipe to "
                             "bounce/render/setlib/recipes" % text)
        if not setinfo.exists(set_name):
            raise SystemExit("unknown set %r for %r (known: %s)"
                             % (set_name, text, ", ".join(sorted(setinfo.SETS))))
        previous = set_name
        if set_name != staged_set:             # a new place is a new stage: start everyone fresh there
            staged, staged_set = {}, set_name
            facing = {}
        speaker = line.get("speaker")
        speaker_id = by_name.get(_norm(speaker)) if speaker else None
        mentioned = []
        for key, pid in by_name.items():
            pos = _mention_pos(text, key)
            if pos >= 0 and pid not in [p for _, p in mentioned]:
                mentioned.append((pos, pid))
        mentioned = [pid for _, pid in sorted(mentioned)]
        # In narration the person named first is usually the one doing the action; the speaker always is.
        subject = speaker_id or (mentioned[0] if mentioned else next(iter(cast)))
        prop_hit, prop_entry = _find_prop(text)
        actions = []
        prop_motion = []
        matched_verbs = set()
        for entry in LEXICON["actions"]:
            hit = _find(text, entry["words"])
            if not hit:
                continue
            if any(re.search(pat, text.lower()) for pat in entry.get("ignore_phrases", ())):
                continue                       # "drawing attention" is not drawing on paper
            verb = entry["verb"]
            if verb in matched_verbs:
                continue
            if (prop_hit and verb in _PROP_MOTION and 0 <= hit[0] - prop_hit[0] <= 3):
                # "the glider flies", "make the wings stronger": the prop moves, not the person. A verb far
                # from the prop ("I saw it fall out of your hands") is narration, not an action to stage now.
                prop_motion.append((verb, hit[0]))
                continue
            matched_verbs.add(verb)
            idx = hit[0]
            if verb in ("walk", "run"):
                idx = min(idx, max(0, len(words) - 3))
            elif verb in ("jump", "hop", "fall", "fly", "vanish", "show", "dance", "clap", "slap", "punch"):
                idx = min(idx, max(0, len(words) - 2))
            actions.append({"words": hit[1], "verb": verb, "idx": idx, "needs": entry.get("needs")})

        hook_verbs = {"run", "walk", "scurry", "carry", "ride", "fall", "drop", "fall_back", "slide", "jump",
                      "hop", "fly", "vanish", "slap", "punch", "hit", "dance", "clap"}
        if not beats:
            early = [a for a in actions if a["verb"] in hook_verbs]
            if early:
                min(early, key=lambda a: a["idx"])["idx"] = 0   # the premise's own big action starts the video

        # Every character the line names is visible; a dialogue also needs a listener.
        people = [subject]
        for pid in mentioned:
            if pid not in people:
                people.append(pid)
        if len(people) == 1 and len(cast) > 1 and speaker_id:
            people.append(next(p for p in cast if p != subject))
        places = _stage_people(set_name, people, staged)
        for pid in people:
            staged[pid] = [round(float(places[pid][0]), 2), round(float(places[pid][1]), 2), 0.0]
        x0, y0, x1, y1 = setinfo.get(set_name)["stage"]
        prop_owner = subject
        if prop_hit and prop_entry.get("hand"):
            prop_owner = _prop_owner(text, prop_hit[0], subject, people, cast_info)
        # A part of a prop named a beat ago ("the wings", "the tear") keeps that prop in the picture.
        part_word = next((w for w in _PROP_PARTS if re.search(r"\b%s\b" % w, text.lower())), None)
        part_hit = _find(text, [part_word]) if part_word and not prop_hit else None
        if part_hit and last_hand.get(set_name, ("", ""))[0] == _PROP_PARTS[part_word]:
            owner = last_hand[set_name][1]
            if owner in people:
                prop_owner = owner
                part_prop = _PROP_PARTS[part_word]
                prop_hit = (part_hit[0], part_prop)
                prop_entry = next((e for e in LEXICON["props"] if e.get("prop") == part_prop),
                                  {"prop": part_prop, "hand": True})

        do = []
        root_done = set()
        for act in actions:
            verb, idx = act["verb"], act["idx"]
            t = "w%d" % idx
            who = subject
            target = None
            if act.get("needs") == "other":
                target = _other_for(who, text, by_name, cast, places)
                if not target:
                    raise SystemExit("line %r needs two characters on screen, but the story has only one" % text)
                if target not in people:
                    people.append(target)
                    places = _stage_people(set_name, people, staged)
                    staged[target] = [round(float(places[target][0]), 2),
                                      round(float(places[target][1]), 2), 0.0]
            if verb in ("walk", "run"):
                if who in root_done:
                    continue
                root_done.add(who)
                mark = places[who]
                if re.search(r"\b(enter|enters|entered|arrive|arrives|arrived|join|joins|joined)\b", text.lower()):
                    # Enter from the nearest side with a clear path. A 100-stud hall's far edge is not an
                    # entrance, it is a marathon that leaves every prop and listener behind the camera.
                    reach = min(10.0, max(4.0, (x1 - x0) * 0.12))
                    entries = [[max(x0 + 3.0, min(x1 - 3.0, mark[0] - reach)), mark[1]],
                               [max(x0 + 3.0, min(x1 - 3.0, mark[0] + reach)), mark[1]]]
                    side = next((e for e in entries if _segment_clear(e, mark, places, who)),
                                entries[0 if mark[0] < 0 else 1])
                    places[who] = [round(side[0], 2), round(side[1], 2), 0.0]
                leaving = bool(re.search(
                    r"\b(leave|leaves|left|exit|exits|escape|escapes|flees|fled)\b", text.lower()))
                if leaving:
                    toe = [x0 - 3.0 if mark[0] >= 0 else x1 + 3.0, mark[1]]
                else:
                    # The opening move must clear the hook's 2.5-stud bar within the first second.
                    distance = 3.4 if not beats else 2.4
                    toe = _safe_target(set_name, mark[0], mark[1] - distance, places, who,
                                       start=places[who])
                start_pt = side if re.search(r"\b(enter|enters|entered|arrive|arrives|arrived|join|joins|joined)\b",
                                             text.lower()) else mark
                if math.hypot(toe[0] - start_pt[0], toe[1] - start_pt[1]) > 0.3:
                    facing[who] = math.degrees(math.atan2(-(toe[0] - start_pt[0]), toe[1] - start_pt[1]))
                do.append({"who": who, "do": verb, "to": toe, "at": t})
                if leaving:
                    staged.pop(who, None)
                else:
                    staged[who] = [round(float(toe[0]), 2), round(float(toe[1]), 2), 0.0]
                continue
            if verb == "slap":
                verb = "slap"
            d = {"who": who, "do": verb, "at": t}
            if verb in ("fall",):
                d["face"] = "shock"
            elif verb == "jump":
                d["dx"] = 0.0
                d["dy"] = 0.0
            elif verb == "point":
                tg = target or (next((p for p in places if p != who), who))
                d["xy"] = places[tg][:2] if tg in places else [0.0, 8.0]
            elif verb in ("hug", "high_five", "slap", "punch", "hit"):
                d["to"] = target
            elif verb == "give":
                if not (prop_hit and prop_entry.get("hand")):
                    continue
                d["to"] = target
                d["item"] = prop_entry["prop"]
            elif verb == "hold":
                if not (prop_hit and prop_entry.get("hand")):
                    continue
                d["item"] = prop_entry["prop"]
                if prop_owner in people:
                    d["who"] = prop_owner
            elif verb == "eat":
                if not (prop_hit and prop_entry.get("hand")):
                    continue
                d["item"] = prop_entry["prop"]
                if prop_owner in people:
                    d["who"] = prop_owner
            elif verb == "draw":
                d["item"] = "marker"
            elif verb == "sit":
                staged_desk = (prop_hit and prop_entry.get("prop") == "desk"
                               and "desk" not in setinfo.built_in_props(set_name))
                d["on"] = "desk" if staged_desk else "floor"
            elif verb == "sleep":
                if set_name == "bedroom" and re.search(r"\bbed\b", text.lower()):
                    d["on"] = "bed"
            if verb == "hold" and who in root_done:
                pass
            do.append(d)
            if verb in ("slap", "punch", "hit"):
                do[-1]["to"] = target

        # A mentioned hand prop must be visible even when the line does not say "hold".
        if prop_hit and prop_entry.get("hand") and not prop_motion and not any(
                a.get("item") == prop_entry["prop"] for a in do):
            do.append({"who": prop_owner, "do": "hold", "item": prop_entry["prop"], "at": "w%d" % prop_hit[0]})
        if prop_hit and prop_entry.get("hand") and prop_owner in people:
            last_hand[set_name] = (prop_entry["prop"], prop_owner)

        # The hook: something big moves in the first second. The premise's own action was moved to w0 above;
        # if the line has no big action at all, run in from off-stage instead.
        if not beats:
            early_big = any(a["verb"] in hook_verbs and a["idx"] == 0 for a in actions)
            if not early_big:
                mark = places[subject]
                # Enter from the side that leaves a clear straight run to the mark. The old rule always
                # entered from the far side, so the hero ran straight through anybody standing in between.
                entries = [[x0 - 3.0, mark[1]], [x1 + 3.0, mark[1]],
                           [mark[0], y0 - 3.0], [mark[0], y1 + 3.0]]
                side = next((e for e in entries if _segment_clear(e, mark, places, subject)), entries[0])
                toe = mark
                if not _segment_clear(side, mark, places, subject):
                    toe = _safe_target(set_name, mark[0], mark[1], places, subject, start=side)
                places[subject] = [round(side[0], 2), round(side[1], 2), 0.0]
                if math.hypot(toe[0] - side[0], toe[1] - side[1]) > 0.3:
                    facing[subject] = math.degrees(math.atan2(-(toe[0] - side[0]), toe[1] - side[1]))
                do.append({"who": subject, "do": "run",
                           "to": [round(float(toe[0]), 2), round(float(toe[1]), 2)], "at": "w0"})
                staged[subject] = [round(float(toe[0]), 2), round(float(toe[1]), 2), 0.0]

        # Visual effects: data-driven words -> sparkle / flash / impact / dust.
        fx = []
        for entry in LEXICON["effects"]:
            hit = _find(text, entry["words"])
            if not hit:
                continue
            e = {k: v for k, v in entry.items() if k not in ("words",)}
            e["at"] = "w%d" % min(hit[0], max(0, len(words) - 1))
            if e["kind"] not in ("flash",):
                e["who"] = subject
            fx.append(e)

        # Named props: hand props are held, everything else is staged beside the acting area. When the prop is
        # the subject of a motion verb ("the glider flies", "it falls"), it is staged and animated instead of
        # being glued to a hand: the line must show the prop moving, not the person.
        props = []
        motion = min(prop_motion, key=lambda m: m[1]) if prop_motion else None
        if prop_hit and prop_entry.get("prop") not in setinfo.built_in_props(set_name):
            # Where the subject ends up, not where an entering walk started: a prop left at the door is
            # behind the camera for the rest of the beat.
            bx, by = staged.get(subject, places[subject])[:2]
            if prop_entry.get("prop") == "desk":
                px, py = bx, by + 1.1
            else:
                # Put the prop beside the acting area, not at the far end of a 100-stud hall: the camera
                # frames the cast, so a prop parked at the set edge is in no shot at all.
                mx, my = bx, by
                px = mx + 3.0 if mx <= (x0 + x1) / 2 else mx - 3.0
                py = my + 1.4
                if any(p != subject and math.hypot(px - staged.get(p, places[p])[0],
                                                   py - staged.get(p, places[p])[1]) < 2.6
                       for p in places):
                    px = mx - (px - mx)                 # try the other side before pushing far away
                px = max(x0 + 2.0, min(x1 - 2.0, px))
                py = max(y0 + 2.0, min(y1 - 2.0, py))
            path = None
            if motion:
                verb, idx = motion
                last = len(words) - 1
                start = min(prop_hit[0], max(0, last - 1))
                if verb == "fly":
                    # The glider waits in view from w0, then crosses in front of the people. A flight that
                    # starts at the far end of a 100-stud hall is outside every camera that frames the cast.
                    mx = sum(staged.get(p, places[p])[0] for p in people) / max(1, len(people))
                    xa = min(max(mx - 4.0, x0 + 3.0), x1 - 3.0)
                    xb = min(max(mx + 4.0, x0 + 3.0), x1 - 3.0)
                    px, py = xa, 1.0
                    path = [["w0", round(xa, 2), 1.0, 0.0, 4.2],
                            ["w%d" % start, round(xa, 2), 1.0, 0.0, 4.2],
                            ["w%d" % last, round(xb, 2), 1.0, 0.0, 4.8]]
                elif verb in ("fall", "drop"):
                    px, py = bx, by - 1.5
                    path = [["w0", round(px, 2), round(py, 2), 0.0, 4.0],
                            ["w%d" % start, round(px, 2), round(py, 2), 0.0, 4.0],
                            ["w%d" % min(idx + 2, last), round(px, 2), round(py, 2), 0.0, 0.0]]
                elif verb in ("jump", "hop", "bounce"):
                    px, py = bx - 2.5, by
                    path = [["w0", round(px, 2), round(py, 2), 0.0, 1.0],
                            ["w%d" % start, round(px, 2), round(py, 2), 0.0, 1.0],
                            ["w%d" % min(idx + 1, last), round(px, 2), round(py, 2), 0.0, 3.2],
                            ["w%d" % min(idx + 3, last), round(px, 2), round(py, 2), 0.0, 1.0]]
            if not prop_entry.get("hand") or path:
                nm = prop_hit[1]                      # the word the line actually used ("crystal", not "gem")
                if prop_entry.get("box"):
                    props.append({"name": nm, "pos": [round(px, 2), round(py, 2), 0.0],
                                  "size": prop_entry["size"], "color": prop_entry["color"]})
                else:
                    item = {"prop": prop_entry["prop"], "name": nm,
                            "pos": [round(px, 2), round(py, 2), 0.0]}
                    if path:
                        item["path"] = path
                    props.append(item)
        # A prop the line names is "said", so shot_check knows it must be framed.

        faces = []
        for entry in LEXICON["faces"]:
            hit = _find(text, entry["words"])
            if hit:
                faces.append({"who": subject, "do": "face", "face": entry["face"], "at": "w%d" % hit[0]})
                break

        # Dialogue: the speaker's mouth moves and the listener answers with a small nod, so nobody stands frozen.
        if speaker_id:
            faces.insert(0, {"who": subject, "do": "face", "face": "talk", "at": "w0"})
            if not any(d.get("who") == subject and d.get("do") == "nod" for d in do):
                do.append({"who": subject, "do": "nod", "at": "w0"})
            for pid in people:
                if pid == subject:
                    continue
                if not any(d.get("who") == pid and d.get("do") == "nod" for d in do):
                    do.append({"who": pid, "do": "nod", "at": "w1" if len(words) > 1 else "w0"})
            # A walk leaves the body facing its travel direction. In conversation everyone turns back to the
            # lens, or the listener answers with the back of their head (the face is a flat decal).
            for pid in people:
                if any(d.get("who") == pid and d.get("do") == "turn" for d in do):
                    continue
                yaw = facing.get(pid, 0.0)
                if abs(((yaw + 180.0) % 360.0) - 180.0) > 10.0:
                    do.append({"who": pid, "do": "turn", "yaw": 0.0, "at": "w0"})
                    facing[pid] = 0.0

        # Spoken lines are played to the camera: a Roblox face is a decal, so a profile reads as the back
        # of the head. Keep an explicit "turns away/looks back" beat as written.
        if speaker_id and not re.search(r"\b(away|back|behind|over (his|her|their) shoulder)\b", text.lower()):
            for pid in people:
                places[pid] = [places[pid][0], places[pid][1], 0.0]
                staged[pid] = [places[pid][0], places[pid][1], 0.0]

        beat = {
            "text": text,
            "set": set_name,
            "place": {n: places[n] for n in people},
            "do": faces + do,
            "life": [0, 0],
        }
        if props:
            beat["props"] = props
        if fx:
            beat["fx"] = fx
        beats.append(beat)

    if not beats:
        raise SystemExit("the story has no lines to animate")
    return {"cast": cast, "cast_info": cast_info, "beats": beats}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--story", required=True, help="story.json with title/characters/scenes")
    ap.add_argument("--lines", default=None, help="optional voice-task order (text/speaker/sceneIndex)")
    ap.add_argument("--out", required=True, help="clip folder to create")
    ap.add_argument("--cast", default=None, help="JSON map character name -> avatar (optional)")
    args = ap.parse_args()

    story = json.load(open(args.story, encoding="utf8"))
    if args.lines:
        raw = json.load(open(args.lines, encoding="utf8"))
        lines = raw.get("lines") if isinstance(raw, dict) else raw
    else:
        lines = []
        for si, scene in enumerate(story.get("scenes") or []):
            if str(scene.get("narration") or "").strip():
                lines.append({"text": str(scene["narration"]).strip(), "speaker": None, "sceneIndex": si,
                              "kind": "narration"})
            if str(scene.get("dialogue") or "").strip():
                lines.append({"text": str(scene["dialogue"]).strip(), "speaker": scene.get("speaker"),
                              "sceneIndex": si, "kind": "dialogue"})
    explicit = json.load(open(args.cast, encoding="utf8")) if args.cast else None
    plan = build_plan(story, lines, explicit)

    os.makedirs(args.out, exist_ok=True)
    json.dump(plan, open(os.path.join(args.out, "plan.json"), "w", encoding="utf8"), indent=1)
    script = " ".join(b["text"] for b in plan["beats"])
    open(os.path.join(args.out, "script.txt"), "w", encoding="utf8").write(script)
    open(os.path.join(args.out, "story.py"), "w", encoding="utf8").write(
        "import os\nimport sys\n"
        'sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))\n'
        "import plan_story\n"
        "FPS, SEGMENTS, frames_of, build = plan_story.load(os.path.dirname(os.path.abspath(__file__)))\n")

    # Prove the plan is stageable before the voice step (no timings -> placeholder timing).
    try:
        p = plan_story.Plan(args.out)
        problems = plan_story.validate_sets(p.p) + p.validate()
    except Exception as e:
        raise SystemExit("generated plan is not valid: %s" % e)
    if problems:
        msgs = "\n".join("beat %s: %s" % (i, m) for i, m in problems)
        raise SystemExit("generated plan is not stageable:\n" + msgs)
    print(json.dumps({"beats": len(plan["beats"]), "cast": plan["cast"],
                      "sets": sorted({b["set"] for b in plan["beats"]})}, indent=1))


if __name__ == "__main__":
    main()
