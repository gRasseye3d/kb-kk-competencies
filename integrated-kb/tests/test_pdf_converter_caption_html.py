import unittest

from types import SimpleNamespace

from app.pdf_converter.article_html import (
    render_article,
    render_image,
)

from test_pdf_converter_image_captions import (
    image,
    paragraph,
)


def render(*blocks):
    return render_article(
        SimpleNamespace(blocks=list(blocks))
    )


class CaptionHTMLTests(unittest.TestCase):

    def test_caption_below(self):
        html = render(image(), paragraph())

        self.assertIn(
            "<figcaption>Рисунок 1 — Настройки</figcaption>",
            html,
        )

        self.assertLess(
            html.index("<img"),
            html.index("<figcaption>"),
        )

    def test_caption_above(self):
        html = render(
            paragraph(top=80, bottom=90),
            image(),
        )

        self.assertLess(
            html.index("<figcaption>"),
            html.index("<img"),
        )

    def test_caption_not_duplicated(self):
        html = render(image(), paragraph())

        self.assertEqual(
            html.count("Рисунок 1 — Настройки"), 1
        )

        self.assertNotIn("<p>", html)

    def test_caption_inside_figure(self):
        html = render(image(), paragraph())

        self.assertTrue(
            html.startswith('<figure class="pdf-image">')
        )

        self.assertTrue(
            html.endswith("</figcaption></figure>")
        )

    def test_image_without_caption(self):
        block = image()

        self.assertEqual(
            render(block),
            render_image(block.content),
        )

        self.assertNotIn("<figcaption>", render(block))

    def test_instruction_preserved(self):
        html = render(
            image(),
            paragraph(text="Открываем настройки."),
        )

        self.assertIn(
            "<p>Открываем настройки.</p>",
            html,
        )

        self.assertNotIn("<figcaption>", html)

    def test_ambiguous_caption_preserved(self):
        html = render(
            image(),
            paragraph(),
            image(top=225, bottom=325),
        )

        self.assertEqual(html.count("<img "), 2)
        self.assertNotIn("<figcaption>", html)

        self.assertIn(
            "<p>Рисунок 1 — Настройки</p>",
            html,
        )

    def test_caption_escaping(self):
        html = render(
            image(),
            paragraph(
                text="Рисунок 1 — <script>alert(1)</script>"
            ),
        )

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_original_blocks_preserved(self):
        blocks = [image(), paragraph()]
        article = SimpleNamespace(blocks=blocks)

        first = render_article(article)
        second = render_article(article)

        self.assertEqual(first, second)
        self.assertEqual(len(article.blocks), 2)

        self.assertEqual(
            article.blocks[1].content.text,
            "Рисунок 1 — Настройки",
        )

    def test_surrounding_text_order(self):
        html = render(
            paragraph(
                text="Before",
                top=70,
                bottom=80,
            ),
            image(),
            paragraph(),
            paragraph(
                text="After",
                top=230,
                bottom=240,
            ),
        )

        self.assertTrue(html.startswith("<p>Before</p>"))
        self.assertTrue(html.endswith("<p>After</p>"))

    def test_invalid_caption_position(self):
        with self.assertRaises(ValueError):
            render_image(
                image().content,
                paragraph().content,
                caption_position="invalid",
            )


if __name__ == "__main__":
    unittest.main()
