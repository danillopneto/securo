"""Photos are stored smaller than they were sent (ADR F0043)."""

import io
import os
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from PIL import Image, ImageCms
from sqlalchemy import select

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import photo_shrink
from app.services import receipt_queue_service as service
from app.services.attachment_service import upload_attachment
from app.services.photo_shrink import shrink_photo
from app.services.receipt_queue_service import ReceiptQueueError
from tests.test_document_ai import MemoryStorage, turn_on


def picture(width=1800, height=2400, mode="RGB"):
    """Coarse noise: as heavy as a photo, whatever it is saved as."""
    small = Image.frombytes(mode, (width // 4, height // 4), os.urandom(width // 4 * (height // 4) * len(mode)))
    return small.resize((width, height))


def saved(image, kind="JPEG", **options):
    out = io.BytesIO()
    image.save(out, format=kind, **({"quality": 97} if kind == "JPEG" else {}) | options)
    return out.getvalue()


def opened(data):
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


@pytest.fixture(scope="module")
def photo():
    return saved(picture())


def test_a_big_photo_is_made_smaller(photo):
    name, data = shrink_photo("cupom.jpeg", photo)
    image = opened(data)
    assert name == "cupom.jpeg"
    assert (image.format, image.size) == ("JPEG", (1500, 2000))
    assert len(data) < len(photo) * photo_shrink.WORTH_IT


def test_a_long_receipt_keeps_its_width():
    name, data = shrink_photo("tela.png", saved(picture(1200, 4000), "PNG"))
    assert name == "tela.jpg"
    assert opened(data).size == (1200, 4000)


def test_the_turn_is_kept_and_the_place_is_not():
    image = picture()
    image.paste("red", (0, 0, 1800, 400))
    exif = Image.Exif()
    exif[0x0112] = 6  # shown turned a quarter clockwise
    exif.get_ifd(0x8825)[1] = "S"  # GPS
    _, data = shrink_photo("a.jpg", saved(image, exif=exif))
    after = opened(data)
    assert after.size == (2000, 1500)
    # What was the top is now the right side.
    red, green, blue = after.convert("RGB").getpixel((1900, 700))
    assert red > 200 and green < 60 and blue < 60
    assert not after.getexif()


def test_transparency_becomes_white():
    image = picture(mode="RGBA")
    image.paste((0, 0, 0, 0), (0, 0, 1800, 400))
    _, data = shrink_photo("a.png", saved(image, "PNG"))
    assert min(opened(data).getpixel((700, 100))) > 240


def test_the_colour_profile_is_kept():
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    _, data = shrink_photo("a.jpg", saved(picture(), icc_profile=profile))
    assert opened(data).info["icc_profile"] == profile


def test_an_iphone_photo_with_its_extra_picture_is_made_smaller():
    data = saved(picture(), "MPO", save_all=True, append_images=[picture(400, 400)], quality=97)
    assert opened(data).format == "MPO"
    _, smaller = shrink_photo("a.jpg", data)
    assert (opened(smaller).format, opened(smaller).size) == ("JPEG", (1500, 2000))


def test_what_was_shrunk_is_not_shrunk_again(photo):
    once = shrink_photo("a.jpg", photo)
    assert once[1] != photo
    assert shrink_photo(*once) == once


def test_what_is_not_plainly_a_big_photo_is_kept_as_sent(photo):
    frames = [picture(600, 600) for _ in range(2)]
    animation = saved(frames[0], "WEBP", save_all=True, append_images=frames[1:], lossless=True)
    for name, data in (
        ("a.jpg", saved(picture(200, 200))),  # already small
        ("a.pdf", photo),
        ("a.gif", photo),
        ("a.jpg", b"%PDF" + os.urandom(300_000)),
        ("a.jpg", photo[: len(photo) // 2]),  # cut short
        ("a.webp", animation),
    ):
        assert len(data) > photo_shrink.MIN_BYTES or name == "a.jpg"
        assert shrink_photo(name, data) == (name, data)
    with patch.object(photo_shrink, "MAX_PIXELS", 1000):
        assert shrink_photo("a.jpg", photo) == ("a.jpg", photo)


def test_no_jpeg_is_made_where_jpeg_is_not_allowed():
    png = saved(picture(1200, 1200), "PNG")
    with patch.object(get_settings(), "storage_allowed_extensions", "png,pdf"):
        assert shrink_photo("a.png", png) == ("a.png", png)


# --- Where photos come in ------------------------------------------------------


@pytest.fixture
def storage():
    memory = MemoryStorage()
    with (
        patch("app.services.receipt_queue_service.get_storage_provider", return_value=memory),
        patch("app.services.attachment_service.get_storage_provider", return_value=memory),
    ):
        yield memory


async def make_purchase(session, workspace, user, account):
    day = app_today() - timedelta(days=1)
    row = Transaction(
        id=uuid.uuid4(), workspace_id=workspace.id, user_id=user.id, account_id=account.id, description="LOJA",
        amount=Decimal("10"), currency="BRL", date=day, effective_date=day, type="debit", source="sync", status="posted",
    )
    session.add(row)
    await session.commit()
    return row


async def test_an_attachment_is_stored_smaller(session, test_workspace, test_user, test_account, storage):
    bought = await make_purchase(session, test_workspace, test_user, test_account)
    png = saved(picture(), "PNG")
    kept = await upload_attachment(session, test_workspace.id, test_user.id, bought.id, "cupom.png", png)
    stored = storage.files[kept.storage_key]
    assert (kept.filename, kept.content_type, kept.size) == ("cupom.jpg", "image/jpeg", len(stored))
    assert len(stored) < len(png) and opened(stored).size == (1500, 2000)


async def test_a_queued_receipt_is_stored_smaller_and_still_known_when_sent_again(
    session, test_workspace, test_user, test_account, storage
):
    await turn_on(session, test_workspace, test_user)
    png = saved(picture(), "PNG")
    receipt = await service.add_receipt(session, test_workspace.id, test_user.id, [("cupom.png", png)])
    file = receipt.files[0]
    stored = storage.files[file["key"]]
    assert (file["name"], file["content_type"], file["size"]) == ("cupom.jpg", "image/jpeg", len(stored))
    assert file["key"].endswith("cupom.jpg") and len(stored) < len(png)
    with pytest.raises(ReceiptQueueError) as error:
        await service.add_receipt(session, test_workspace.id, test_user.id, [("cupom.png", png)])
    assert error.value.code == "already_queued"

    # The transaction gets the smaller photo as it is.
    receipt.status = "waiting"
    await session.commit()
    bought = await make_purchase(session, test_workspace, test_user, test_account)
    await service._link(session, test_workspace.id, receipt.id, bought.id, by="person")
    attached = await session.scalar(select(TransactionAttachment).where(TransactionAttachment.transaction_id == bought.id))
    assert (attached.filename, attached.content_type) == ("cupom.jpg", "image/jpeg")
    assert storage.files[attached.storage_key] == stored
