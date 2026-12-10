"""Generate safe semantic HTML from PDF content."""

from html import escape

from .models import (
    ContentBlock,
    ListBlock,
    TextLine,
    ImageRegion,
)


def render_line(line: TextLine) -> str:
    """Render text while preserving inline formatting."""

    from .inline_formatting import (
        build_line_runs,
        render_runs,
    )

    return render_runs(build_line_runs(line))


def render_block_text(
    block: ContentBlock,
) -> str:
    """Render inline styles across paragraph lines."""

    from .inline_formatting import (
        build_block_runs,
        render_runs,
    )

    return render_runs(build_block_runs(block))


def render_content_block(
    block: ContentBlock,
) -> str:

    content = render_block_text(block)

    if block.kind == "heading":

        level = max(
            1,
            min(block.heading_level, 4),
        )

        return f"<h{level}>{content}</h{level}>"

    return f"<p>{content}</p>"


def latin_marker(
    ordinal: int,
    uppercase: bool = False,
) -> str:
    """Return the Latin marker represented by an ordinal."""

    if not 1 <= ordinal <= 702:
        return ""

    letters = []

    while ordinal:

        ordinal, remainder = divmod(
            ordinal - 1,
            26,
        )

        letters.append(
            chr(ord("a") + remainder)
        )

    marker = "".join(reversed(letters))

    if uppercase:
        marker = marker.upper()

    return marker + "."



def roman_marker(
    ordinal: int,
    uppercase: bool = True,
) -> str:
    """Return the canonical Roman marker for an ordinal."""

    if not 1 <= ordinal <= 3999:
        return ""

    symbols = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )

    parts = []

    for value, symbol in symbols:

        count, ordinal = divmod(
            ordinal,
            value,
        )

        if count:
            parts.append(symbol * count)

    marker = "".join(parts)

    if not uppercase:
        marker = marker.lower()

    return marker + "."


def render_list(
    block: ListBlock,
) -> str:
    """Render lists without changing source numbering."""

    from .inline_formatting import render_list_item_text

    if block.nested_items:
        from .nested_list_html import render_nested_list

        return render_nested_list(block.nested_items)

    standard_ordered = (
        block.list_type == "ordered"
        and block.marker_style == "."
        and all(
            item.depth == 1
            and item.ordinal is not None
            and item.marker == f"{item.ordinal}."
            for item in block.items
        )
    )

    alphabetic_type = {
        "latin-lower-.": "a",
        "latin-upper-.": "A",
    }.get(block.marker_style)

    standard_alphabetic = (
        block.list_type == "alphabetic"
        and alphabetic_type is not None
        and bool(block.items)
        and all(
            item.depth == 1
            and item.ordinal is not None
            and item.marker == latin_marker(
                item.ordinal,
                uppercase=alphabetic_type == "A",
            )
            for item in block.items
        )
    )

    roman_type = {
        "roman-upper-.": "I",
        "roman-lower-.": "i",
    }.get(block.marker_style)

    standard_roman = (
        block.list_type == "roman"
        and roman_type is not None
        and bool(block.items)
        and all(
            item.depth == 1
            and item.ordinal is not None
            and item.marker == roman_marker(
                item.ordinal,
                uppercase=roman_type == "I",
            )
            for item in block.items
        )
    )

    native_ordered = (
        standard_ordered
        or standard_alphabetic
        or standard_roman
    )

    standard_bullets = (
        block.list_type == "unordered"
        and block.marker_style == "•"
    )

    if native_ordered:

        start = (
            block.start
            if block.start is not None
            else 1
        )

        if standard_alphabetic:

            parts = [
                f'<ol type="{alphabetic_type}" '
                f'start="{int(start)}">'
            ]

        elif standard_roman:

            parts = [
                f'<ol type="{roman_type}" '
                f'start="{int(start)}">'
            ]

        else:

            parts = [f'<ol start="{int(start)}">']

    elif standard_bullets:
        parts = ["<ul>"]

    else:
        parts = ['<ul class="original-markers">']

    expected_ordinal = (
        start if native_ordered else None
    )

    for item in block.items:

        if native_ordered:

            attribute = ""

            if item.ordinal != expected_ordinal:

                attribute = (
                    f' value="{int(item.ordinal)}"'
                )

            parts.append(
                f"<li{attribute}>"
                f"{render_list_item_text(item)}</li>"
            )

            expected_ordinal = item.ordinal + 1

        elif standard_bullets:

            parts.append(
                f"<li>{render_list_item_text(item)}</li>"
            )

        else:

            parts.append(
                "<li>"
                '<span class="list-marker">'
                f"{escape(item.marker)}"
                "</span> "
                f"{render_list_item_text(item)}"
                "</li>"
            )

    parts.append(
        "</ol>" if native_ordered else "</ul>"
    )

    return "\n".join(parts)


