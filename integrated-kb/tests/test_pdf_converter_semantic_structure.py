"""Regression tests for semantic PDF text reconstruction."""

import unittest

from app.pdf_converter.models import (
    BoundingBox,
    TextLine,
    StructuredLine,
    ImageRegion,
)

from app.pdf_converter.structure import (
    classify_lines,
    detect_contents_entries,
    is_heading_candidate,
)

from app.pdf_converter.paragraphs import (
    reconstruct_blocks,
)

from app.pdf_converter.html_builder import (
    render_content_block,
)


def make_line(
    text,
    top=100,
    size=10,
    x0=40,
    x1=500,
    page=1,
    bold=0.0,
    italic=0.0,
):
    return TextLine(
        page_number=page,
        text=text,
        bbox=BoundingBox(
            x0, top, x1, top + size
        ),
        font_size=size,
        bold_ratio=bold,
        italic_ratio=italic,
    )


def paragraph(text, **kwargs):
    return StructuredLine(
        line=make_line(text, **kwargs),
        kind="paragraph",
        heading_level=0,
    )


def heading(text, level=2, **kwargs):
    kwargs.setdefault("size", 14)

    return StructuredLine(
        line=make_line(text, **kwargs),
        kind="heading",
        heading_level=level,
    )


def body_lines():
    return [
        make_line(
            "Подробное описание порядка работы "
            "пользователя с программой.",
            top=40,
            page=2,
        ),
        make_line(
            "Дополнительная информация о настройках "
            "и возможностях системы.",
            top=70,
            page=2,
        ),
        make_line(
            "Описание основных функций "
            "и последовательности действий.",
            top=100,
            page=2,
        ),
    ]


def contents_document(
    entries=None,
    label="Оглавление",
):
    if entries is None:
        entries = [
            "1. Введение 2",
            "2. Установка 4",
            "3. Настройка 7",
            "4. Работа 9",
        ]

    lines = [
        make_line(
            "Руководство пользователя",
            top=20,
            size=20,
        ),
        make_line(
            label,
            top=70,
            size=16,
        ),
    ]

    lines.extend(
        make_line(
            text,
            top=110 + index * 20,
            size=14,
        )
        for index, text in enumerate(entries)
    )

    lines.extend(body_lines())

    return lines


class HeadingDetectionTests(unittest.TestCase):

    def test_heading_candidates(self):
        cases = [
            ("Ordinary heading", 14, 0.0, True),
            ("1. Установка", 14, 0.0, True),
            (
                "Это длинное законченное предложение "
                "с описанием работы программы.",
                14, 0.0, False,
            ),
            ("• Первый пункт", 14, 0.0, False),
            ("Введение ........ 2", 14, 0.0, False),
            ("Настройка.", 14, 0.0, True),
            (
                "Это длинное законченное предложение "
                "с описанием работы программы.",
                20, 0.0, True,
            ),
            (
                "Это длинное законченное предложение "
                "с описанием работы программы.",
                14, 1.0, True,
            ),
            ("Обычный текст", 10, 0.0, False),
            ("", 14, 0.0, False),
            ("12345", 14, 0.0, False),
        ]

        for text, size, bold, expected in cases:
            with self.subTest(text=text, size=size):
                line = make_line(
                    text,
                    size=size,
                    bold=bold,
                )

                self.assertEqual(
                    is_heading_candidate(line, 10),
                    expected,
                )

    def test_fractional_title_font_size(self):
        lines = [
            make_line(
                "Руководство пользователя",
                top=20,
                size=19.96,
            ),
            *body_lines(),
        ]

        classified = classify_lines(lines)

        self.assertEqual(
            classified[0].heading_level,
            1,
        )

    def test_source_line_identity(self):
        lines = contents_document()

        classified = classify_lines(lines)

        self.assertEqual(
            len(classified),
            len(lines),
        )

        for original, restored in zip(
            lines, classified
        ):
            self.assertIs(
                original,
                restored.line,
            )


