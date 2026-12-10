"""Regression tests for structured Tesseract OCR."""

import subprocess
import tempfile
import unittest

from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from difflib import SequenceMatcher

from PIL import Image, ImageDraw, ImageFont

from app.pdf_converter.exceptions import (
    PDFLimitError,
)

from app.pdf_converter.ocr_preprocessor import (
    PreparedOCRPage,
    OCRPreprocessResult,
    calculate_checksum,
)

from app.pdf_converter.ocr_recognizer import (
    TSV_FIELDS,
    OCRRecognitionError,
    parse_tsv,
    reconstruct_plain_text,
    recognize_page,
    recognize_ocr_pages,
    validate_language,
)


MODULE = "app.pdf_converter.ocr_recognizer"

HEADER = "\t".join(TSV_FIELDS)


def make_row(
    text="Hello",
    confidence=95.5,
    block=1,
    paragraph=1,
    line=1,
    word=1,
    left=10,
    top=20,
    width=30,
    height=15,
    page=1,
    level=5,
):

    return "\t".join(
        str(value)
        for value in (
            level,
            page,
            block,
            paragraph,
            line,
            word,
            left,
            top,
            width,
            height,
            confidence,
            text,
        )
    )


def make_tsv(*rows):

    return HEADER + "\n" + "\n".join(rows) + "\n"


def make_process(
    data=None,
    returncode=0,
):

    if data is None:

        data = make_tsv(
            make_row()
        ).encode("utf-8")

    return subprocess.CompletedProcess(
        args=["tesseract"],
        returncode=returncode,
        stdout=data,
        stderr=b"",
    )


