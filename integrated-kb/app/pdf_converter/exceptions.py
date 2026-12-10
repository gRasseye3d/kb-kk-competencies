"""PDF conversion exceptions."""


class PDFConversionError(Exception):
    """Base PDF conversion error."""


class PDFValidationError(PDFConversionError):
    """Invalid or unsupported PDF document."""


class PDFLimitError(PDFConversionError):
    """Document exceeds configured limits."""


class PDFExtractionError(PDFConversionError):
    """Failed to extract document content."""
