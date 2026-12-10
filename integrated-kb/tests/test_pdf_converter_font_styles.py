"""Tests for explicit PDF font style detection."""

import unittest

from app.pdf_converter.font_styles import (
    detect_font_style,
)


class FontStyleTests(unittest.TestCase):

    def test_font_names(self):

        cases = [
            ("Helvetica", False, False),
            ("Helvetica-Bold", True, False),
            ("Helvetica-Oblique", False, True),
            ("Helvetica-BoldOblique", True, True),

            ("Times-Roman", False, False),
            ("Times-Bold", True, False),
            ("Times-Italic", False, True),
            ("Times-BoldItalic", True, True),

            ("ArialMT", False, False),
            ("Arial-BoldMT", True, False),
            ("Arial-ItalicMT", False, True),
            ("Arial-BoldItalicMT", True, True),

            ("TimesNewRomanPSMT", False, False),
            ("TimesNewRomanPS-BoldMT", True, False),
            ("TimesNewRomanPS-ItalicMT", False, True),
            ("TimesNewRomanPS-BoldItalicMT", True, True),

            ("ABCDEF+Arial-BoldMT", True, False),
            ("ABCDEF+Arial-ItalicMT", False, True),
            ("ABCDEF+ArialMT", False, False),

            ("Roboto-Regular", False, False),
            ("Roboto-SemiBold", True, False),
            ("Roboto-ExtraBold", True, False),
            ("Roboto-Black", True, False),
            ("Roboto-BlackItalic", True, True),
            ("Roboto-Medium", False, False),
            ("Roboto-LightItalic", False, True),

            ("OpenSans-BoldItalic", True, True),
            ("NotoSans-DemiBold", True, False),
            ("NotoSans-Heavy", True, False),

            ("Example-Bd", True, False),
            ("Example-It", False, True),
            ("Example-BI", True, True),
            ("Example-BdIt", True, True),

            ("/Helvetica-Bold", True, False),
            ("Blackbird-Regular", False, False),
            ("Boldness-Regular", False, False),
            ("ItalicDesign-Regular", False, False),
            ("UnknownFont", False, False),
            ("", False, False),
        ]

        for name, bold, italic in cases:

            with self.subTest(font=name):

                style = detect_font_style(name)

                self.assertEqual(
                    (style.bold, style.italic),
                    (bold, italic),
                )


if __name__ == "__main__":
    unittest.main()
