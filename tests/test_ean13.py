"""EAN-13 encoder: the label a copy with no code prints from its item's sheet."""

import re

import pytest

from app.services import ean13

# The symbol of 4006381333931 module by module. Checked by decoding a bitmap of
# it with the zxing build Shelf vendors for its camera scanner, which read it
# back as EAN_13 4006381333931.
_REFERENCE = (
    "101" "0001101" "0100111" "0101111" "0111101" "0001001" "0110011"
    "01010" "1000010" "1000010" "1000010" "1110100" "1000010" "1100110" "101"
)


def test_reference_symbol():
    assert ean13.bits("4006381333931") == _REFERENCE


@pytest.mark.parametrize("code", ["9780306406157", "9780000000026", "0012345678905"])
def test_every_symbol_is_95_modules_between_guards(code):
    pattern = ean13.bits(code)
    assert len(pattern) == ean13.MODULES == 95
    assert pattern.startswith("101") and pattern.endswith("101")
    assert pattern[45:50] == "01010"


def test_check_digit():
    assert ean13.check_digit("978030640615") == 7
    assert ean13.check_digit("400638133393") == 1


@pytest.mark.parametrize("code", [None, "", "978030640615", "97803064061570",
                                  "9780306406158", "978030640615X", "９７８０３０６４０６１５７"])
def test_invalid_codes_are_refused(code):
    assert not ean13.is_valid(code)
    if code:
        with pytest.raises(ValueError):
            ean13.bits(code)


def test_svg_is_self_contained_rects_at_the_module_width():
    out = ean13.svg("9780306406157", height_mm=10.0, module_mm=0.5)
    assert out.startswith('<svg xmlns="http://www.w3.org/2000/svg" width="47.500mm"')
    assert "<script" not in out and "href" not in out
    bars = re.findall(r'<rect x="([\d.]+)" y="0" width="([\d.]+)"', out)
    # Every module set in the pattern is covered by exactly one bar.
    covered = set()
    for x, w in bars:
        start, n = round(float(x) / 0.5), round(float(w) / 0.5)
        covered.update(range(start, start + n))
    assert covered == {i for i, b in enumerate(ean13.bits("9780306406157")) if b == "1"}