class ContentsDetectionTests(unittest.TestCase):

    def test_numbered_contents(self):
        lines = contents_document()

        self.assertEqual(
            detect_contents_entries(lines),
            {id(line) for line in lines[2:6]},
        )

        classified = classify_lines(lines)

        self.assertEqual(
            sum(
                item.kind == "heading"
                for item in classified
            ),
            2,
        )

        self.assertEqual(
            classified[0].heading_level,
            1,
        )

        self.assertEqual(
            classified[1].heading_level,
            2,
        )

        self.assertTrue(
            all(
                item.kind == "paragraph"
                for item in classified[2:6]
            )
        )

    def test_supported_labels(self):
        for label in (
            "Содержание",
            "ОГЛАВЛЕНИЕ:",
            "Table of contents",
            "Contents",
        ):
            with self.subTest(label=label):
                lines = contents_document(
                    label=label
                )

                self.assertEqual(
                    len(
                        detect_contents_entries(lines)
                    ),
                    4,
                )

    def test_ordinary_heading_not_contents(self):
        for label in (
            "Содержание документа",
            "Настройка программы",
        ):
            with self.subTest(label=label):
                self.assertFalse(
                    detect_contents_entries(
                        contents_document(
                            label=label
                        )
                    )
                )

    def test_invalid_sequences(self):
        cases = [
            [
                "1. Введение 2",
                "2. Установка 4",
            ],
            [
                "1. Введение 2",
                "3. Установка 4",
                "5. Настройка 7",
            ],
            [
                "1. Введение 8",
                "2. Установка 4",
                "3. Настройка 2",
            ],
            [
                "1. Установка",
                "2. Настройка",
                "3. Использование",
            ],
        ]

        for entries in cases:
            with self.subTest(entries=entries):
                self.assertFalse(
                    detect_contents_entries(
                        contents_document(entries)
                    )
                )

    def test_repeated_page_numbers(self):
        lines = contents_document([
            "1. Введение 2",
            "2. Установка 2",
            "3. Настройка 3",
        ])

        self.assertEqual(
            len(detect_contents_entries(lines)),
            3,
        )

    def test_page_boundary(self):
        lines = contents_document()
        lines[3].page_number = 2

        self.assertFalse(
            detect_contents_entries(lines)
        )

    def test_vertical_gap(self):
        lines = contents_document()

        lines[3].bbox = BoundingBox(
            40, 300, 340, 314
        )

        self.assertFalse(
            detect_contents_entries(lines)
        )

    def test_indentation(self):
        lines = contents_document()

        lines[3].bbox = BoundingBox(
            120, 130, 420, 144
        )

        self.assertFalse(
            detect_contents_entries(lines)
        )

    def test_dot_leaders(self):
        lines = contents_document([
            "1. Введение ........ 2",
            "2. Установка ........ 4",
            "3. Настройка ........ 7",
        ])

        self.assertEqual(
            sum(
                item.kind == "heading"
                for item in classify_lines(lines)
            ),
            2,
        )

    def test_version_heading_preserved(self):
        lines = [
            make_line(
                "Руководство пользователя",
                top=20,
                size=20,
            ),
            make_line(
                "Обновление до версии 2",
                top=80,
                size=14,
            ),
            *body_lines(),
        ]

        self.assertEqual(
            classify_lines(lines)[1].heading_level,
            2,
        )