class OCRRecognizerTests(unittest.TestCase):

    def setUp(self):

        self.temporary = (
            tempfile.TemporaryDirectory()
        )

        self.addCleanup(
            self.temporary.cleanup
        )

        self.root = Path(
            self.temporary.name
        )

        self.page = self.make_page(1)

        self.preprocessing = OCRPreprocessResult(
            filename="source.pdf",
            mode="grayscale",
            pages=[self.page],
            total_pixels=10000,
            total_bytes=self.page.byte_size,
        )

    def make_page(self, number):

        filename = (
            f"page-{number:04d}.png"
        )

        path = self.root / filename

        with Image.new(
            "L",
            (100, 100),
            255,
        ) as image:

            image.save(
                path,
                format="PNG",
                dpi=(300, 300),
            )

        checksum = calculate_checksum(path)

        return PreparedOCRPage(
            page_number=number,
            filename=filename,
            width=100,
            height=100,
            page_width=24,
            page_height=24,
            dpi=300,
            scale=300 / 72,
            mode="grayscale",
            byte_size=path.stat().st_size,
            checksum_sha256=checksum,
            source_checksum_sha256=checksum,
        )

    def parse(self, *rows):

        return parse_tsv(
            make_tsv(*rows),
            self.page,
        )

    def test_supported_languages(self):

        for language in (
            "rus",
            "eng",
            "rus+eng",
            "eng+rus",
        ):

            with self.subTest(language=language):

                validate_language(language)

    def test_invalid_language(self):

        with self.assertRaises(ValueError):

            validate_language("unsupported")

    def test_parse_single_word(self):

        words = self.parse(
            make_row()
        )

        self.assertEqual(len(words), 1)

        self.assertEqual(
            words[0].text,
            "Hello",
        )

        self.assertEqual(
            words[0].confidence,
            95.5,
        )

    def test_parse_cyrillic(self):

        words = self.parse(
            make_row(
                text="Инструкция"
            )
        )

        self.assertEqual(
            words[0].text,
            "Инструкция",
        )

    def test_pixel_coordinates(self):

        word = self.parse(
            make_row()
        )[0]

        self.assertEqual(
            (
                word.pixel_bbox.x0,
                word.pixel_bbox.top,
                word.pixel_bbox.x1,
                word.pixel_bbox.bottom,
            ),
            (10, 20, 40, 35),
        )

    def test_pdf_coordinates(self):

        word = self.parse(
            make_row()
        )[0]

        for actual, expected in zip(
            (
                word.bbox.x0,
                word.bbox.top,
                word.bbox.x1,
                word.bbox.bottom,
            ),
            (2.4, 4.8, 9.6, 8.4),
        ):

            self.assertAlmostEqual(
                actual,
                expected,
            )

    def test_original_page_number(self):

        page = replace(
            self.page,
            page_number=7,
        )

        words = parse_tsv(
            make_tsv(make_row()),
            page,
        )

        self.assertEqual(
            words[0].page_number,
            7,
        )

    def test_skip_non_word_rows(self):

        words = self.parse(
            make_row(
                level=1,
                confidence=-1,
                text="",
            ),
            make_row(),
        )

        self.assertEqual(len(words), 1)

    def test_skip_empty_words(self):

        words = self.parse(
            make_row(text="   ")
        )

        self.assertEqual(words, [])

    def test_invalid_header(self):

        with self.assertRaises(
            OCRRecognitionError
        ):

            parse_tsv(
                "invalid\theader\n",
                self.page,
            )

    def test_malformed_row(self):

        for row in (
            "5\t1",
            make_row() + "\textra",
        ):

            with self.subTest(row=row):

                with self.assertRaises(
                    OCRRecognitionError
                ):

                    self.parse(row)

    def test_invalid_level(self):

        with self.assertRaises(
            OCRRecognitionError
        ):

            self.parse(
                make_row(level=6)
            )

    def test_invalid_tsv_page(self):

        with self.assertRaises(
            OCRRecognitionError
        ):

            self.parse(
                make_row(page=2)
            )

    def test_invalid_word_identifiers(self):

        for values in (
            {"block": 0},
            {"paragraph": 0},
            {"line": -1},
            {"word": 0},
        ):

            with self.subTest(values=values):

                with self.assertRaises(
                    OCRRecognitionError
                ):

                    self.parse(
                        make_row(**values)
                    )

    def test_duplicate_word_identifier(self):

        with self.assertRaises(
            OCRRecognitionError
        ):

            self.parse(
                make_row(),
                make_row(text="Duplicate"),
            )

    def test_invalid_confidence(self):

        for value in (
            -1,
            101,
            "nan",
            "inf",
            "invalid",
        ):

            with self.subTest(value=value):

                with self.assertRaises(
                    OCRRecognitionError
                ):

                    self.parse(
                        make_row(
                            confidence=value
                        )
                    )

    def test_invalid_coordinates(self):

        for values in (
            {"left": -1},
            {"top": -1},
            {"width": 0},
            {"height": 0},
            {"left": 90, "width": 20},
            {"top": 90, "height": 20},
        ):

            with self.subTest(values=values):

                with self.assertRaises(
                    OCRRecognitionError
                ):

                    self.parse(
                        make_row(**values)
                    )

    def test_word_limit(self):

        with self.assertRaises(PDFLimitError):

            parse_tsv(
                make_tsv(
                    make_row(word=1),
                    make_row(word=2),
                ),
                self.page,
                max_words=1,
            )

    def test_invalid_page_geometry(self):

        for values in (
            {"dpi": 0},
            {"scale": -1},
            {"page_width": 0},
            {"page_height": float("inf")},
            {"width": 200},
        ):

            with self.subTest(values=values):

                with self.assertRaises(
                    ValueError
                ):

                    parse_tsv(
                        make_tsv(make_row()),
                        replace(
                            self.page,
                            **values,
                        ),
                    )

    def test_plain_text_reconstruction(self):

        words = self.parse(
            make_row(
                text="First",
                word=1,
            ),
            make_row(
                text="line",
                word=2,
            ),
            make_row(
                text="Second line",
                line=2,
            ),
            make_row(
                text="New paragraph",
                paragraph=2,
            ),
            make_row(
                text="New block",
                block=2,
            ),
        )

        self.assertEqual(
            reconstruct_plain_text(words),
            "First line\n"
            "Second line\n\n"
            "New paragraph\n\n"
            "New block",
        )

    def test_empty_plain_text(self):

        self.assertEqual(
            reconstruct_plain_text([]),
            "",
        )

    def test_recognition_command(self):

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ) as runner:

            result = recognize_page(
                self.page,
                self.root,
            )

        self.assertEqual(
            result.text,
            "Hello",
        )

        command = runner.call_args.args[0]
        options = runner.call_args.kwargs

        self.assertEqual(
            command[0],
            "/usr/bin/tesseract",
        )

        self.assertEqual(
            command[-1],
            "tsv",
        )

        self.assertIn(
            "rus+eng",
            command,
        )

        self.assertEqual(
            options["timeout"],
            30,
        )

        self.assertEqual(
            options["env"]["OMP_THREAD_LIMIT"],
            "1",
        )

    def test_confidence_statistics(self):

        data = make_tsv(
            make_row(
                text="First",
                confidence=95,
                word=1,
            ),
            make_row(
                text="Second",
                confidence=45,
                word=2,
            ),
        ).encode("utf-8")

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(data),
        ):

            result = recognize_page(
                self.page,
                self.root,
            )

        self.assertAlmostEqual(
            result.mean_confidence,
            70,
        )

        self.assertEqual(
            result.low_confidence_words,
            1,
        )

        self.assertTrue(result.warnings)

    def test_no_recognized_text(self):

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(
                make_tsv().encode("utf-8")
            ),
        ):

            result = recognize_page(
                self.page,
                self.root,
            )

        self.assertEqual(result.words, [])
        self.assertEqual(result.text, "")
        self.assertEqual(
            result.mean_confidence,
            0,
        )

        self.assertTrue(result.warnings)

    def test_tesseract_timeout(self):

        with patch(
            MODULE + ".subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd=["tesseract"],
                timeout=30,
            ),
        ):

            with self.assertRaises(
                OCRRecognitionError
            ):

                recognize_page(
                    self.page,
                    self.root,
                )

    def test_tesseract_start_failure(self):

        with patch(
            MODULE + ".subprocess.run",
            side_effect=FileNotFoundError,
        ):

            with self.assertRaises(
                OCRRecognitionError
            ):

                recognize_page(
                    self.page,
                    self.root,
                )

    def test_tesseract_exit_failure(self):

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(
                returncode=1
            ),
        ):

            with self.assertRaises(
                OCRRecognitionError
            ):

                recognize_page(
                    self.page,
                    self.root,
                )

    def test_invalid_output_encoding(self):

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(
                data=b"\xff\xfe"
            ),
        ):

            with self.assertRaises(
                OCRRecognitionError
            ):

                recognize_page(
                    self.page,
                    self.root,
                )

    def test_tsv_byte_limit(self):

        with patch(
            MODULE + ".MAX_TSV_BYTES",
            10,
        ), patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                recognize_page(
                    self.page,
                    self.root,
                )

    def test_invalid_filename(self):

        with self.assertRaises(ValueError):

            recognize_page(
                replace(
                    self.page,
                    filename="../outside.png",
                ),
                self.root,
            )

    def test_checksum_mismatch(self):

        with self.assertRaises(ValueError):

            recognize_page(
                replace(
                    self.page,
                    checksum_sha256="0" * 64,
                ),
                self.root,
            )

    def test_symlink_rejected(self):

        source = (
            self.root / self.page.filename
        )

        target = self.root / "target.png"

        source.rename(target)
        source.symlink_to(target)

        with self.assertRaises(ValueError):

            recognize_page(
                self.page,
                self.root,
            )

    def test_source_image_preserved(self):

        path = self.root / self.page.filename

        original = path.read_bytes()

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            recognize_page(
                self.page,
                self.root,
            )

        self.assertEqual(
            path.read_bytes(),
            original,
        )

    def test_empty_document(self):

        self.preprocessing.pages.clear()

        with patch(
            MODULE + ".subprocess.run",
        ) as runner:

            result = recognize_ocr_pages(
                self.preprocessing,
                self.root,
            )

        runner.assert_not_called()

        self.assertEqual(result.pages, [])
        self.assertEqual(result.total_words, 0)

    def test_document_page_order(self):

        self.preprocessing.pages.append(
            self.make_page(3)
        )

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            result = recognize_ocr_pages(
                self.preprocessing,
                self.root,
            )

        self.assertEqual(
            [
                page.page_number
                for page in result.pages
            ],
            [1, 3],
        )

        self.assertEqual(
            result.total_words,
            2,
        )

    def test_duplicate_document_page(self):

        self.preprocessing.pages.append(
            self.page
        )

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            with self.assertRaises(ValueError):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_document_page_limit(self):

        with patch(
            MODULE + ".MAX_OCR_PAGES",
            0,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_document_pixel_limit(self):

        with patch(
            MODULE + ".MAX_TOTAL_PIXELS",
            100,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_document_byte_limit(self):

        with patch(
            MODULE + ".MAX_TOTAL_BYTES",
            1,
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_document_word_limit(self):

        self.preprocessing.pages.append(
            self.make_page(2)
        )

        with patch(
            MODULE + ".MAX_TOTAL_WORDS",
            1,
        ), patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            with self.assertRaises(
                PDFLimitError
            ):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_document_timeout(self):

        with patch(
            MODULE + ".TOTAL_TIMEOUT",
            0,
        ):

            with self.assertRaises(
                OCRRecognitionError
            ):

                recognize_ocr_pages(
                    self.preprocessing,
                    self.root,
                )

    def test_warning_preservation(self):

        self.preprocessing.warnings.append(
            "Reduced resolution"
        )

        with patch(
            MODULE + ".subprocess.run",
            return_value=make_process(),
        ):

            result = recognize_ocr_pages(
                self.preprocessing,
                self.root,
            )

        self.assertIn(
            "Reduced resolution",
            result.warnings,
        )

        self.assertIsNot(
            result.warnings,
            self.preprocessing.warnings,
        )

    def test_actual_tesseract_recognition(self):

        path = (
            self.root / self.page.filename
        )

        font_path = Path(
            "/usr/share/fonts/truetype/"
            "dejavu/DejaVuSans.ttf"
        )

        self.assertTrue(font_path.is_file())

        font = ImageFont.truetype(
            str(font_path),
            size=52,
        )

        expected = (
            "Инструкция пользователя\n"
            "PDF to HTML conversion\n"
            "Версия программы 2.0"
        )

        with Image.new(
            "L",
            (1600, 650),
            255,
        ) as image:

            draw = ImageDraw.Draw(image)

            draw.multiline_text(
                (80, 80),
                expected,
                font=font,
                fill=0,
                spacing=35,
            )

            image.save(
                path,
                format="PNG",
                dpi=(300, 300),
            )

        checksum = calculate_checksum(path)

        page = replace(
            self.page,
            width=1600,
            height=650,
            page_width=384,
            page_height=156,
            byte_size=path.stat().st_size,
            checksum_sha256=checksum,
            source_checksum_sha256=checksum,
        )

        result = recognize_page(
            page,
            self.root,
            language="rus+eng",
        )

        similarity = SequenceMatcher(
            None,
            " ".join(expected.split()),
            " ".join(result.text.split()),
            autojunk=False,
        ).ratio()

        self.assertGreaterEqual(
            similarity,
            0.90,
        )

        self.assertTrue(result.words)

        self.assertEqual(
            calculate_checksum(path),
            checksum,
        )


if __name__ == "__main__":
    unittest.main()
