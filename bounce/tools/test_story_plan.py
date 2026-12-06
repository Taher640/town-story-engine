"""Regression tests for the universal story planner: casting, hook, dialogue, continuity, recipe props.

Run: .venv/bin/python bounce/tools/test_story_plan.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera"), HERE]
import picture_check  # noqa: E402
import story_plan  # noqa: E402

STORY = {
    "title": "The desk",
    "characters": [
        {"name": "Maya", "description": "a brave girl in class", "role": "classmate"},
        {"name": "Theo", "description": "a shy boy", "role": "classmate"},
        {"name": "Grandma", "description": "an old woman", "role": "grandmother"},
    ],
    "scenes": [
        {"title": "school hallway", "visual": "Maya dances in the school hallway"},
        {"title": "office", "visual": "an office with a desk"},
    ],
}

LINES = [
    {"text": "Maya dances in the school hallway.", "speaker": None, "sceneIndex": 0},
    {"text": "Theo, look at my desk!", "speaker": "Maya", "sceneIndex": 1},
    {"text": "That desk is huge!", "speaker": "Theo", "sceneIndex": 1},
    {"text": "Maya jumps on the desk.", "speaker": None, "sceneIndex": 1},
]


def _plan(story=None, lines=None):
    return story_plan.build_plan(story or STORY, lines or LINES)


def _acts(beat, who=None, verb=None):
    return [d for d in beat["do"]
            if (who is None or d.get("who") == who) and (verb is None or d.get("do") == verb)]


def test_cast_follows_description_gender_age_and_role():
    p = _plan()
    assert p["cast"]["maya"] == "mia", p["cast"]
    assert p["cast"]["theo"] == "theo", p["cast"]
    assert p["cast"]["grandma"] == "grandma", p["cast"]
    info = p["cast_info"]
    assert (info["maya"]["gender"], info["maya"]["age"]) == ("female", "kid")
    assert (info["grandma"]["gender"], info["grandma"]["age"]) == ("female", "elder")
    assert len(set(p["cast"].values())) == len(p["cast"]), p["cast"]


def test_recipes_are_cast_by_role_and_never_reused():
    story = {"characters": [
        {"name": "Sam", "description": "the school doctor"},
        {"name": "Alex", "description": "a teacher"},
        {"name": "Jo", "description": "a pizza delivery guy"},
    ], "scenes": [{"title": "office", "visual": "a desk"}]}
    lines = [{"text": "Sam waves.", "speaker": None, "sceneIndex": 0}]
    p = _plan(story, lines)
    assert p["cast"]["sam"] == "doctor", p["cast"]
    assert p["cast"]["alex"] == "teacher", p["cast"]
    assert p["cast"]["jo"] == "pizza_guy", p["cast"]
    assert len(set(p["cast"].values())) == 3


def test_explicit_cast_still_wins():
    story = dict(STORY)
    p = story_plan.build_plan(story, LINES, {"Maya": "zoe"})
    assert p["cast"]["maya"] == "zoe", p["cast"]


def test_hook_action_happens_in_the_first_second():
    p = _plan()
    dance = _acts(p["beats"][0], "maya", "dance")
    assert dance and dance[0]["at"] == "w0", p["beats"][0]["do"]


def test_opening_walk_is_long_enough_for_the_hook():
    story = {"characters": [{"name": "Maya", "description": "a girl"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [{"text": "Maya walks into the school hallway.", "speaker": None, "sceneIndex": 0}]
    p = _plan(story, lines)
    walk = _acts(p["beats"][0], "maya", "walk")[0]
    start = p["beats"][0]["place"]["maya"]
    assert walk["at"] == "w0"
    assert ((walk["to"][0] - start[0]) ** 2 + (walk["to"][1] - start[1]) ** 2) ** 0.5 >= 3.0


def test_opening_without_a_big_action_still_runs_in():
    story = {"characters": [{"name": "Maya", "description": "a girl"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [{"text": "Maya smiles in the school hallway.", "speaker": None, "sceneIndex": 0}]
    p = _plan(story, lines)
    run = _acts(p["beats"][0], "maya", "run")
    assert run and run[0]["at"] == "w0", p["beats"][0]["do"]


def test_speaker_talks_and_listener_reacts():
    p = _plan()
    b = p["beats"][1]
    talk = _acts(b, "maya", "face")
    assert any(d.get("face") == "talk" and d["at"] == "w0" for d in talk), talk
    assert _acts(b, "maya", "nod"), b["do"]
    assert _acts(b, "theo", "nod"), b["do"]


def test_people_keep_their_marks_between_beats_in_one_place():
    p = _plan()
    assert p["beats"][1]["set"] == "office"
    assert p["beats"][2]["set"] == "office"
    assert p["beats"][1]["place"]["maya"][:2] == p["beats"][2]["place"]["maya"][:2]
    assert p["beats"][1]["place"]["theo"][:2] == p["beats"][2]["place"]["theo"][:2]


def test_a_new_place_starts_a_new_stage():
    p = _plan()
    assert p["beats"][0]["set"] == "school_hall"
    assert p["beats"][1]["set"] == "office"
    assert p["beats"][1]["place"]["maya"][:2] != p["beats"][0]["place"]["maya"][:2]


def test_walking_moves_the_next_beat_from_the_new_spot():
    story = {"characters": [{"name": "Maya", "description": "a girl"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [
        {"text": "Maya walks across the school hallway.", "speaker": None, "sceneIndex": 0},
        {"text": "Maya stops and waves.", "speaker": None, "sceneIndex": 0},
    ]
    p = _plan(story, lines)
    walk = _acts(p["beats"][0], "maya", "walk")[0]
    assert p["beats"][1]["place"]["maya"][:2] == [round(float(walk["to"][0]), 2),
                                                  round(float(walk["to"][1]), 2)]


def test_a_newcomer_is_not_placed_inside_somebody_already_on_stage():
    story = {"characters": [{"name": "Maya", "description": "a girl"},
                            {"name": "Theo", "description": "a boy"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [
        {"text": "Maya dances in the school hallway.", "speaker": None, "sceneIndex": 0},
        {"text": "Theo waves at Maya in the school hallway.", "speaker": None, "sceneIndex": 0},
    ]
    p = _plan(story, lines)
    a = p["beats"][1]["place"]["maya"]
    b = p["beats"][1]["place"]["theo"]
    assert ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 >= 2.5, (a, b)


def test_a_walk_path_never_cuts_through_another_actor():
    places = {"maya": [53, 1], "mira": [2, 1]}
    toe = story_plan._safe_target("school_hall", -2, 1, places, "maya", start=[53, 1])
    assert story_plan._segment_clear([53, 1], toe, places, "maya"), toe


def test_a_desk_in_the_office_is_really_in_the_picture():
    p = _plan()
    msgs = ["beat %d: %r needs %s" % (i, word, need)
            for i, missing, _waived, _warn in picture_check.check_plan(p)
            for word, need in missing]
    assert msgs == [], msgs


def test_a_desk_in_the_hallway_is_still_a_picture_problem():
    b = {"text": "Kai sits at a desk.", "set": "school_hall",
         "place": {"kai": [0, 1, 0]}, "do": [{"who": "kai", "do": "sit", "on": "desk"}]}
    missing, _waived, _warn = picture_check.check_beat(b)
    assert any(word == "desk" for word, _need in missing), missing


def test_place_words_do_not_pick_a_wrong_set():
    assert story_plan.pick_set("Theo, look at my desk!") != "map_room"
    assert story_plan.pick_set("Kai has pitch-black hair in the room.") is None
    assert story_plan.pick_set("The last color is Void.") is None
    assert story_plan.pick_set("Issa stands outside and enters the school.") == "school_front"
    assert story_plan.pick_set("look around the maze") == "maze_hall"


def test_unknown_explicit_avatar_is_an_error():
    try:
        story_plan.build_plan(STORY, LINES, {"Maya": "no_such_avatar"})
    except SystemExit as e:
        assert "not a known avatar" in str(e)
    else:
        raise AssertionError("an unknown avatar must not be silently replaced")


def test_a_school_desk_is_staged_and_sat_on():
    story = {"characters": [{"name": "Issa", "description": "a boy"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [{"text": "Issa sits down at his desk.", "speaker": None, "sceneIndex": 0}]
    p = _plan(story, lines)
    b = p["beats"][0]
    assert any(pr.get("prop") == "desk" for pr in b.get("props", [])), b
    sit = _acts(b, "issa", "sit")[0]
    assert sit["on"] == "desk", sit
    missing, _waived, _warn = picture_check.check_beat(b)
    assert not any(w == "desk" for w, _ in missing), missing


def test_a_glider_belongs_to_the_person_holding_it():
    story = {"characters": [{"name": "Juno", "description": "a boy"},
                            {"name": "Mira", "description": "a girl"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [{"text": "Juno sees Mira holding her paper glider.", "speaker": None, "sceneIndex": 0},
             {"text": "Is that your paper glider?", "speaker": "Juno", "sceneIndex": 0},
             {"text": "The wings are torn.", "speaker": "Mira", "sceneIndex": 0}]
    p = _plan(story, lines)
    for i, b in enumerate(p["beats"]):
        holds = [d for d in b["do"] if d.get("do") == "hold" and d.get("item") == "glider"]
        assert holds and all(d["who"] == "mira" for d in holds), (i, b["do"])
    missing, _waived, _warn = picture_check.check_beat(p["beats"][2])
    assert not any(w == "wings" for w, _ in missing), missing


def test_a_flying_prop_stays_near_the_cast():
    story = {"characters": [{"name": "Mira", "description": "a girl"}],
             "scenes": [{"title": "school hallway", "visual": "a hallway"}]}
    lines = [{"text": "Mira watches the paper glider fly across the school hall.",
              "speaker": None, "sceneIndex": 0}]
    p = _plan(story, lines)
    b = p["beats"][0]
    glider = next(pr for pr in b["props"] if pr.get("prop") == "glider")
    path = glider["path"]
    run = _acts(b, "mira", "run")
    where = run[0]["to"] if run else b["place"]["mira"]      # the run-in hook moves the mark first
    assert path[0][0] == "w0", path                 # in view before it takes off, never a teleport
    assert abs(path[0][1] - where[0]) <= 6.0, (path, b["place"], run)
    assert abs(path[-1][1] - path[0][1]) > 5.0, path


def test_generic_spots_are_not_bug_spots():
    b = {"text": "They return to their designated spots.", "set": "school_hall",
         "place": {"mira": [0, 1, 0]}, "do": []}
    missing, _waived, _warn = picture_check.check_beat(b)
    assert not any(w == "spots" for w, _ in missing), missing


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("story_plan tests: OK")
