"""Supermarket prices, one history for the whole instance (ADR F0072).

Prices a shop shows to anyone are public facts, so none of these tables has a
workspace. What a person paid stays in their workspace's purchase items.
"""
import uuid
from datetime import date as _date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, false
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SupermarketProduct(Base):
    """One product, whichever supermarkets sell it. Two rows found to be one
    product stay, and one points at the other, so an answer can be undone."""

    __tablename__ = "supermarket_products"
    __table_args__ = (Index("ix_supermarket_products_same_as_id", "same_as_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    # Only one that means the same product in every shop, in 13 digits.
    barcode: Mapped[Optional[str]] = mapped_column(String(13), unique=True, nullable=True)
    # The product this one is the same as, which itself never points at another.
    # Worked out from the pairs answered "same" (supermarket_match_service).
    same_as_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("supermarket_products.id", ondelete="SET NULL", name="fk_supermarket_products_same_as"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketListing(Base):
    """A product as one supermarket sells it, by the name and number it uses."""

    __tablename__ = "supermarket_listings"
    __table_args__ = (
        UniqueConstraint("supermarket", "external_id", name="uq_supermarket_listing_external"),
        Index("ix_supermarket_listings_product_id", "product_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supermarket_products.id", ondelete="CASCADE")
    )
    supermarket: Mapped[str] = mapped_column(String(30))
    external_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    # As printed in the name. None: none is, or the name was not tidied up yet.
    brand: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    # The name in lower case without accents, to search by.
    search_key: Mapped[str] = mapped_column(String(400))
    unit: Mapped[str] = mapped_column(String(2))
    # When its name was compared with the others'. None: new, or its name changed.
    compared_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketName(Base):
    """What a supermarket's own words say, asked of the AI once (ADR F0074)."""

    __tablename__ = "supermarket_names"

    printed: Mapped[str] = mapped_column(String(200), primary_key=True)
    # [{"name", "brand"}], one for each product it sells. Empty: it names none.
    # None: the answer said something else than what is printed, so it is not used.
    products: Mapped[Optional[list]] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketProductPair(Base):
    """Whether two products are one. With no answer, it waits for the admin."""

    __tablename__ = "supermarket_product_pairs"
    __table_args__ = (
        UniqueConstraint("one_id", "other_id", name="uq_supermarket_product_pair"),
        Index("ix_supermarket_product_pairs_other_id", "other_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The lower of the two ids first, so a pair has one row.
    one_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supermarket_products.id", ondelete="CASCADE")
    )
    other_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supermarket_products.id", ondelete="CASCADE")
    )
    answer: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # same | different
    answered_by: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # rule | admin
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # What the AI said, asked once: same | different | unsure
    suggestion: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketPrice(Base):
    """A price over the days in a row it was seen. A change, or a return after
    being gone, is another row."""

    __tablename__ = "supermarket_prices"
    __table_args__ = (UniqueConstraint("listing_id", "first_seen_on", name="uq_supermarket_price_day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supermarket_listings.id", ondelete="CASCADE")
    )
    price: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    normal_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3))
    # Only for who joined the shop's club.
    club: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    valid_until: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    first_seen_on: Mapped[_date] = mapped_column(Date)
    last_seen_on: Mapped[_date] = mapped_column(Date)


class SupermarketCollection(Base):
    """Whether a supermarket was read on a day, so a failure is never taken for
    the end of an offer."""

    __tablename__ = "supermarket_collections"
    __table_args__ = (UniqueConstraint("supermarket", "day", name="uq_supermarket_collection_day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    supermarket: Mapped[str] = mapped_column(String(30))
    day: Mapped[_date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))  # ok | failed
    offers: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketFlyer(Base):
    """An image of offers, read once whatever day the site lists it."""

    __tablename__ = "supermarket_flyers"
    __table_args__ = (
        UniqueConstraint("supermarket", "url", name="uq_supermarket_flyer_url"),
        Index("ix_supermarket_flyers_listed", "supermarket", "listed_on"),
        Index("ix_supermarket_flyers_sha256", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    supermarket: Mapped[str] = mapped_column(String(30))
    url: Mapped[str] = mapped_column(String(500))
    # Pages printed together.
    group_key: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(10))  # pending | read | failed
    tries: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    # Printed on the image.
    valid_from: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    valid_until: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    # Typed on the site.
    site_valid_from: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    site_valid_until: Mapped[Optional[_date]] = mapped_column(Date, nullable=True)
    listed_on: Mapped[_date] = mapped_column(Date)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SupermarketFlyerItem(Base):
    """What a flyer says of one product. One that is not sure is a price only
    once the admin says so."""

    __tablename__ = "supermarket_flyer_items"
    __table_args__ = (UniqueConstraint("flyer_id", "position", name="uq_supermarket_flyer_item_position"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    flyer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supermarket_flyers.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    normal_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    unit: Mapped[str] = mapped_column(String(2))
    club: Mapped[bool] = mapped_column(Boolean, default=False)
    sure: Mapped[bool] = mapped_column(Boolean)
    # What the second reading saw, when it is another price.
    other_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    answer: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # use | leave_out
    # As the admin corrected them. What was read stays, so an answer can be undone.
    answer_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    answer_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    answer_unit: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
