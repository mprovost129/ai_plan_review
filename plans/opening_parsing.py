"""Deterministic parsing of standard architectural door/window size tags.

Door and window schedules conventionally label an opening with its rough
size as a 4-digit code, optionally prefixed with a type abbreviation (e.g.
"DH" for double-hung, "SH" single-hung): two digits for width, two for
height, each pair read as `<feet><inches>` — e.g. "3068" is a 3'-0" wide by
6'-8" tall door, "2668" is 2'-6" by 6'-8", "DH3050" is a double-hung window
3'-0" by 5'-0". This mirrors the labels Stage 2's vision recognition already
captures verbatim off the drawing (`Plan.recognized_openings[*]['label']`)
— parsing text that's already legible on the sheet, not inferring or
guessing a dimension that isn't shown.

Only the unambiguous 4-digit `WWHH` form is parsed; anything else (blank,
non-numeric, wrong digit count) returns None rather than guessing, per this
project's rule against fabricating compliance-relevant numbers.
"""

import re

_SIZE_TAG_RE = re.compile(r'^[A-Za-z]*(\d{4})$')


def parse_opening_size(label):
    """Parse a door/window size tag like "3068" or "DH3050" into
    (width_in, height_in), or None if `label` doesn't match the standard
    4-digit `WWHH` (feet+inches, feet+inches) convention."""
    if not label:
        return None
    match = _SIZE_TAG_RE.match(label.strip())
    if match is None:
        return None
    digits = match.group(1)
    width_ft, width_in = int(digits[0]), int(digits[1])
    height_ft, height_in = int(digits[2]), int(digits[3])
    width_total = width_ft * 12 + width_in
    height_total = height_ft * 12 + height_in
    if width_total == 0 or height_total == 0:
        return None
    return width_total, height_total
