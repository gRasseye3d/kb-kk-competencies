"""Preserve text and combine adjacent inline formatting."""

from dataclasses import dataclass
from html import escape
from .hyperlinks import validate_href

from .models import ContentBlock, ListItem, TextLine


@dataclass(frozen=True, slots=True)
class InlineRun:
    text: str
    bold: bool = False
    italic: bool = False
    href: str | None = None


def append_run(
    runs: list[InlineRun],
    text: str,
    bold: bool = False,
    italic: bool = False,
    href: str | None = None,
) -> None:
    """Append text, merging identical adjacent styles."""

    if not text:
        return

    if runs:

        previous = runs[-1]

        if (
            previous.bold == bold
            and previous.italic == italic
            and previous.href == href
        ):

            runs[-1] = InlineRun(
                text=previous.text + text,
                bold=bold,
                italic=italic,
                href=href,
            )

            return

    runs.append(
        InlineRun(
            text=text,
            bold=bold,
            italic=italic,
            href=href,
        )
    )


def build_line_runs(
    line: TextLine,
) -> list[InlineRun]:
    """Reconstruct a line without changing its text."""

    if not line.spans:
        return [InlineRun(line.text)]

    runs = []
    previous = None

    for span in line.spans:

        if previous is not None:

            gap = span.bbox.x0 - previous.bbox.x1

            size = max(
                min(
                    previous.font_size,
                    span.font_size,
                ),
                1.0,
            )

            if gap > size * 0.12:

                # A space inherits only the styles shared
                # by the words on both sides.
                append_run(
                    runs,
                    " ",
                    previous.bold and span.bold,
                    previous.italic and span.italic,
                    previous.href
                    if previous.href == span.href
                    else None,
                )

        append_run(
            runs,
            span.text,
            span.bold,
            span.italic,
            span.href,
        )

        previous = span

    reconstructed = "".join(
        run.text for run in runs
    )

    if reconstructed != line.text:

        # Text preservation takes priority over styling.
        return [InlineRun(line.text)]

    return runs


def render_runs(
    runs: list[InlineRun],
) -> str:
    """Render safe formatting and contiguous hyperlinks."""

    parts = []
    active_href = None

    for run in runs:

        if not run.text:
            continue

        href = validate_href(run.href)

        if href != active_href:

            if active_href is not None:
                parts.append("</a>")

            if href is not None:
                parts.append(
                    '<a href="'
                    + escape(href, quote=True)
                    + '">'
                )

            active_href = href

        text = escape(run.text)

        if run.bold:
            text = f"<strong>{text}</strong>"

        if run.italic:
            text = f"<em>{text}</em>"

        parts.append(text)

    if active_href is not None:
        parts.append("</a>")

    return "".join(parts)


def slice_runs(
    runs: list[InlineRun],
    start: int,
    end: int,
) -> list[InlineRun]:
    """Extract a text range while preserving its styles."""

    total = sum(len(run.text) for run in runs)

    if not 0 <= start <= end <= total:
        raise ValueError("Invalid inline text range")

    result = []
    offset = 0

    for run in runs:

        next_offset = offset + len(run.text)

        left = max(start, offset)
        right = min(end, next_offset)

        if left < right:

            append_run(
                result,
                run.text[
                    left - offset:right - offset
                ],
                run.bold,
                run.italic,
                run.href,
            )

        offset = next_offset

        if offset >= end:
            break

    return result


def build_block_runs(
    block: ContentBlock,
) -> list[InlineRun]:
    """Combine formatted lines without changing source text."""

    if not block.lines:
        return [InlineRun(block.text)]

    runs = []

    for item in block.lines:

        line = item.line
        text = line.text

        if not text.strip():
            continue

        line_runs = build_line_runs(line)

        # Match the existing paragraph reconstruction:
        # trim line boundaries and join with one space.
        start = len(text) - len(text.lstrip())
        end = len(text.rstrip())

        line_runs = slice_runs(
            line_runs,
            start,
            end,
        )

        if not line_runs:
            continue

        if runs:

            previous = runs[-1]
            current = line_runs[0]

            append_run(
                runs,
                " ",
                previous.bold and current.bold,
                previous.italic and current.italic,
                previous.href
                if previous.href == current.href
                else None,
            )

        for run in line_runs:

            append_run(
                runs,
                run.text,
                run.bold,
                run.italic,
                run.href,
            )

    reconstructed = "".join(
        run.text for run in runs
    )

    if reconstructed != block.text:
        return [InlineRun(block.text)]

    return runs


def render_list_item_text(
    item: ListItem,
) -> str:
    """Preserve item styles after removing its source marker."""

    original = item.source.text

    if not item.marker or not item.text:
        return escape(item.text)

    start = len(original) - len(original.lstrip())

    if not original.startswith(item.marker, start):
        return escape(item.text)

    start += len(item.marker)

    if start >= len(original):
        return escape(item.text)

    if not original[start].isspace():
        return escape(item.text)

    while start < len(original) and original[start].isspace():
        start += 1

    end = len(original.rstrip())

    if start > end:
        return escape(item.text)

    # Do not infer styles when the source item differs.
    if original[start:end] != item.text:
        return escape(item.text)

    runs = build_block_runs(item.source)

    if "".join(run.text for run in runs) != original:
        return escape(item.text)

    selected = slice_runs(runs, start, end)

    if "".join(run.text for run in selected) != item.text:
        return escape(item.text)

    return render_runs(selected)
