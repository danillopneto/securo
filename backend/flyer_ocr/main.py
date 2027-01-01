"""The flyer reader: an image in, every text on it and where it is out.

    GET  /health
    POST /read     the image's bytes; answers the two readings

It opens pictures that come from other people's sites, so it runs apart: no
database, no secret, no way to the internet, nothing kept (docker-compose.yml).
What the text means is decided by the caller.

Run with `uvicorn --factory flyer_ocr.main:create_app --host 0.0.0.0 --port 8091`.
"""
from __future__ import annotations

import io
import os
import threading
from typing import Any, Callable

import numpy
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from PIL import Image

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 30_000_000
# Read twice: a mistake is seldom the same at two sizes.
SCALES = (1.0, 0.7)

Found = list[dict[str, Any]]
Engine = Callable[[Any], Found]


def load_engine() -> Engine:
    from rapidocr import RapidOCR  # ty: ignore[import-not-found]  # only in this container's image

    threads = int(os.environ.get("OCR_THREADS") or min(os.cpu_count() or 1, 4))
    engine = RapidOCR(params={
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    })

    def read(pixels: Any) -> Found:
        result = engine(pixels, use_det=True, use_cls=False, use_rec=True)
        if result.boxes is None or not result.txts:
            return []
        found = []
        for corners, text in zip(result.boxes, result.txts):
            left, top = corners.min(0)
            right, bottom = corners.max(0)
            found.append({
                "x": float(left), "y": float(top), "w": float(right - left), "h": float(bottom - top), "text": text,
            })
        return found

    return read


def open_image(body: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(body), formats=("JPEG", "PNG", "WEBP"))
        # The size is in the header, so a bomb is refused before it is unpacked.
        if image.width * image.height > MAX_PIXELS or min(image.size) < 50:
            raise ValueError("size")
        return image.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Not an image that can be read") from exc


def read_twice(engine: Engine, body: bytes) -> dict[str, Any]:
    image = open_image(body)
    readings = []
    for scale in SCALES:
        size = (round(image.width * scale), round(image.height * scale))
        smaller = image if scale == 1 else image.resize(size, Image.Resampling.BOX)
        pixels = numpy.asarray(smaller)[:, :, ::-1].copy()  # the engine takes BGR
        readings.append([
            {**box, **{side: round(box[side] / scale, 1) for side in ("x", "y", "w", "h")}} for box in engine(pixels)
        ])
    return {"width": image.width, "height": image.height, "readings": readings}


def create_app(engine: Engine | None = None) -> FastAPI:
    app = FastAPI(title="Securo flyer reader", openapi_url=None, docs_url=None, redoc_url=None)
    reader = engine or load_engine()
    one_at_a_time = threading.Lock()

    def work(body: bytes) -> dict[str, Any]:
        with one_at_a_time:
            return read_twice(reader, body)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/read")
    async def read(request: Request) -> dict[str, Any]:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BYTES:
                raise HTTPException(413, "The image is too big")
        return await run_in_threadpool(work, bytes(body))

    return app
