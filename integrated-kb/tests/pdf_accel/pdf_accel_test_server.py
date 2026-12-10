from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit
import os
import re


HOST = "0.0.0.0"
PORT = 18081

PDF_NAME = os.environ.get("PDF_ACCEL_TEST_NAME", "")

if not re.fullmatch(r"[0-9a-f]{32}\.pdf", PDF_NAME):
    raise SystemExit(
        "PDF_ACCEL_TEST_NAME must be a UUID hex filename ending in .pdf"
    )


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path

        if path != "/test-pdf":
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header(
            "X-Accel-Redirect",
            f"/_protected_pdfs/{PDF_NAME}",
        )
        self.send_header("Content-Type", "text/plain")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def log_message(self, format_string, *args):
        print(
            "[PDF-ACCEL-TEST] "
            + (format_string % args),
            flush=True,
        )


if __name__ == "__main__":
    print(
        f"PDF test server listening on {HOST}:{PORT}",
        flush=True,
    )
    HTTPServer((HOST, PORT), Handler).serve_forever()
