"""Internal PDF document data models."""

from dataclasses import dataclass, field


@dataclass(slots=True)
class BoundingBox:
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass(slots=True)
class TextSpan:
    text: str
    bbox: BoundingBox
    font_name: str
    font_size: float
    bold: bool = False
    italic: bool = False
    href: str | None = None


@dataclass(slots=True)
class ImageRegion:
    bbox: BoundingBox
    width: float
    height: float


@dataclass(slots=True)
class PageContent:
    number: int
    width: float
    height: float
    text: str = ""
    spans: list[TextSpan] = field(default_factory=list)
    images: list[ImageRegion] = field(default_factory=list)
    requires_ocr: bool = False


@dataclass(slots=True)
class PDFDocument:
    filename: str
    page_count: int
    title: str = ""
    author: str = ""
    pages: list[PageContent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TextLine:
    page_number: int
    text: str
    bbox: BoundingBox
    spans: list[TextSpan] = field(default_factory=list)
    font_size: float = 0.0
    bold_ratio: float = 0.0
    italic_ratio: float = 0.0


@dataclass(slots=True)
class StructuredLine:
    line: TextLine
    kind: str = "paragraph"
    heading_level: int = 0


@dataclass(slots=True)
class ContentBlock:
    page_number: int
    kind: str
    text: str
    bbox: BoundingBox
    lines: list[StructuredLine] = field(default_factory=list)
    heading_level: int = 0
    font_size: float = 0.0


@dataclass(slots=True)
class ListItem:
    marker: str
    text: str
    source: ContentBlock
    ordinal: int | None = None
    depth: int = 1


@dataclass(slots=True)
class ListBlock:
    page_number: int
    list_type: str
    items: list[ListItem] = field(default_factory=list)
    start: int | None = None
    marker_style: str = ""
    nested_items: list = field(default_factory=list)


@dataclass(slots=True)
class ExcludedLine:
    source: StructuredLine
    reason: str


@dataclass(slots=True)
class HeaderFooterResult:
    lines: list[StructuredLine] = field(default_factory=list)
    excluded: list[ExcludedLine] = field(default_factory=list)


@dataclass(slots=True)
class ReadingOrderResult:
    page_number: int
    mode: str
    lines: list[StructuredLine] = field(default_factory=list)
    column_boundary: float | None = None
    reason: str = ""


@dataclass(slots=True)
class ConversionResult:
    filename: str
    title: str
    page_count: int
    html: str
    warnings: list[str] = field(default_factory=list)
    text_block_count: int = 0
    list_count: int = 0
    image_region_count: int = 0


@dataclass(slots=True)
class TableCell:
    row_index: int
    column_index: int
    text: str
    bbox: BoundingBox | None = None
    missing: bool = False
    source_spans: list[TextSpan] = field(default_factory=list)
    rowspan: int = 1
    colspan: int = 1


@dataclass(slots=True)
class TableRegion:
    page_number: int
    bbox: BoundingBox
    row_count: int
    column_count: int
    cells: list[TableCell] = field(default_factory=list)
    strategy: str = "lines"
    fill_ratio: float = 0.0
    accepted: bool = False
    reason: str = ""


@dataclass(slots=True)
class TableDetectionResult:
    filename: str
    tables: list[TableRegion] = field(default_factory=list)
    rejected: list[TableRegion] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
