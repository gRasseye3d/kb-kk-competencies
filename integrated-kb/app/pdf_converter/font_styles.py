"""Conservative font style detection from PDF font names."""

import re

from dataclasses import dataclass


SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")

BOLD_STYLES = {
    "bold",
    "semibold",
    "demibold",
    "extrabold",
    "ultrabold",
    "black",
    "heavy",
    "extrablack",
    "ultrablack",
    "demi",
}

ITALIC_STYLES = {
    "italic",
    "oblique",
    "slanted",
}

COMBINED_STYLES = {
    "bolditalic",
    "boldoblique",
    "semibolditalic",
    "semiboldoblique",
    "demibolditalic",
    "demiboldoblique",
    "extrabolditalic",
    "extraboldoblique",
    "ultrabolditalic",
    "ultraboldoblique",
    "blackitalic",
    "blackoblique",
    "heavyitalic",
    "heavyoblique",
    "demiitalic",
    "demioblique",
}

SHORT_STYLES = {
    "bd": (True, False),
    "it": (False, True),
    "bi": (True, True),
    "bdit": (True, True),
}


@dataclass(frozen=True, slots=True)
class FontStyle:
    bold: bool = False
    italic: bool = False


def normalize_font_name(font_name: str) -> str:
    """Remove PDF subset prefix and PostScript suffix."""

    name = str(font_name or "").strip().lstrip("/")

    name = SUBSET_PREFIX.sub("", name)

    name = re.sub(
        r"(?:PSMT|PS|MT)$",
        "",
        name,
        flags=re.IGNORECASE,
    )

    return name


def detect_font_style(font_name: str) -> FontStyle:
    """Detect explicit style names without guessing."""

    name = normalize_font_name(font_name)

    if not name:
        return FontStyle()

    # Split CamelCase style names.
    name = re.sub(
        r"([a-z0-9])([A-Z])",
        r"\1 \2",
        name,
    )

    tokens = [
        token.lower()
        for token in re.split(
            r"[\s,_.-]+",
            name,
        )
        if token
    ]

    if not tokens:
        return FontStyle()

    bold = False
    italic = False

    # The first token normally identifies the family.
    # Only inspect explicit style suffixes.
    style_tokens = tokens[1:]

    if style_tokens:
        for token in reversed(style_tokens):

            if token in COMBINED_STYLES:
                bold = True
                italic = True

            elif token in BOLD_STYLES:
                bold = True

            elif token in ITALIC_STYLES:
                italic = True

            elif token in SHORT_STYLES:
                short_bold, short_italic = SHORT_STYLES[token]

                bold = bold or short_bold
                italic = italic or short_italic

            elif token in {
                "regular", "roman", "normal",
                "book", "medium", "light",
                "thin", "condensed", "narrow",
                "extra", "ultra", "semi",
            }:
                continue

            else:
                break

    return FontStyle(
        bold=bold,
        italic=italic,
    )
