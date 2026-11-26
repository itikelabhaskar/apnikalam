import pytest
from server.words import (
    normal,
    tokens,
    replace_span,
    inspect_text,
    compose,
    number,
    command,
    confirmation,
    PROMPTS,
)


def test_exact_offsets_and_unicode():
    s = normal("  (नदी),  नदी\tphotosynthesis! अर्थात् क़लम हँस हंस  ")
    ts = tokens(s)
    assert replace_span(s, 1, 2, "नदियाँ") == "(नदियाँ\tphotosynthesis! अर्थात् क़लम हँस हंस"
    assert ts[0]["literal"] == "नदी"
    assert [t["literal"] for t in ts[-2:]] == ["हँस", "हंस"]
    assert normal("क़") == "क़"
    assert "विराम" in inspect_text("अर्थात्")
    assert "बड़ा" in inspect_text("P") and "छोटा" in inspect_text("p")
    assert "NBSP" in inspect_text("\u00a0\u200c\u200d")
    for c in "ऱऩऴक़":
        assert "नुक़्ता" in inspect_text(normal(c))
    assert "ARABIC-INDIC" in inspect_text("٣")


def test_cross_page_range_and_composition():
    assert (
        replace_span("एक दो तीन चार (photo synthesis), सात", 5, 6, "Photosynthesis")
        == "एक दो तीन चार (Photosynthesis), सात"
    )
    assert compose(["न", "द", "ी"]) == "नदी"
    assert compose(["क", "ि"]) == "कि"
    assert compose(["क", "्"]) == "क्"
    for pieces in [["ि"], ["्"], ["क", "ि", "ी"], ["अ", "्"]]:
        with pytest.raises(ValueError):
            compose(pieces)
    assert compose(["P", "h", " ", "2", "!"]) == "Ph 2!"


def test_commands_numbers_and_prompt_echo():
    assert command("कलम से लिखा") is None
    assert command("कलम, प्रश्न एक पढ़ो") == ("question", 1)
    assert command("Kalam agla prashn") == ("next_question", None)
    assert command("कलम पिछले वाक्य में DNA की जगह PhOtO लिखो") == (
        "one_replace",
        ("DNA", "PhOtO"),
    )
    assert number("निन्यानवे") == 99 and number("२") == 2
    assert (
        number("१००") == 100
        and number("दो सौ तीन") == 203
        and number("ek sau do") == 102
    )
    assert number("दो तीन") is None
    assert confirmation("हाँ") is True and confirmation("जी") is True
    for s in ["हाँ नहीं", "हाँ यह सही है", "", "क्या यह सही है?"]:
        assert confirmation(s) is None
    for prompt in PROMPTS.values():
        for i in range(len(prompt.split())):
            assert confirmation(" ".join(prompt.split()[i:])) is not True
