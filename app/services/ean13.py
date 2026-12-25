"""EAN-13 encoder and SVG renderer for retail-code labels.

A copy with no copy code, printed from its item's label sheet, gets a label
carrying the item's ISBN or UPC, so a phone or a handheld scanner reads it as
it would the cover's own barcode (useful on a book printed without one). Shelf stores both as thirteen digits (an ISBN-13; a UPC-A
canonicalised to EAN-13 with a leading 0, migration 20), so EAN-13 is the one
symbology needed, and the one every retail scanner reads.

Pure functions, no I/O, the same shape as `code128`: `svg` emits a white
background rect then one ``<rect>`` per bar, with no quiet zone, so the
caller's layout leaves the blank margin (11 modules left, 7 right at least).
"""

from html import escape

#: L-code (odd parity) patterns for the digits 0-9; G is R reversed, and R is
#: L with every module inverted.
_L = ("0001101", "0011001", "0010011", "0111101", "0100011",
      "0110001", "0101111", "0111011", "0110111", "0001011")
#: Which of L/G encodes each of the six left-hand digits, chosen by the first
#: digit (which is not drawn as bars of its own).
_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
           "LGGLLG", "LGGGLL", "LGLGLL", "LGLGGL", "LGGLGL")

MODULES = 95


def _r(d: int) -> str:
    return "".join("1" if b == "0" else "0" for b in _L[d])


def _g(d: int) -> str:
    return _r(d)[::-1]


def check_digit(first12: str) -> int:
    """The EAN-13 check digit of twelve digits."""
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(first12))
    return (10 - total % 10) % 10


def is_valid(code: str | None) -> bool:
    """True for thirteen ASCII digits whose last digit is the right check digit."""
    return bool(code) and len(code) == 13 and code.isascii() and code.isdigit() \
        and check_digit(code[:12]) == int(code[12])


def bits(code: str) -> str:
    """The 95 modules of ``code`` as a string of 1 (bar) and 0 (space).

    Raises ValueError unless `is_valid(code)`.
    """
    if not is_valid(code):
        raise ValueError(f"not a valid EAN-13: {code!r}")
    digits = [int(c) for c in code]
    parity = _PARITY[digits[0]]
    left = "".join(_L[d] if p == "L" else _g(d) for d, p in zip(digits[1:7], parity))
    right = "".join(_r(d) for d in digits[7:])
    return "101" + left + "01010" + right + "101"


def svg(code: str, *, height_mm: float, module_mm: float) -> str:
    """Render ``code`` as one self-contained ``<svg>`` of ``<rect>`` bars.

    No human-readable digits: the label prints the code as text below the
    symbol, as it does for a Code 128 copy code. Raises ValueError unless
    `is_valid(code)`.
    """
    pattern = bits(code)
    width_mm = MODULES * module_mm
    rects = [f'<rect width="{width_mm:.3f}" height="{height_mm:.3f}" fill="#fff"/>']
    x = 0
    while x < MODULES:
        if pattern[x] == "1":
            run = 1
            while x + run < MODULES and pattern[x + run] == "1":
                run += 1
            rects.append(
                f'<rect x="{x * module_mm:.3f}" y="0" '
                f'width="{run * module_mm:.3f}" height="{height_mm:.3f}" fill="#000"/>'
            )
            x += run
        else:
            x += 1
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm:.3f}mm" '
        f'height="{height_mm:.3f}mm" viewBox="0 0 {width_mm:.3f} {height_mm:.3f}" '
        f'role="img" aria-label="{escape(code)}">' + "".join(rects) + "</svg>"
    )
