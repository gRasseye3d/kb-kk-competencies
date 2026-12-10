"""Standalone local preview for converted PDF articles."""

from html import escape

from .full_service import FullConversionResult


PREVIEW_CSS = """
* {
    box-sizing: border-box;
}

html {
    color-scheme: light;
}

body {
    margin: 0;
    background: #f3f4f6;
    color: #1f2937;
    font-family: system-ui, -apple-system,
                 BlinkMacSystemFont, "Segoe UI",
                 sans-serif;
    font-size: 16px;
    line-height: 1.75;
}

.topbar {
    background: #ffffff;
    border-bottom: 1px solid #e5e7eb;
    padding: 16px 24px;
}

.brand {
    font-size: 18px;
    font-weight: 700;
}

.subtitle {
    color: #6b7280;
    font-size: 13px;
}

.container {
    max-width: 1120px;
    margin: 32px auto;
    padding: 0 20px;
}

.document-info,
.article,
.attachment,
.warnings {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 28px;
    margin-bottom: 20px;
    min-width: 0;
}

.document-info {
    font-size: 14px;
    color: #4b5563;
}

.document-info strong {
    color: #111827;
}

.document-name {
    overflow-wrap: anywhere;
}

.article {
    overflow-x: auto;
    overflow-wrap: anywhere;
}

.article h1 {
    font-size: 30px;
    line-height: 1.3;
    margin: 0 0 24px;
}

.article h2 {
    font-size: 23px;
    line-height: 1.4;
    margin: 30px 0 14px;
}

.article h3 {
    font-size: 19px;
    margin: 24px 0 12px;
}

.article h4 {
    font-size: 17px;
    margin: 20px 0 10px;
}

.article p {
    margin: 0 0 14px;
}

.article ul,
.article ol {
    padding-left: 28px;
    margin: 12px 0 20px;
}

.article li {
    margin: 6px 0;
}

.article .original-markers {
    list-style: none;
    padding-left: 12px;
}

.article .list-marker {
    font-weight: 600;
    margin-right: 6px;
}

.article table {
    width: 100%;
    border-collapse: collapse;
    margin: 24px 0;
    font-size: 14px;
}

.article td,
.article th {
    border: 1px solid #d1d5db;
    padding: 10px 12px;
    text-align: left;
    vertical-align: top;
    min-width: 80px;
}

.article th {
    background: #e5e7eb;
    font-weight: 600;
}

.article tbody tr:nth-child(even) {
    background: #f9fafb;
}

.article figure {
    margin: 24px 0;
}

.article img {
    display: block;
    max-width: 100%;
    height: auto;
    margin: 0 auto;
}

.article figcaption {
    text-align: center;
    font-size: 13px;
    color: #6b7280;
    margin-top: 8px;
}

.attachment-title,
.warnings-title {
    font-weight: 700;
    margin-bottom: 8px;
}

.attachment a {
    color: #1d4ed8;
    text-decoration: none;
    overflow-wrap: anywhere;
}

.attachment a:hover {
    text-decoration: underline;
}

.warnings {
    font-size: 14px;
}

.warnings ul {
    margin-bottom: 0;
    padding-left: 20px;
}

.footer {
    text-align: center;
    color: #6b7280;
    font-size: 13px;
    padding: 10px 0 24px;
}

@media (max-width: 600px) {

    .container {
        margin: 16px auto;
        padding: 0 10px;
    }

    .document-info,
    .article,
    .attachment,
    .warnings {
        padding: 16px;
    }

    .article h1 {
        font-size: 24px;
    }

    .article h2 {
        font-size: 20px;
    }

    .article table {
        font-size: 13px;
    }
}
"""


def render_full_preview(
    result: FullConversionResult,
) -> str:

    title = escape(result.title)
    filename = escape(result.filename)

    warnings_html = ""

    if result.warnings:

        items = "".join(
            f"<li>{escape(warning)}</li>"
            for warning in result.warnings
        )

        warnings_html = (
            '<aside class="warnings">'
            '<div class="warnings-title">'
            'Предупреждения конвертации'
            '</div>'
            f'<ul>{items}</ul>'
            '</aside>'
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport"
      content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none';
               img-src 'self';
               style-src 'unsafe-inline';
               script-src 'none';
               object-src 'none';
               base-uri 'none';
               form-action 'none'">
<title>{title} — KB-KK</title>
<style>{PREVIEW_CSS}</style>
</head>
<body>

<header class="topbar">
    <div class="brand">KB-KK</div>
    <div class="subtitle">
        PDF Converter / Development Preview
    </div>
</header>

<main class="container">

    <section class="document-info">
        <div class="document-name">
            <strong>Исходный документ:</strong>
            {filename}
        </div>
        <div>
            <strong>Страниц PDF:</strong>
            {result.page_count}
        </div>
        <div>
            <strong>Таблиц:</strong>
            {result.article.table_count}
        </div>
        <div>
            <strong>Изображений:</strong>
            {result.article.image_count}
        </div>
    </section>

    <article class="article">
        {result.html}
    </article>

    <section class="attachment">
        <div class="attachment-title">
            Оригинальный PDF
        </div>
        <a href="original.pdf"
           target="_blank"
           rel="noopener noreferrer">
            {filename}
        </a>
        <div class="subtitle">
            Исходный документ без изменений
        </div>
    </section>

    {warnings_html}

    <footer class="footer">
        KB-KK — предварительный результат конвертации
    </footer>

</main>

</body>
</html>
"""