class BlockReconstructionTests(unittest.TestCase):

    def assert_blocks(
        self,
        lines,
        expected,
        images=None,
    ):
        blocks = reconstruct_blocks(
            lines,
            images,
        )

        self.assertEqual(
            len(blocks),
            expected,
        )

        restored = [
            line
            for block in blocks
            for line in block.lines
        ]

        self.assertEqual(
            len(restored),
            len(lines),
        )

        for original, recovered in zip(
            lines, restored
        ):
            self.assertIs(
                original,
                recovered,
            )

        self.assertEqual(
            " ".join(
                block.text
                for block in blocks
            ),
            " ".join(
                item.line.text.strip()
                for item in lines
            ),
        )

        return blocks

    def test_multiline_headings(self):
        for level in (1, 2, 3, 4):
            with self.subTest(level=level):
                lines = [
                    heading(
                        "Настройка параметров",
                        level=level,
                        top=100,
                    ),
                    heading(
                        "учётной записи",
                        level=level,
                        top=118,
                    ),
                ]

                blocks = self.assert_blocks(
                    lines, 1
                )

                self.assertEqual(
                    render_content_block(blocks[0]),
                    f"<h{level}>"
                    "Настройка параметров "
                    "учётной записи"
                    f"</h{level}>",
                )

    def test_three_line_heading(self):
        self.assert_blocks([
            heading(
                "Порядок настройки",
                top=100,
            ),
            heading(
                "дополнительных параметров",
                top=118,
            ),
            heading(
                "учётной записи",
                top=136,
            ),
        ], 1)

    def test_numbered_heading_continuation(self):
        self.assert_blocks([
            heading(
                "1. Настройка параметров",
                top=100,
            ),
            heading(
                "учётной записи",
                top=118,
            ),
        ], 1)

    def test_independent_headings(self):
        cases = [
            [
                heading("1. Установка", top=100),
                heading("2. Настройка", top=118),
            ],
            [
                heading("Установка", top=100),
                heading("Настройка", top=118),
            ],
            [
                heading(
                    "Установка программы",
                    top=100,
                ),
                heading(
                    "Настройка программы",
                    top=118,
                ),
            ],
            [
                heading(
                    "Настройка завершена.",
                    top=100,
                ),
                heading(
                    "следующий этап",
                    top=118,
                ),
            ],
        ]

        for lines in cases:
            with self.subTest(
                text=lines[0].line.text
            ):
                self.assert_blocks(lines, 2)

    def test_heading_boundaries(self):
        variations = [
            {"level": 3},
            {"page": 2},
            {"top": 180},
            {"x0": 100},
            {"size": 10},
            {"bold": 1.0},
            {"italic": 1.0},
        ]

        for variation in variations:
            with self.subTest(
                variation=variation
            ):
                options = {"top": 118}
                options.update(variation)

                self.assert_blocks([
                    heading(
                        "Настройка параметров",
                        top=100,
                    ),
                    heading(
                        "учётной записи",
                        **options,
                    ),
                ], 2)

    def test_paragraph_between_headings(self):
        self.assert_blocks([
            heading(
                "Настройка параметров",
                top=100,
            ),
            paragraph(
                "Обычный текст.",
                top=125,
            ),
            heading(
                "учётной записи",
                top=150,
            ),
        ], 3)

    def test_wrapped_paragraph(self):
        self.assert_blocks([
            paragraph(
                "Для настройки программы необходимо",
                top=100,
            ),
            paragraph(
                "открыть главное меню приложения.",
                top=113,
                x1=280,
            ),
        ], 1)

    def test_three_line_paragraph(self):
        self.assert_blocks([
            paragraph(
                "Для работы с документами необходимо",
                top=100,
            ),
            paragraph(
                "выбрать соответствующий раздел",
                top=113,
            ),
            paragraph(
                "в главном меню программы.",
                top=126,
                x1=260,
            ),
        ], 1)

    def test_independent_instructions(self):
        self.assert_blocks([
            paragraph(
                "Нажмите кнопку настройки.",
                top=100,
                x1=220,
            ),
            paragraph(
                "Выберите нужный раздел.",
                top=113,
                x1=210,
            ),
            paragraph(
                "Сохраните изменения.",
                top=126,
                x1=190,
            ),
        ], 3)

    def test_english_instructions(self):
        self.assert_blocks([
            paragraph(
                "Open the settings.",
                top=100,
                x1=160,
            ),
            paragraph(
                "Select the required option.",
                top=113,
                x1=200,
            ),
        ], 2)

    def test_multiple_sentences(self):
        self.assert_blocks([
            paragraph(
                "Программа поддерживает импорт файлов.",
                top=100,
            ),
            paragraph(
                "Для этого предусмотрен отдельный раздел.",
                top=113,
            ),
        ], 1)

    def test_first_line_indentation(self):
        self.assert_blocks([
            paragraph(
                "Первый абзац содержит описание",
                top=100,
                x0=60,
            ),
            paragraph(
                "основных возможностей программы.",
                top=113,
                x0=40,
                x1=290,
            ),
        ], 1)

    def test_new_indented_paragraph(self):
        self.assert_blocks([
            paragraph(
                "Описание первого действия.",
                top=100,
                x1=260,
            ),
            paragraph(
                "Описание второго действия.",
                top=113,
                x0=60,
            ),
        ], 2)

    def test_list_continuation(self):
        for marker in ("1.", "•"):
            with self.subTest(marker=marker):
                self.assert_blocks([
                    paragraph(
                        f"{marker} Откройте "
                        "соответствующий раздел",
                        top=100,
                    ),
                    paragraph(
                        "в главном меню приложения.",
                        top=113,
                        x0=55,
                    ),
                ], 1)

    def test_independent_list_items(self):
        for first, second in (
            ("1. Первый пункт", "2. Второй пункт"),
            ("• Первый пункт", "• Второй пункт"),
        ):
            with self.subTest(first=first):
                self.assert_blocks([
                    paragraph(first, top=100),
                    paragraph(second, top=113),
                ], 2)

    def test_paragraph_boundaries(self):
        variations = [
            {"top": 140},
            {"page": 2},
            {"size": 14},
            {"top": 100},
            {"x0": 310, "x1": 550},
        ]

        for variation in variations:
            with self.subTest(
                variation=variation
            ):
                options = {"top": 113}
                options.update(variation)

                self.assert_blocks([
                    paragraph(
                        "Первый текстовый блок",
                        top=100,
                        x1=250,
                    ),
                    paragraph(
                        "второй текстовый блок",
                        **options,
                    ),
                ], 2)

    def test_excessive_indentation(self):
        self.assert_blocks([
            paragraph(
                "Описание основных функций",
                top=100,
                x0=100,
            ),
            paragraph(
                "программы и её возможностей.",
                top=113,
                x0=40,
            ),
        ], 2)

    def test_completed_indented_sentence(self):
        self.assert_blocks([
            paragraph(
                "Настройка программы завершена.",
                top=100,
                x0=60,
            ),
            paragraph(
                "следующий текстовый блок",
                top=113,
                x0=40,
            ),
        ], 2)

    def test_no_horizontal_overlap(self):
        self.assert_blocks([
            paragraph(
                "Первый блок",
                top=100,
                x0=40,
                x1=48,
            ),
            paragraph(
                "второй блок",
                top=113,
                x0=55,
                x1=70,
            ),
        ], 2)

    def test_image_between_paragraphs(self):
        self.assert_blocks([
            paragraph(
                "Описание первого действия",
                top=100,
            ),
            paragraph(
                "описание следующего действия",
                top=116,
            ),
        ], 2, {
            1: [
                ImageRegion(
                    bbox=BoundingBox(
                        40, 111, 300, 115
                    ),
                    width=260,
                    height=4,
                )
            ]
        })

    def test_image_between_headings(self):
        self.assert_blocks([
            heading(
                "Настройка параметров",
                top=100,
            ),
            heading(
                "учётной записи",
                top=118,
            ),
        ], 2, {
            1: [
                ImageRegion(
                    bbox=BoundingBox(
                        40, 115, 300, 117
                    ),
                    width=260,
                    height=2,
                )
            ]
        })

    def test_visible_hyphen_preserved(self):
        blocks = self.assert_blocks([
            paragraph(
                "Для работы используется веб-",
                top=100,
            ),
            paragraph(
                "приложение.",
                top=113,
            ),
        ], 1)

        self.assertIn(
            "веб-",
            blocks[0].text,
        )

    def test_html_escaping(self):
        blocks = self.assert_blocks([
            paragraph(
                "<script>alert(1)</script>",
                top=100,
            ),
        ], 1)

        html = render_content_block(blocks[0])

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()
