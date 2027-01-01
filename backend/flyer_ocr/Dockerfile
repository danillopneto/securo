# The flyer reader (ADR F0072), apart from the backend's image: nobody who does
# not collect supermarket prices downloads the OCR. Built from ./backend.
FROM python:3.14-slim

WORKDIR /app
COPY flyer_ocr/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt
# Brings the models into the image (each checked against the hash in the
# library), so the container needs no way out to the internet.
RUN python -c "from rapidocr import RapidOCR; RapidOCR()"

COPY flyer_ocr/__init__.py flyer_ocr/main.py flyer_ocr/
USER 65534:65534
EXPOSE 8091
CMD ["uvicorn", "--factory", "flyer_ocr.main:create_app", "--host", "0.0.0.0", "--port", "8091"]
