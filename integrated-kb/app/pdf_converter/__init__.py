"""Structured PDF conversion package."""

from .extractor import extract_document

from .exceptions import (
    PDFConversionError,
    PDFValidationError,
    PDFLimitError,
    PDFExtractionError,
)

__all__ = [
    "extract_document",
    "PDFConversionError",
    "PDFValidationError",
    "PDFLimitError",
    "PDFExtractionError",
]
