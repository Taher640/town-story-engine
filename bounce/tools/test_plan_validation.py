"""Regression tests for strict plan validation (no silent defaults, no impossible staging).

Run: .venv/bin/python bounce/tools/test_plan_validation.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera"), HERE]
import plan_story  # noqa: E402


def _plan(beats=None, cast=None):
    return {
        "cast": cast if cast is not None else {"kai": "red", "mia": "mia"},
        "beats": beats if beats is not None else [{
            "text": "Kai waves at Mia.",
            "set": "school_front",
            "place": {"kai": [0, 0.5, 0], "mia": [3, 0.5, 0]},
            "do": [{"who": "kai", "do": "wave", "at": "w0"}],
        }],
    }


def _errors(plan):
    d = tempfile.mkdtemp(prefix="town_plan_")
    try:
        json.dump(plan, open(os.path.join(d, "plan.json"), "w"))
        return plan_story.Plan(d).validate()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _msgs(plan):
    return " | ".join(m for _i, m in _errors(plan))


def test_valid_plan_has_no_errors():
    assert _errors(_plan()) == []


def test_missing_or_unknown_cast_is_fatal():
    p = _plan()
    p["cast"] = {}
    assert any(i < 0 and "needs a cast" in m for i, m in _errors(p))
    p = _plan(cast={"kai": "no_such_avatar"})
    assert any(i < 0 and "unknown avatar" in m for i, m in _errors(p))


def test_actor_must_be_in_cast_and_placed():
    p = _plan()
    p["beats"][0]["place"]["zoe"] = [1, 1]
    assert "not in the cast" in _msgs(p)
    p = _plan()
    p["beats"][0]["place"] = {}
    assert "no place" in _msgs(p)


def test_unknown_verb_and_out_of_beat_time_are_errors():
    p = _plan()
    p["beats"][0]["do"] = [{"who": "kai", "do": "teleport", "at": 0}]
    assert "unknown verb" in _msgs(p)
    p = _plan()
    p["beats"][0]["do"] = [{"who": "kai", "do": "wave", "at": 5.0}]
    assert "past the end of the beat" in _msgs(p)


def test_actor_cannot_walk_into_another_actor_or_the_same_mark():
    p = _plan()
    p["beats"][0]["do"] = [{"who": "kai", "do": "walk", "to": [3, 0.5], "at": 0}]
    assert "would overlap" in _msgs(p)
    p = _plan()
    p["beats"][0]["do"] = [
        {"who": "kai", "do": "walk", "to": [0, -3], "at": 0},
        {"who": "mia", "do": "walk", "to": [0, -3], "at": 0},
    ]
    assert "both walk to" in _msgs(p)


def test_prop_must_exist_and_fit_its_surface():
    p = _plan()
    p["beats"][0]["props"] = [{"prop": "spaceship", "pos": [0, 0, 0]}]
    assert "unknown prop" in _msgs(p)
    p = _plan()
    p["beats"][0]["props"] = [{"prop": "book", "on": "unicorn"}]
    assert "cannot stand on" in _msgs(p)


def test_shot_must_name_somebody_in_the_beat():
    p = _plan()
    p["beats"][0]["shots"] = [{"on": "zoe", "at": 0}]
    assert "shot on 'zoe'" in _msgs(p)
    p = _plan()
    p["beats"][0]["props"] = [{"prop": "phone", "pos": [2, 0, 0], "name": "phone"}]
    p["beats"][0]["shots"] = [{"on": "prop:phone", "at": 0}]
    assert _errors(p) == []


def test_two_root_moves_on_one_frame_would_overwrite():
    p = _plan()
    p["beats"][0]["do"] = [
        {"who": "kai", "do": "jump", "at": 0},
        {"who": "kai", "do": "fall", "at": 0},
    ]
    assert "second would overwrite" in _msgs(p)


def test_sitting_needs_a_real_seat():
    p = _plan()
    p["beats"][0]["do"] = [{"who": "kai", "do": "sit", "on": "throne", "at": 0}]
    assert "not a seat" in _msgs(p)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("plan validation tests: OK")
