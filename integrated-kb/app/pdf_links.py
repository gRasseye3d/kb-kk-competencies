"""Bind uploaded PDF documents to pages during page save."""

import uuid
from html.parser import HTMLParser

from . import db


class PdfReferenceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pdf_ids = set()

    def handle_starttag(self, tag, attrs):
        if tag != "div":
            return

        attributes = dict(attrs)
        raw_id = attributes.get("data-pdf-id")

        if raw_id is None:
            return

        if sum(
            1 for name, _ in attrs
            if name == "data-pdf-id"
        ) != 1:
            raise ValueError("Duplicate PDF reference attribute")

        try:
            pdf_id = str(uuid.UUID(raw_id))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Invalid PDF reference")

        if raw_id.lower() != pdf_id:
            raise ValueError("Invalid PDF reference")

        self.pdf_ids.add(pdf_id)

def extract_pdf_ids(html):
    parser = PdfReferenceParser()
    parser.feed(html)
    parser.close()
    return parser.pdf_ids


def bind_page_pdfs(conn, page_id, user_id, html):
    pdf_ids = extract_pdf_ids(html)

    if not pdf_ids:
        return

    rows = db.query(
        """
        SELECT id, uploaded_by, page_id
        FROM pdf_uploads
        WHERE id = ANY(%s::uuid[])
        ORDER BY id
        FOR UPDATE
        """,
        (sorted(pdf_ids),),
        conn=conn,
    )

    if len(rows) != len(pdf_ids):
        raise PermissionError("PDF reference not found")

    for row in rows:
        existing_page_id = row["page_id"]

        if existing_page_id is None:
            if str(row["uploaded_by"]) != str(user_id):
                raise PermissionError("PDF ownership mismatch")

        elif str(existing_page_id) != str(page_id):
            raise PermissionError("PDF belongs to another page")

    db.execute(
        """
        UPDATE pdf_uploads
        SET page_id = %s
        WHERE id = ANY(%s::uuid[])
          AND page_id IS NULL
        """,
        (page_id, sorted(pdf_ids)),
        conn=conn,
    )
