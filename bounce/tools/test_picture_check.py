"""Regression tests for picture_check word senses.

Run: .venv/bin/python bounce/tools/test_picture_check.py
"""
import picture_check

STAIRS = {"props": [{"name": "stairs", "prop": "stairs"}]}


def _missing(text, **extra):
    beat = {"text": text}
    beat.update(extra)
    missing, _waived, _warn = picture_check.check_beat(beat)
    return [word for word, _need in missing]


def test_movement_steps_do_not_need_stairs():
    """Walking senses of "steps" must not trigger the stairs prop."""
    for line in (
        "Kai takes two steps.",
        "Kai takes a few quick steps.",
        "Kai steps forward.",
        "Kai steps back.",
        "Kai steps closer.",
        "Kai steps away.",
        "Kai steps aside.",
        "Mira practices dance steps.",
        "She tries a few dance steps.",
        "Maya moves gracefully through her steps.",
        "Mia steps away.",
        "He steps back.",
    ):
        assert _missing(line) == [], (line, _missing(line))


def test_staircase_steps_still_need_stairs():
    """Genuine staircase mentions must still ask for the stairs prop."""
    for line, word in (
        ("Kai walks up the stairs.", "stairs"),
        ("Kai climbs the steps.", "steps"),
        ("Kai stands on the staircase.", "staircase"),
        ("Kai takes the steps two at a time.", "steps"),
        ("The steps back there are broken.", "steps"),
    ):
        assert _missing(line) == [word], (line, _missing(line))
        assert _missing(line, **STAIRS) == [], (line, _missing(line, **STAIRS))


def test_both_senses_in_one_line():
    """A movement phrase must not hide a staircase named later in the same line."""
    line = "Kai steps forward and climbs the steps."
    assert _missing(line) == ["steps"], _missing(line)
    assert _missing(line, **STAIRS) == [], _missing(line, **STAIRS)


def test_other_vocabulary_unaffected():
    assert _missing("Kai holds the phone.") == ["phone"]
    held = {"do": [{"who": "kai", "do": "hold", "item": "phone"}]}
    assert _missing("Kai holds the phone.", **held) == []


def test_body_part_hands_do_not_need_giving():
    """Possessive hands are body parts; only the verb sense asks for a give action."""
    for line in (
        "Noah stands with his hands on the ground.",
        "Mia puts her hands on her hips.",
        "Kai looks at the screens with a mix of excitement and worry in his hands.",
        "They raise their hands.",
    ):
        assert _missing(line) == [], (line, _missing(line))


def test_giving_hands_still_need_a_give_action():
    line = "Kai hands Mia the ticket."
    assert _missing(line) == ["ticket", "hands"], _missing(line)
    give = {"do": [{"who": "kai", "do": "give", "to": "mia", "item": "ticket"}]}
    assert _missing(line, **give) == [], _missing(line, **give)


def test_walking_into_a_place_is_not_a_staircase():
    for line in (
        "The boy steps in and disrupts the ceremony.",
        "She steps into the hall.",
        "He steps inside the room.",
        "They step onto the stage.",
    ):
        assert "steps" not in _missing(line), (line, _missing(line))


if __name__ == "__main__":
    test_movement_steps_do_not_need_stairs()
    test_staircase_steps_still_need_stairs()
    test_both_senses_in_one_line()
    test_other_vocabulary_unaffected()
    test_body_part_hands_do_not_need_giving()
    test_giving_hands_still_need_a_give_action()
    test_walking_into_a_place_is_not_a_staircase()
    print("picture_check steps tests: OK")
