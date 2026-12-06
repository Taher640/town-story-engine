"""Regression tests for the shared preflight audit and its action-effect checks.

Run: .venv/bin/python bounce/tools/test_preflight.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.dirname(HERE)
ROOT = os.path.dirname(B)
sys.path[:0] = [os.path.join(B, "core"), os.path.join(B, "moves"), os.path.join(B, "camera"), HERE]
import plan_story  # noqa: E402
import preflight  # noqa: E402
import act  # noqa: E402
import anim  # noqa: E402

DEMO = os.path.join(ROOT, "bounce", "clips", "demo")


def test_demo_audit_is_clean():
    r = preflight.audit(DEMO)
    assert r["count"] == 0, preflight.report(r)


def test_declared_but_unstaged_action_is_reported():
    plan = plan_story.Plan(DEMO)
    scene = plan_story.build_beat(plan, 1)
    # Pretend the plan always said "run": the scene was built without it, so the action has no visible effect.
    plan.p["beats"][1]["do"].append({"who": "leo", "do": "run", "to": [4, 0.5], "at": "w0"})
    msgs = preflight.check_action_effects(scene, plan, 1)
    assert any("run by leo" in m and "no visible motion" in m for m in msgs), msgs


def test_hook_needs_real_motion():
    plan = plan_story.Plan(DEMO)
    scene = plan_story.build_beat(plan, 0)
    ok, _what = preflight.hook_action(scene)
    assert ok


def test_talk_opening_can_hook_with_a_visible_gesture():
    scene = anim.Scene("conversation_hook", duration=2.0, set_name="school_front")
    speaker = scene.actor("mira", avatar="mia", x=0, y=0.5, yaw=0)
    act.nod(speaker, 0.0)
    ok, what = preflight.hook_action(scene)
    assert ok, what
    assert "gesture" in what


def _two_shot_scene():
    scene = anim.Scene("auto_shots", duration=3.0, set_name="office")
    maya = scene.actor("maya", avatar="mia", x=-2, y=1, yaw=0)
    theo = scene.actor("theo", avatar="theo", x=2, y=1, yaw=0)
    return scene, maya, theo


def test_auto_face_shot_is_on_the_speaker_not_the_first_name():
    scene, maya, theo = _two_shot_scene()
    plan_story._auto_shots(scene, 2, [maya, theo], [], [], [], 3.0, speaker=theo)
    first = scene.cuts[0][1].info["subjects"]
    assert first == [theo], [a.name for a in first]


def test_auto_shot_that_names_a_built_in_prop_stays_a_two_shot():
    scene, maya, theo = _two_shot_scene()
    plan_story._auto_shots(scene, 2, [maya, theo], [], [], [], 3.0, speaker=theo, focus_prop=True)
    for _t, cam in scene.cuts:
        subs = cam.info["subjects"]
        assert {a.name for a in subs} == {"maya", "theo"}, [a.name for a in subs]


if __name__ == "__main__":
    test_demo_audit_is_clean()
    test_declared_but_unstaged_action_is_reported()
    test_hook_needs_real_motion()
    test_talk_opening_can_hook_with_a_visible_gesture()
    test_auto_face_shot_is_on_the_speaker_not_the_first_name()
    test_auto_shot_that_names_a_built_in_prop_stays_a_two_shot()
    print("preflight tests: OK")
