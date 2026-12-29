from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.query.case_spellings import MAX_SPELLINGS, get_case_spellings


@dataclass
class SpellingsTestCase:
    name: str
    text: str
    expected: list[str]


SPELLINGS_TEST_CASES: list[SpellingsTestCase] = [
    SpellingsTestCase(name="digits_have_one_spelling", text="10.0.0.1", expected=["10.0.0.1"]),
    SpellingsTestCase(name="each_letter_has_two_spellings", text="a-12", expected=["a-12", "A-12"]),
    SpellingsTestCase(name="case_of_the_text_does_not_matter", text="A-12", expected=["a-12", "A-12"]),
    SpellingsTestCase(name="kelvin_sign_is_a_k", text="k12", expected=["k12", "K12", "\u212a12"]),
    SpellingsTestCase(name="dotted_capital_i_is_an_i", text="12i", expected=["12i", "12I", "12\u0130"]),
    SpellingsTestCase(name="longest_piece_is_kept", text="1a2\u00e93456", expected=["3456"]),
    SpellingsTestCase(name="piece_beside_a_character_outside_ascii", text="z\u00fc-007", expected=["-007"]),
    SpellingsTestCase(name="text_too_short", text="12", expected=[]),
    SpellingsTestCase(name="empty_text", text="", expected=[]),
    SpellingsTestCase(name="no_piece_long_enough", text="z\u00fcri", expected=[]),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in SPELLINGS_TEST_CASES])
def test_get_case_spellings(test_case: SpellingsTestCase) -> None:
    assert get_case_spellings(text=test_case.text) == test_case.expected


@pytest.mark.parametrize("text", ["atlanta", "kik", "iii-kkk", "Ethernet1/0/12", "x" * 200, "1" * 200])
def test_number_of_spellings_is_limited(text: str) -> None:
    assert 0 < len(get_case_spellings(text=text)) <= MAX_SPELLINGS


@pytest.mark.parametrize(
    "value", ["atlanta-kiosk", "ATLANTA-KIOSK", "Atlanta-Kiosk", "aTLANTA-\u212aIOSK", "ATLANTA-kiOSK"]
)
@pytest.mark.parametrize("text", ["ATL", "kio", "atlanta-kiosk", "TA-K"])
def test_value_holds_one_of_the_spellings(value: str, text: str) -> None:
    assert text.lower() in value.lower()

    assert any(spelling in value for spelling in get_case_spellings(text=text))
