FROM python:3.12-slim
WORKDIR /srv/kb
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-eng \
        tesseract-ocr-rus \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./requirements.txt
COPY requirements-pdf-converter.txt ./requirements-pdf-converter.txt

RUN pip install --no-cache-dir \
    -r requirements.txt \
    -r requirements-pdf-converter.txt \
    gunicorn==23.0.0
COPY app ./app
COPY static ./static
COPY deploy/create_admin.py ./deploy/create_admin.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN chown -R root:root /srv/kb/app /srv/kb/static /srv/kb/deploy \
    && chmod -R a+rX,go-w /srv/kb/app /srv/kb/static /srv/kb/deploy \
    && mkdir -p /srv/kb/uploads/pdfs \
        /srv/kb/uploads/pdf-images \
        /srv/kb/uploads/videos \
        /srv/kb/uploads/hls \
    && chown -R 10001:10001 /srv/kb/uploads \
    && chmod -R u+rwX,go-rwx /srv/kb/uploads

USER 10001:10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "300", "--access-logfile", "-", "--error-logfile", "-", "app.wsgi:application"]