def render_image_placeholder(
    image: ImageRegion,
    page_number: int,
    image_number: int,
) -> str:

    return (
        '<figure class="image-placeholder">'
        "<figcaption>"
        f"Изображение {image_number} "
        f"(страница {page_number})"
        "</figcaption>"
        "<p>"
        "Изображение обнаружено. "
        "Извлечение будет подключено "
        "на следующем этапе."
        "</p>"
        "</figure>"
    )


def render_preview(
    title: str,
    filename: str,
    article_html: str,
    warnings: list[str],
) -> str:
    """Wrap article HTML in a standalone local preview."""

    warning_html = ""

    if warnings:

        warning_html = (
            '<aside class="warnings">'
            "<strong>Предупреждения конвертации</strong>"
            "<ul>"
            + "".join(
                f"<li>{escape(warning)}</li>"
                for warning in warnings
            )
            + "</ul></aside>"
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport"
      content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline';
               base-uri 'none'; form-action 'none'">
<title>{escape(title)}</title>
<style>
* {{
    box-sizing: border-box;
}}
body {{
    margin: 0;
    padding: 32px 16px;
    background: #f3f5f8;
    color: #202938;
    font-family: Arial, sans-serif;
    font-size: 16px;
    line-height: 1.65;
}}
main {{
    max-width: 960px;
    margin: 0 auto;
    padding: clamp(20px, 5vw, 48px);
    background: white;
    border: 1px solid #dfe4eb;
    border-radius: 12px;
}}
.preview-info {{
    padding-bottom: 20px;
    margin-bottom: 28px;
    border-bottom: 1px solid #dfe4eb;
    color: #64748b;
    font-size: 13px;
    overflow-wrap: anywhere;
}}
h1, h2, h3, h4 {{
    line-height: 1.35;
    margin: 1.4em 0 .65em;
    overflow-wrap: anywhere;
}}
h1 {{
    font-size: 30px;
    margin-top: 0;
}}
h2 {{
    font-size: 23px;
}}
h3 {{
    font-size: 19px;
}}
h4 {{
    font-size: 17px;
}}
p {{
    margin: .65em 0;
    overflow-wrap: anywhere;
}}
li {{
    margin: .4em 0;
    overflow-wrap: anywhere;
}}
.original-markers {{
    list-style: none;
    padding-left: 20px;
}}
.list-marker {{
    font-weight: 600;
}}
.image-placeholder {{
    margin: 20px 0;
    padding: 24px;
    border: 2px dashed #aab6c5;
    border-radius: 8px;
    background: #f8fafc;
    color: #64748b;
    text-align: center;
}}
.image-placeholder figcaption {{
    font-weight: 600;
}}
.image-placeholder p {{
    font-size: 14px;
}}
.warnings {{
    margin-top: 32px;
    padding: 16px;
    border: 1px solid #e5c77c;
    background: #fffbeb;
    border-radius: 8px;
    font-size: 14px;
}}
.original-pdf {{
    margin-top: 32px;
    padding: 20px;
    border: 1px solid #dfe4eb;
    border-radius: 8px;
    overflow-wrap: anywhere;
}}
</style>
</head>
<body>
<main>
<div class="preview-info">
    KB-KK / PDF Converter / Development Preview
    <p>Источник: {escape(filename)}</p>
</div>
<article>
{article_html}
</article>
{warning_html}
<div class="original-pdf">
    <strong>Оригинальный PDF</strong>
    <p>{escape(filename)}</p>
    <p>Прикрепление будет подключено при интеграции
       с редактором базы знаний.</p>
</div>
</main>
</body>
</html>
"""
