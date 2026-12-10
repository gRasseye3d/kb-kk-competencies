import unittest

from app.pdf_converter.article_builder import ArticleBlock
from app.pdf_converter.image_optimizer import ImagePlacement
from app.pdf_converter.models import BoundingBox, ContentBlock

from app.pdf_converter.image_captions import (
    detect_image_captions,
    is_explicit_caption,
)


def image(
    top=100, bottom=200,
    x0=50, x1=350, page=1,
):
    box = BoundingBox(x0, top, x1, bottom)

    return ArticleBlock(
        page_number=page,
        kind="image",
        bbox=box,
        content=ImagePlacement(
            page_number=page,
            image_number=1,
            bbox=box,
            asset_filename="a" * 64 + ".png",
            width=600,
            height=200,
        ),
    )


def paragraph(
    text="Рисунок 1 — Настройки",
    top=208, bottom=218,
    x0=50, x1=300, page=1,
):
    box = BoundingBox(x0, top, x1, bottom)

    return ArticleBlock(
        page_number=page,
        kind="paragraph",
        bbox=box,
        content=ContentBlock(
            page_number=page,
            kind="paragraph",
            text=text,
            bbox=box,
        ),
    )


class ImageCaptionTests(unittest.TestCase):

    def test_russian_caption(self):
        self.assertTrue(is_explicit_caption(
            "Рисунок 1 — Настройки"
        ))

    def test_russian_short_caption(self):
        self.assertTrue(is_explicit_caption(
            "Рис. 2. Настройки"
        ))

    def test_english_caption(self):
        self.assertTrue(is_explicit_caption(
            "Figure 3: Settings"
        ))

    def test_english_short_caption(self):
        self.assertTrue(is_explicit_caption(
            "Fig. 4 — Settings"
        ))

    def test_nested_number(self):
        self.assertTrue(is_explicit_caption(
            "Рисунок 2.1 — Настройки"
        ))

    def test_number_only(self):
        self.assertTrue(is_explicit_caption(
            "Рисунок 1"
        ))

    def test_regular_instruction(self):
        self.assertFalse(is_explicit_caption(
            "Выбираем установку на сервер:"
        ))

    def test_reference_sentence(self):
        self.assertFalse(is_explicit_caption(
            "Рисунок 1 показывает настройки."
        ))

    def test_missing_number(self):
        self.assertFalse(is_explicit_caption(
            "Рисунок — Настройки"
        ))

    def test_long_caption(self):
        self.assertFalse(is_explicit_caption(
            "Рисунок 1 — " + "x" * 301
        ))

    def test_caption_below(self):
        result = detect_image_captions([
            image(), paragraph()
        ])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].position, "below")
        self.assertEqual(result[0].gap, 8)
        self.assertEqual(result[0].image_index, 0)
        self.assertEqual(result[0].caption_index, 1)

    def test_caption_above(self):
        result = detect_image_captions([
            paragraph(top=80, bottom=90),
            image(),
        ])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].position, "above")

    def test_distant_caption(self):
        self.assertEqual(
            detect_image_captions([
                image(),
                paragraph(top=230, bottom=240),
            ]),
            [],
        )

    def test_different_page(self):
        self.assertEqual(
            detect_image_captions([
                image(), paragraph(page=2)
            ]),
            [],
        )

    def test_small_icon(self):
        self.assertEqual(
            detect_image_captions([
                image(top=188, bottom=200, x1=62),
                paragraph(),
            ]),
            [],
        )

    def test_horizontal_mismatch(self):
        self.assertEqual(
            detect_image_captions([
                image(),
                paragraph(x0=400, x1=500),
            ]),
            [],
        )

    def test_vertical_overlap(self):
        self.assertEqual(
            detect_image_captions([
                image(),
                paragraph(top=195, bottom=205),
            ]),
            [],
        )

    def test_intervening_paragraph(self):
        self.assertEqual(
            detect_image_captions([
                image(),
                paragraph(
                    text="Instruction",
                    top=201, bottom=205,
                ),
                paragraph(),
            ]),
            [],
        )

    def test_ambiguous_caption(self):
        self.assertEqual(
            detect_image_captions([
                image(),
                paragraph(),
                image(top=225, bottom=325),
            ]),
            [],
        )

    def test_two_captions_for_one_image(self):
        self.assertEqual(
            detect_image_captions([
                paragraph(top=80, bottom=90),
                image(),
                paragraph(),
            ]),
            [],
        )

    def test_invalid_geometry(self):
        self.assertEqual(
            detect_image_captions([
                image(x0=350, x1=50),
                paragraph(),
            ]),
            [],
        )

    def test_original_blocks_unchanged(self):
        blocks = [image(), paragraph()]
        original = list(blocks)

        detect_image_captions(blocks)

        self.assertEqual(blocks, original)
        self.assertEqual(
            blocks[1].content.text,
            "Рисунок 1 — Настройки",
        )


if __name__ == "__main__":
    unittest.main()
