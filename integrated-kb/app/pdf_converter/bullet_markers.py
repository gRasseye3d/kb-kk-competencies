"""Shared bullet marker definitions."""

import re


BULLET_MARKERS = (
    "•●◦○"
    "▪■□"
    "◆◇"
    "‧∙·"
    "‣►▸▶"
    "➤→"
    "-–—‒"
    "*"
    "✓✔"
    "☐☑"
)

BULLET_PATTERN = re.compile(
    r"^\s*(["
    + re.escape(BULLET_MARKERS)
    + r"])\s+(\S.*)$"
)



CHECKLIST_MARKERS = frozenset("☐☑✓✔")

DASH_MARKERS = frozenset("-–—‒")

DECORATIVE_MARKERS = (
    frozenset(BULLET_MARKERS)
    - CHECKLIST_MARKERS
    - DASH_MARKERS
)


def bullet_family(marker: str) -> str | None:
    """Classify supported bullet markers."""

    if marker in CHECKLIST_MARKERS:
        return "checklist"

    if marker in DASH_MARKERS:
        return "dash"

    if marker in DECORATIVE_MARKERS:
        return "decorative"

    return None


# Ambiguous dash and asterisk markers may represent
# numeric signs or mathematical operators.

NUMERIC_VALUE_PATTERN = (
    r"(?:[0-9]+(?:[.,][0-9]+)?"
    r"(?:[eE][+-]?[0-9]+)?)"
)

NUMERIC_UNIT_PATTERN = (
    r"(?:%|‰|°\s*[CFСФ]?|"
    r"kg|mg|g|km|cm|mm|m|ml|l|"
    r"hz|khz|mhz|gb|mb|kb|"
    r"usd|eur|rub|gbp|chf|"
    r"кг|мг|г|км|см|мм|м|мл|л|"
    r"руб\.?|коп\.?|"
    r"сек\.?|мин\.?|час\.?|"
    r"градус(?:а|ов)?|"
    r"[$€₽£])"
)

NUMERIC_ONLY_PATTERN = re.compile(
    NUMERIC_VALUE_PATTERN
    + r"(?:\s*"
    + NUMERIC_UNIT_PATTERN
    + r")?",
    re.IGNORECASE,
)

MATHEMATICAL_PATTERN = re.compile(
    r"[0-9\s.,eE+\-−*/×÷=<>≤≥≠^()%]+"
)


def is_numeric_false_bullet(
    marker: str,
    content: str,
) -> bool:
    """Reject ambiguous markers used as numeric operators."""

    text = content.strip()

    if not text:
        return False

    if marker in DASH_MARKERS:

        if NUMERIC_ONLY_PATTERN.fullmatch(text):
            return True

    if marker not in DASH_MARKERS and marker != "*":
        return False

    if not re.match(r"^[0-9(]", text):
        return False

    if not MATHEMATICAL_PATTERN.fullmatch(text):
        return False

    return (
        any(char.isdigit() for char in text)
        and any(
            char in "+-−*/×÷=<>≤≥≠^"
            for char in text
        )
    )


def match_bullet(text: str) -> re.Match | None:
    """Return a bullet candidate unless clearly numeric."""

    match = BULLET_PATTERN.match(text)

    if match is None:
        return None

    marker, content = match.groups()

    if is_numeric_false_bullet(marker, content):
        return None

    return match
